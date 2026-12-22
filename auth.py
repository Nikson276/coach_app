"""Аутентификация: телефон, cookie-сессии, валидация Telegram initData, вход тренера."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
import urllib.parse
from collections import defaultdict, deque
from typing import Any, Optional

from fastapi import HTTPException, Request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from config import Settings

FAMILY_COOKIE = "coach_session"
ADMIN_COOKIE = "coach_admin"

_family_serializer: dict[str, URLSafeTimedSerializer] = {}
_admin_serializer: dict[str, URLSafeTimedSerializer] = {}
_export_serializer: dict[str, URLSafeTimedSerializer] = {}


# --- сериализаторы (кэшируем по секрету, чтобы тесты с разными Settings не конфликтовали) ---


def _serializer(cache: dict, secret: str, salt: str) -> URLSafeTimedSerializer:
    key = f"{salt}:{secret}"
    if key not in cache:
        cache[key] = URLSafeTimedSerializer(secret, salt=salt)
    return cache[key]


def family_serializer(settings: Settings) -> URLSafeTimedSerializer:
    return _serializer(_family_serializer, settings.session_secret, "family")


def admin_serializer(settings: Settings) -> URLSafeTimedSerializer:
    return _serializer(_admin_serializer, settings.ADMIN_SECRET_TOKEN, "admin")


def export_serializer(settings: Settings) -> URLSafeTimedSerializer:
    return _serializer(_export_serializer, settings.session_secret, "export")


# --- нормализация телефона ---


def normalize_phone(raw: str) -> Optional[str]:
    """Приводит ввод к виду 79991234567; возвращает None, если номер не распознан.

    Принимаем 8-ку, +7, 7, 10 цифр без кода; разделители игнорируем.
    """
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if not digits:
        return None
    if len(digits) == 10 and digits[0] in "34589":  # без кода страны
        digits = "7" + digits
    elif digits.startswith("8") and len(digits) == 11:
        digits = "7" + digits[1:]
    if len(digits) == 11 and digits.startswith("7"):
        return digits
    return None


def format_phone(phone: str) -> str:
    """79991234567 -> +7 (999) 123-45-67."""
    if len(phone) != 11 or not phone.startswith("7"):
        return phone
    return f"+7 ({phone[1:4]}) {phone[4:7]}-{phone[7:9]}-{phone[9:]}"


# --- cookie-сессии ---


def set_family_cookie(
    response: Response, account_id: int, settings: Settings, source: str = "web"
) -> None:
    signed = family_serializer(settings).dumps({"aid": account_id, "src": source})
    response.set_cookie(
        FAMILY_COOKIE,
        signed,
        max_age=settings.SESSION_TTL_DAYS * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.BASE_URL.startswith("https://"),
        path="/",
    )


def read_family_session(request: Request, settings: Settings) -> tuple[Optional[int], str]:
    """(account_id, source) из cookie; (None, 'web'), если сессии нет."""
    token = request.cookies.get(FAMILY_COOKIE)
    if not token:
        return None, "web"
    try:
        data = family_serializer(settings).loads(token, max_age=settings.SESSION_TTL_DAYS * 86400)
    except (BadSignature, SignatureExpired):
        return None, "web"
    aid = data.get("aid")
    if not isinstance(aid, int):
        return None, "web"
    source = data.get("src")
    return aid, (source if source in ("telegram", "web") else "web")


def read_family_account_id(request: Request, settings: Settings) -> Optional[int]:
    return read_family_session(request, settings)[0]


def clear_family_cookie(response: Response) -> None:
    response.delete_cookie(FAMILY_COOKIE, path="/")


def set_admin_cookie(response: Response, settings: Settings) -> None:
    signed = admin_serializer(settings).dumps({"admin": True})
    response.set_cookie(
        ADMIN_COOKIE,
        signed,
        max_age=settings.ADMIN_SESSION_TTL_DAYS * 86400,
        httponly=True,
        samesite="strict",
        secure=settings.BASE_URL.startswith("https://"),
        path="/",
    )


def read_admin_cookie(request: Request, settings: Settings) -> bool:
    token = request.cookies.get(ADMIN_COOKIE)
    if not token:
        return False
    try:
        data = admin_serializer(settings).loads(
            token, max_age=settings.ADMIN_SESSION_TTL_DAYS * 86400
        )
    except (BadSignature, SignatureExpired):
        return False
    return bool(data.get("admin"))


def clear_admin_cookie(response: Response) -> None:
    response.delete_cookie(ADMIN_COOKIE, path="/")


def check_admin_token(token: str, settings: Settings) -> bool:
    return hmac.compare_digest(str(token), settings.ADMIN_SECRET_TOKEN)


# --- одноразовый показ нового PIN тренеру (CA-002, FR-11) ---

_PIN_FLASH_TTL = 60.0
_pin_flashes: dict[str, tuple[float, int, str]] = {}


def put_pin_flash(account_id: int, pin: str) -> str:
    """Кладёт новый PIN в память процесса и возвращает случайный одноразовый токен.

    Токен кладётся в адрес страницы `/admin/families?pin_token=...`: он данных
    не содержит (только ключ), поэтому в истории браузера и логах запросов
    кода не видно. Подписанный itsdangerous-токен не подходит — тот не
    шифрует, и PIN читался бы из него через base64. Воркер по проекту ровно
    один, память процесса для MVP достаточна (как троттлинг).
    """
    token = secrets.token_urlsafe(16)
    _pin_flashes[token] = (time.monotonic(), account_id, pin)
    return token


def pop_pin_flash(token: str) -> Optional[tuple[int, str]]:
    """(account_id, pin) по токену или None (истёк, неизвестный или уже показан)."""
    item = _pin_flashes.pop(token or "", None)
    if item is None:
        return None
    created, account_id, pin = item
    if time.monotonic() - created > _PIN_FLASH_TTL:
        return None
    return account_id, pin


# --- Telegram initData ---


def validate_init_data(
    init_data: str, bot_token: str, max_age: int = 86400
) -> Optional[dict[str, Any]]:
    """Проверяет подпись initData из Telegram Mini App.

    Возвращает распарсенные поля (включая `user`) или None, если подпись
    неверна либо данные устарели. Причина отказа — validate_init_data_detailed.
    """
    data, _reason = validate_init_data_detailed(init_data, bot_token, max_age)
    return data


def validate_init_data_detailed(
    init_data: str, bot_token: str, max_age: int = 86400
) -> tuple[Optional[dict[str, Any]], str]:
    """То же, но возвращает и причину отказа (для логов отладки):
    empty | malformed | no_hash | bad_signature | stale | bad_user | ok.

    Алгоритм из документации Telegram:
    secret = HMAC_SHA256(bot_token, key="WebAppData"),
    hash = hex(HMAC_SHA256(data_check_string, secret)).
    """
    if not init_data:
        return None, "empty"
    try:
        # значения приходят в percent-encoding; data-check-string собирается
        # из ДЕКОДИРОВАННЫХ значений (как URLSearchParams в примере Telegram)
        fields = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
    except Exception:
        return None, "malformed"
    received_hash = fields.pop("hash", None)
    if not received_hash:
        return None, "no_hash"

    check_string = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calculated = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated, received_hash):
        return None, "bad_signature"

    auth_date = fields.get("auth_date")
    if not auth_date or not auth_date.isdigit():
        return None, "malformed"
    if time.time() - int(auth_date) > max_age:
        return None, "stale"

    user_raw = fields.get("user")
    user: dict[str, Any] | None = None
    if user_raw:
        try:
            user = json.loads(user_raw)
        except json.JSONDecodeError:
            return None, "bad_user"
        if not isinstance(user, dict) or not isinstance(user.get("id"), int):
            return None, "bad_user"

    result: dict[str, Any] = dict(fields)
    result["user"] = user
    return result, "ok"


# --- подписанные ссылки для скачивания (нужны внутри Telegram webview, где нет cookie) ---


def make_export_token(settings: Settings, event_id: int, kind: str) -> str:
    return export_serializer(settings).dumps({"eid": event_id, "kind": kind, "t": int(time.time())})


def read_export_token(
    settings: Settings, token: str, max_age: int = 300
) -> Optional[tuple[int, str]]:
    try:
        data = export_serializer(settings).loads(token, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None
    eid, kind = data.get("eid"), data.get("kind")
    if not isinstance(eid, int) or not isinstance(kind, str):
        return None
    return eid, kind


# --- простой троттлинг в памяти процесса ---

_THROTTLE_MAX = 20
_THROTTLE_WINDOW = 60.0
_throttle_buckets: dict[str, deque[float]] = defaultdict(deque)


def throttle(ip: str, bucket: str = "default") -> bool:
    """Возвращает True, если попытки исчерпаны (нужно отклонить запрос)."""
    key = f"{bucket}:{ip}"
    now = time.monotonic()
    bucket_deque = _throttle_buckets[key]
    while bucket_deque and now - bucket_deque[0] > _THROTTLE_WINDOW:
        bucket_deque.popleft()
    if len(bucket_deque) >= _THROTTLE_MAX:
        return True
    bucket_deque.append(now)
    return False


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# --- зависимости FastAPI ---


async def require_admin(request: Request) -> None:
    """Зависимость для админ-эндпоинтов: админ-cookie обязателен."""
    settings: Settings = request.app.state.settings
    if not read_admin_cookie(request, settings):
        raise HTTPException(status_code=303, headers={"Location": "/admin"})
