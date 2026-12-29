# coach_app — контекст для Claude

Приложение управления записями на мероприятия секции карате. Родитель заходит по **одной ссылке** из
Telegram (Mini App), ВК или Max и записывает своих спортсменов; тренер видит единый
список, защищённый от дублей. Стек: FastAPI + aiogram 3 + async SQLite + Jinja2 +
Alpine, без Node в проде (собранный `app.css` лежит в репозитории).

Принцип файла: только карта и правила. Детали лежат в файлах по ссылкам — читай их
по мере необходимости, не держи в голове всё (экономия контекста).

## Команды

- запуск: `.venv/bin/uvicorn main:app` — **без `--reload`**, после правок Python рестарт вручную
- тесты: `.venv/bin/python -m pytest -q` — весь набор зелёный перед сдачей работы
- линтер: `.venv/bin/python -m ruff check .`
- стили: правки в `static/css/input.css` → `npm run build:css` (Tailwind v3, Node только для сборки)

## Карта кода

- `main.py` — фабрика приложения, lifespan (бот polling/webhook), мидлварь кэш-заголовков
- `config.py` — Settings из `.env`; `database.py` — движок, прагмы SQLite, `init_db` + лёгкие миграции (`_migrate_sqlite`: ALTER TABLE при старте)
- `models.py` — Account (семья, ключ = телефон, PIN входа), Member (участник), Event (+`status`: active/completed/deleted, флаг `is_active` = приём заявок), Registration (снапшот данных заявки)
- `routers/pages.py` — кабинет родителя `/` (автомаршрут Mini App) и `/family` (ЛК без автомаршрута, «ЛК Участника» тренера), страница события `/e/{slug}`; `routers/api.py` — JSON API родителя и вход тренера из Mini App; `routers/admin.py` — кабинет тренера (события, архив, удаление, реестр семей `/admin/families`, экспорт)
- `services/` — бизнес-логика: `registrations` (upsert заявок), `members` (профили семьи: добавить/править/архивация, CA-003), `exports` (xlsx + список для чата), `events` (slug, посты), `google_drive`, `accounts`
- `templates/` + `static/js/app.js` — Jinja2 + Alpine; данные страницы передаются через `window.BOOTSTRAP` (JSON в `<script>`)
- `bot.py` — aiogram: пост события ботом тренеру в личку (дальше пересылает в чат группы)

## Навигация по документации

- `docs/features/index.md` — процесс фич (CA-XXX) и **полный список граблей проекта**. Читать перед любой новой работой по коду.
- `docs/features/CA-*.md` — спеки фич (шаблон: `docs/features/_template.md`).
- `docs/` — docsify-сайт документации (`index.html`, `_navbar.md`, `docs/README.md` — главная); `docs/scheme.md` — mermaid-схема потока записи.
- `docs/README.md` — установка, деплой Amvera, привязка Google Drive.

## Грабли-топ (весь список — в `docs/features/index.md`)

- В модулях с FastAPI-обработчиками **нельзя** `from __future__ import annotations` — `Request` начинает парситься как query-параметр.
- Любая правка `app.js`/`app.css` → поднять `?v=` в `templates/base.html` (Telegram-вебвью кэширует статику намертво).
- Amvera: БД в персистентном `/data`, `DATABASE_URL` задаётся переменными окружения (`.env` в git не ходит); локально — `./data/karate_mvp.db`. Схема-миграции применяются при старте.
- Ровно один uvicorn-воркер (два = два poller'а, Telegram вернёт 409).
- Cookie-сессии читаются из `request`: после входа в том же запросе `account_id` передавать явно.
- `initData` приходит в URL-фрагменте — серверу недоступен; автомаршрут Mini App только через JS-вызов `/api/tg-entry`.
- Приватность (152-ФЗ): чужие данные на публичных страницах не показывать — общий список только в админке.

## Правила работы

- Коммиты и push — только по явной команде пользователя.
- Новая фича: спека CA-XXX по шаблону, реализация после статуса «согласовано»,
  сдача — зелёный pytest + ruff + заполненный раздел «Заметки исполнителя».
