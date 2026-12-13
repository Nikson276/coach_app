# coach_app — запись на мероприятия секции карате

MVP веб-приложения для тренера секции: родители записывают участников (себя и детей)
на события — турниры, сборы, заказ формы — по одной ссылке. Приложение работает
одновременно как **Telegram Mini App** и как **обычный мобильный сайт** (ссылка
из ВК, Max или любого браузера).

Вместо ручного сбора списков из трёх мессенджеров тренер получает единый
нумерованный список участников и выгрузки: текст для чата, Excel, Google Sheets.

## Возможности

**Родителям:**
- вход по номеру телефона (один раз, дальше — автоматически; внутри Telegram — по подписи initData);
- несколько профилей в одной семье: записать себя и детей одной заявкой;
- защита от дублей: участник не может быть записан на событие дважды — повторная отправка обновляет заявку («Заявка обновлена»);
- свои данные можно изменить по той же ссылке в любой момент;
- список записавшихся виден только тренеру.

**Тренеру (закрытая админка):**
- создание события с выбором запрашиваемых полей: возраст, вес, рост/размер формы, дата рождения, кю/пояс, примечание;
- единый список участников из Telegram и сайта с телефоном родителя;
- «Скопировать списком для чата» в привычном формате: `1. Калашонок Андрей 10 лет, 29,5 кг.`;
- «Скопировать текст и ссылку для ВК / Max» и пост для Telegram;
- «Отправить мне в Telegram» — бот присылает готовый пост, остаётся переслать в чат группы;
- скачать Excel (.xlsx) и сохранить таблицу на Google Диск (Google Sheets);
- удаление ошибочной записи, закрытие/открытие приёма заявок.

## Стек

Python 3.11+, FastAPI, aiogram 3.x (бот в одном процессе с сайтом), SQLite + SQLAlchemy 2 (async),
Jinja2 + Alpine.js + собранный Tailwind CSS (без Node в проде), openpyxl, google-auth.

## Быстрый старт

Требования: Python 3.11+ (проверено на 3.12). Для пересборки CSS опционально Node 18+.

```bash
git clone https://github.com/Nikson276/coach_app.git
cd coach_app

python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

cp .env.example .env
# заполните BOT_TOKEN, ADMIN_TG_ID, ADMIN_SECRET_TOKEN (и BASE_URL при необходимости)

.venv/bin/uvicorn main:app --reload
# приложение: http://localhost:8000
```

Тесты:

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest
```

> Важно: `--reload` перезапускает процесс; пока бот работает в режиме polling,
> Telegram может на минуту ответить ошибкой 409 (два получателя апдейтов) —
> это шум разработки, на работу сайта не влияет.

## Настройка Telegram-бота (@BotFather)

1. **Создайте бота:** напишите [@BotFather](https://t.me/BotFather) `/newbot`,
   задайте имя и username. Сохраните токен — он идёт в `BOT_TOKEN`.
2. **Ваш Telegram ID:** отправьте любое сообщение боту [@userinfobot](https://t.me/userinfobot) —
   полученное число идёт в `ADMIN_TG_ID`.
3. **Запустите бота:** найдите своего бота в Telegram и нажмите **Start** —
   без этого он не сможет писать вам посты событий.
4. **Включите Mini App (рекомендуется):** в @BotFather → `/mybots` → ваш бот →
   *Bot Settings → Configure Mini App* (Main Mini App): укажите
   `https://ваш-домен/` и короткое имя приложения. После этого ссылки вида
   `https://t.me/имя_бота?startapp=slug` открывают форму записи прямо в Telegram
   — в том числе из групп после пересылки.
   Пока Mini App не настроен, оставьте `TG_DIRECT_LINK=false` — ссылки будут
   вести на бота, и он ответит сообщением с кнопкой.

Локальная проверка Mini App (Telegram требует HTTPS): поднимите туннель
и укажите его в `BASE_URL` и в настройках Mini App:

```bash
cloudflared tunnel --url http://localhost:8000
# получите вида https://xxx.trycloudflare.com -> BASE_URL=... в .env
```

## Как пользоваться

1. Откройте админку: `http://localhost:8000/admin?token=ВАШ_ТОКЕН`
   (токен из `ADMIN_SECRET_TOKEN`; после входаcookie сохраняется, ссылку можно закрыть).
2. Создайте событие: название, дата, адрес, комментарий и отметьте,
   какие данные запрашивать у участников.
3. Нажмите **«Скопировать текст и ссылку для ВК / Max»** — вставьте в ВК/Max,
   или **«Отправить мне в Telegram»** — и перешлите пост в чат группы.
4. Родители записываются по ссылке; вы смотрите общий список в админке,
   копируете его для чата, скачиваете Excel или сохраняете в Google Sheets.

## Переменные окружения

Полный список с комментариями — в [.env.example](.env.example).

| Переменная | Обязательна | По умолчанию | Что делает |
|---|---|---|---|
| `BOT_TOKEN` | да | — | токен бота из @BotFather |
| `ADMIN_TG_ID` | да | — | ваш Telegram ID (владелец админки) |
| `ADMIN_SECRET_TOKEN` | да | — | вход в админку из браузера |
| `BASE_URL` | да | — | публичный адрес; из него строятся все ссылки |
| `BOT_MODE` | нет | `polling` | `polling` / `webhook` / `off` |
| `DATABASE_URL` | нет | `sqlite+aiosqlite:///./karate_mvp.db` | файл базы SQLite |
| `TG_BOT_USERNAME` | нет | из Telegram | имя бота для ссылок `t.me/...` |
| `TG_DIRECT_LINK` | нет | `true` | `true` — ссылки ведут в Mini App; `false` — на бота |
| `SESSION_SECRET` | нет | из `BOT_TOKEN` | ключ подписи cookie |
| `GOOGLE_CREDENTIALS_FILE` | нет | — | ключ сервис-аккаунта Google |
| `GOOGLE_DRIVE_FOLDER_ID` | нет | — | папка на Диске для таблиц |
| `DISPLAY_TZ` | нет | `Europe/Moscow` | таймзона показа времени в админке |

Смена `SESSION_SECRET` или `ADMIN_SECRET_TOKEN` разлогинивает все сессии.

## Docker

```bash
cp .env.example .env   # заполнить
# только приложение (HTTP на :8000):
docker compose up -d --build
# с автоматическим HTTPS (нужен домен, A-запись на сервер):
DOMAIN=ваш-домен.ru docker compose --profile prod up -d --build
```

База лежит в томе `data` (`/app/data` внутри контейнера), переживает пересоздание.
Запускать **один** экземпляр: второй poller получает 409 от Telegram.

**Режим webhook** (вместо polling): `BOT_MODE=webhook` — Telegram сам присылает
апдейты на `BASE_URL/webhook/telegram`; нужен HTTPS-домен (см. профиль `prod`).
Polling удобнее на VPS без домена — и он используется по умолчанию.

## Деплой на Timeweb Cloud

Подойдёт минимальный облачный сервер (VPS): 1 vCPU / 1 ГБ RAM / 15 ГБ NVMe,
Ubuntu 24.04. Приложение занимает ~150 МБ RAM. Ориентир цены на декабрь 2026 —
от ~1 900 ₽/мес ([актуальные тарифы](https://timeweb.cloud/services/cloud-servers)).

> **Не используйте Timeweb App Platform (PaaS)** для этого приложения: файловая
> система контейнера там не сохраняется между деплоями и сетевые диски не
> подключаются — файл SQLite будет потерян ([документация](https://timeweb.cloud/docs/apps/how-it-works)).
> Нужен классический VPS.

Шаги:

```bash
ssh root@ВАШ_IP
apt update && apt install -y docker.io docker-compose-v2 git
git clone https://github.com/Nikson276/coach_app.git && cd coach_app
cp .env.example .env && nano .env   # BASE_URL=https://ваш-домен, BOT_MODE=polling
DOMAIN=ваш-домен.ru docker compose --profile prod up -d --build
```

- Домен: A-запись на IP сервера (панель регистратора домена).
- HTTPS: Caddy в профиле `prod` сам выпускает и продлевает сертификат Let's Encrypt.
- Обновление: `git pull && docker compose --profile prod up -d --build`.
- Бэкап базы: `docker compose exec app sqlite3 /app/data/karate_mvp.db ".backup /app/data/backup-$(date +%F).db"`
  и скопировать файл с сервера; либо включить бэкапы диска в панели Timeweb.
- Указывайте `BOT_MODE=polling`, если не хотите зависеть от вебхуков; Telegram
  разрешает только одного получателя апдейтов — локальный бот при этом выключайте.

## Google Drive (необязательно)

Кнопка «Сохранить в Google Docs» создаёт **Google-таблицу** на вашем Диске.
Настройка через сервис-аккаунт (без OAuth-экранов):

1. В [Google Cloud Console](https://console.cloud.google.com/) создайте проект,
   включите **Google Drive API**.
2. *IAM и администрирование → Сервисные аккаунты → Создать* → ключ **JSON** —
   сохраните файл, путь к нему — в `GOOGLE_CREDENTIALS_FILE`.
3. Создайте папку на Google Диске, поделитесь ею с почтой сервис-аккаунта
   (`...@...iam.gserviceaccount.com`) с правом **Редактор**; ID папки
   (часть URL между `/folders/` и `?`) — в `GOOGLE_DRIVE_FOLDER_ID`.

Пока переменные не заданы, кнопка в админке неактивна с подсказкой.

## Структура проекта

```
main.py                 # фабрика приложения, lifespan (БД + бот), вебхук Telegram
config.py               # настройки из .env + валидация при старте
database.py             # движок SQLite (WAL, FK), сессии
models.py               # accounts / members / events / registrations
schemas.py              # pydantic-схемы API
auth.py                 # телефон, cookie-сессии, initData, вход тренера
bot.py                  # aiogram: /start, deep link, отправка поста
routers/pages.py        # /, /e/{slug}
routers/api.py          # /api/auth, /api/me, запись на событие
routers/admin.py        # /admin: события, список, экспорт
services/               # registrations (антидубли), exports (xlsx/список),
                        # events (slug, посты), accounts, google_drive
templates/              # Jinja2: event.html, admin.html, admin_event.html, посты
static/                 # js/app.js, css (исходник + собранный), vendor (Alpine, TG SDK)
tests/                  # pytest: auth, записи, админка, экспорт, бот, CSS
```

## Правка вёрстки и CSS

Tailwind компилируется заранее, собранный `static/css/app.css` лежит в репозитории —
продакшену Node не нужен. После правки классов в шаблонах:

```bash
npm install        # один раз (локально)
npm run build:css  # или npm run watch:css при вёрстке
```

Тест `test_css.py` напомнит, если сборка не была перезапущена.

## Архитектурные заметки

- **Сессии.** Номер телефона — ключ семьи; SMS-подтверждения в MVP нет
  (троттлинг 20 запросов/мин на IP). Внутри Telegram подпись `initData`
  проверяется по алгоритму из документации; повторный вход — без ввода номера.
- **Антидубли.** `UNIQUE(event_id, member_id)` + транзакция `BEGIN IMMEDIATE`:
  две одновременные подачи дают одну заявку («created» + «updated»).
- **Приватность.** Публичные страницы отдают только данные своей семьи;
  общий список — только в админке.
- **Один воркер.** Бот и сайт живут в одном процессе; масштабирование
  (несколько воркеров) потребует перехода на PostgreSQL и вынос бота.
- **Проверка сессий в браузере:** cookie HttpOnly, SameSite=Lax; мутации — только
  POST с JSON; админ-cookie — SameSite=Strict.

## Известные ограничения MVP

- отмена записи — только тренером из админки;
- один Telegram-аккаунт на семью (второй родитель пользуется браузерной сессией);
- номер телефона = единственный «пароль» семьи;
- миграций схемы нет (Alembic) — до первого изменения схемы после запуска;
- Google API может быть недоступен из отдельных сетей — функция опциональна.

## Лицензия

MIT — см. [LICENSE](LICENSE).
