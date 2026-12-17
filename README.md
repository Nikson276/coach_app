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

Линт и форматирование — [ruff](https://docs.astral.sh/ruff/) (конфиг в [ruff.toml](ruff.toml),
стиль Black, ширина строки 100):

```bash
.venv/bin/ruff check .    # линтер: неиспользуемое, ошибки, сортировка импортов
.venv/bin/ruff format .   # форматтер
```

В VS Code / Cursor поставьте расширение **Ruff** (`charliermarsh.ruff`) — оно предложено
в [.vscode/extensions.json](.vscode/extensions.json); форматирование при сохранении уже
включено в [.vscode/settings.json](.vscode/settings.json).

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
   — в том числе из групп после пересылки. Корень Mini App (`https://ваш-домен/`)
   внутри Telegram сам маршрутизирует: тренер попадает в админку, остальные
   видят стартовую страницу, ссылка со `startapp` — сразу форму события.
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
   В Telegram проще: откройте бота и нажмите кнопку меню (или «🛠 Открыть кабинет»
   под `/start`) — Mini App узнает вас по Telegram ID и сам откроет админку.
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

## Деплой на Amvera Cloud

Приложение живёт на российском PaaS [Amvera Cloud](https://amvera.ru): push в Git —
платформа сама собирает и перезапускает проект. Для этого приложения это проще VPS:

- Telegram API доступен без VPN — бот в режиме polling работает сразу;
- бесплатный домен `*.amvera.io` с HTTPS — Mini App без Caddy и своего домена;
- папка `/data` переживает пересборку — SQLite хранится прямо в ней, тома не нужны;
- сборка по [amvera.yml](amvera.yml) из requirements.txt — Docker для Amvera не нужен
  (Dockerfile и compose остаются для локального запуска и классического VPS).

Приложению нужно ~150 МБ RAM: тариф «Начальный» (0,25 vCPU / 500 МБ, ~290 ₽/мес на
декабрь 2026, [тарифы](https://docs.amvera.ru/general/price.html)); «Пробный» (100 МБ)
впритык.

Шаги:

1. Создайте приложение на [cloud.amvera.ru](https://cloud.amvera.ru): тип «Приложение»,
   тариф «Начальный». На шаге переменных можно импортировать `.env` или пропустить его;
   конфигурацию в интерфейсе не создавайте — `amvera.yml` уже в репозитории.
2. Подключите Git Amvera вторым remote (адрес — во вкладке «Репозиторий») и запушьте код:

   ```bash
   git remote add amvera https://git.amvera.ru/<пользователь>/<проект>
   git push amvera main:master
   ```

   Сборка и запуск стартуют автоматически; логи — во вкладках «Сборка» и «Логи».

   Пуш отклонён (non-fast-forward)? В репозитории Amvera уже есть коммит
   (например, конфигурация, созданная в интерфейсе): выполните
   `git pull amvera master --allow-unrelated-histories`, при конфликте оставьте
   свою версию, и запушьте снова.
3. Задайте переменные во вкладке «Переменные» (токены — как «секреты»):

   | Переменная | Значение |
   |---|---|
   | `BOT_TOKEN` | токен бота из @BotFather |
   | `ADMIN_TG_ID` | ваш Telegram ID |
   | `ADMIN_SECRET_TOKEN` | длинная случайная строка |
   | `DATABASE_URL` | `sqlite+aiosqlite:////data/karate_mvp.db` — **обязательно**: база должна лежать в `/data`, иначе стирается при каждом деплое |
   | `BASE_URL` | `https://<проект>.<пользователь>.amvera.io` — после шага 4 |

   `BOT_MODE=polling` — значение по умолчанию, задавать не нужно. После изменения
   переменных перезапустите приложение: на этапе сборки переменные не применяются.
4. Включите домен: «Настройки» → «Доменные имена» → «Добавить» → «Бесплатный домен
   Амвера» — приложение получит `https://<проект>.<пользователь>.amvera.io` с SSL.
   Свой домен тоже можно привязать ([инструкция](https://docs.amvera.ru/applications/configuration/network.html)).
5. Обновите Mini App: @BotFather → `/mybots` → *Bot Settings → Configure Mini App* →
   URL `https://<проект>.<пользователь>.amvera.io/`.

Обновление — обычный пуш: `git push origin main` (GitHub) и `git push amvera main:master`.
Полный автодеплой из GitHub: во вкладке «Репозиторий» приложения подключите GitHub —
выберите событие push и ветку `main`, скопируйте адрес вебхука; затем в GitHub
Settings → Webhooks → Add webhook: адрес, Content-type `application/json`, секрет
из Amvera (понадобится GitHub-токен с правами Contents + Webhooks). После этого
достаточно `git push origin main`.

Памятка:

- Локальный `uvicorn` на время проверки прод-бота останавливайте: Telegram разрешает
  только одного получателя апдейтов (ошибка 409).
- Бэкап базы: вкладка «Репозиторий» → папка «Data» → скачать `karate_mvp.db`; у Amvera
  есть и автоматические бэкапы `/data` ([документация](https://docs.amvera.ru/applications/backups.html)).
- Google Drive (опционально): загрузите JSON-ключ сервис-аккаунта во вкладку
  «Репозиторий» → «Data» (файл сохраняется между деплоями) и задайте
  `GOOGLE_CREDENTIALS_FILE=/data/<имя файла>.json` и `GOOGLE_DRIVE_FOLDER_ID`.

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
