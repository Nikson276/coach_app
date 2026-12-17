"""Необязательная выгрузка таблицы в Google Drive (как Google Sheets).

Сервис-аккаунт: JSON-ключ + ID папки на диске тренера (папка шарится
на сервис-аккаунт). Файл создаётся с mimeType Google Sheets, поэтому
xlsx автоматически превращается в таблицу. Публичный доступ не выдаём —
ссылку видит только владелец диска.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from config import Settings

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/drive.file"]


class GoogleNotConfigured(Exception):
    """Не заданы GOOGLE_CREDENTIALS_FILE / GOOGLE_DRIVE_FOLDER_ID."""


class GoogleUploadError(Exception):
    """Google API вернул ошибку."""


def _upload_sync(settings: Settings, filename: str, content: bytes) -> str:
    try:
        from google.auth.transport.requests import Request as GoogleRequest
        from google.oauth2.service_account import Credentials  # ленивый импорт
    except ImportError as exc:
        # google-auth[requests] тянет пакет requests; без него transport не импортируется
        raise GoogleUploadError(
            f"не установлены библиотеки Google ({exc}); выполните pip install -r requirements.txt"
        ) from exc

    key_path = Path(settings.GOOGLE_CREDENTIALS_FILE or "")
    if not key_path.is_file():
        raise GoogleNotConfigured(f"Файл ключа не найден: {key_path}")

    creds = Credentials.from_service_account_file(str(key_path), scopes=SCOPES)
    creds.refresh(GoogleRequest())
    token = creds.token
    if not token:
        raise GoogleUploadError("Не удалось получить access token у Google")

    import json as _json

    import httpx

    metadata = {
        "name": filename,
        "parents": [settings.GOOGLE_DRIVE_FOLDER_ID],
        # xlsx -> Google Sheets
        "mimeType": "application/vnd.google-apps.spreadsheet",
    }
    metadata_bytes = _json.dumps(metadata).encode("utf-8")
    xlsx_mime = b"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    body = (
        b"--sep\r\n"
        b"Content-Type: application/json; charset=UTF-8\r\n\r\n" + metadata_bytes + b"\r\n--sep\r\n"
        b"Content-Type: " + xlsx_mime + b"\r\n\r\n" + content + b"\r\n--sep--"
    )
    with httpx.Client(timeout=60) as client:
        response = client.post(
            "https://www.googleapis.com/upload/drive/v3/files",
            params={"uploadType": "multipart", "supportsAllDrives": "true"},
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "multipart/related; boundary=sep",
            },
            content=body,
        )
    if response.status_code >= 400:
        raise GoogleUploadError(f"Google API: {response.status_code} {response.text[:300]}")
    file_id = response.json().get("id")
    if not file_id:
        raise GoogleUploadError("Google не вернул id файла")
    return f"https://docs.google.com/spreadsheets/d/{file_id}/edit"


async def upload_sheet(settings: Settings, filename: str, content: bytes) -> str:
    """Загружает xlsx и возвращает ссылку на созданную Google-таблицу."""
    if not settings.google_configured:
        raise GoogleNotConfigured()
    # google-auth и httpx блокирующие вызовы — уводим из event loop
    return await asyncio.to_thread(_upload_sync, settings, filename, content)
