---
title: Как работает запись секции
---

# Как работает запись секции — одна ссылка вместо трёх чатов

Тренер создаёт событие в закрытой админке и публикует **одну ссылку**.
Родитель заходит откуда угодно — Telegram, ВК или Max — и записывает своих
спортсменов. Все заявки стекаются в **одну базу**, поэтому тренер получает
единый список, а повторные записи не создают дублей.

```mermaid
flowchart TD
    COACH["🎓 Тренер<br/>закрытая админка /admin"]
    LINK["🔗 Одна и та же ссылка<br/>…/e/turnir-06-12"]
    TG["Telegram<br/>бот шлёт в личку пост<br/>с кнопкой «Открыть»,<br/>запись откроется как Mini App"]
    VK["ВК (VK)<br/>тренер вставляет текст + ссылку<br/>в пост группы,<br/>откроется в браузере"]
    MAX["Max<br/>то же: текст + ссылка<br/>в посте чата,<br/>откроется в браузере"]
    PAGE["📝 Страница записи — одна для всех трёх мессенджеров<br/>телефон → дети (галочки) → вес/рост → «Отправить заявку»<br/>по той же ссылке можно изменить или удалить заявку"]
    DB["🗄 Одна общая база заявок<br/>а не три списка в чатах:<br/>повторная запись того же ребёнка = дубль НЕ создаётся"]
    LIST["📋 Единый список на событие<br/>1. Иванов Петя, 10 лет, 29,5 кг — из Telegram<br/>2. Петров Саша, 11 лет, 35 кг — из ВК<br/>3. Сидоров Миша, 9 лет, 27 кг — из Max"]
    CHAT["💬 «Скопировать список для чата»<br/>вклеить в любой мессенджер"]
    XLSX["📊 «Скачать Excel»<br/>файл .xlsx на телефон"]
    DRIVE["☁️ «Сохранить на Google Диск»<br/>привычное хранилище файлов тренера"]

    COACH -->|"создаёт событие<br/>«Турнир 06.12»"| LINK
    LINK --> TG
    LINK --> VK
    LINK --> MAX
    TG --> PAGE
    VK --> PAGE
    MAX --> PAGE
    PAGE -->|"заявка сохраняется"| DB
    DB -->|"тренер открывает"| LIST
    LIST --> CHAT
    LIST --> XLSX
    LIST --> DRIVE

    classDef coach fill:#fbbf24,stroke:#92400e,color:#1c1917,stroke-width:2px
    classDef src fill:#bfdbfe,stroke:#1d4ed8,color:#0c1420,stroke-width:2px
    classDef core fill:#bbf7d0,stroke:#15803d,color:#0a1a0f,stroke-width:2px
    classDef out fill:#e9d5ff,stroke:#7e22ce,color:#191024,stroke-width:2px
    classDef drive fill:#fed7aa,stroke:#c2410c,color:#251005,stroke-width:3px
    class COACH coach
    class TG,VK,MAX src
    class LINK,PAGE,DB,LIST core
    class CHAT,XLSX out
    class DRIVE drive
```

## Откуда родитель попадает на запись

| Мессенджер | Как открывается |
|---|---|
| Telegram | бот присылает пост в **личку** с кнопкой «Открыть» — запись открывается прямо в Telegram (Mini App) |
| ВК | тренер вставляет текст со ссылкой в пост группы — запись открывается в браузере |
| Max | то же самое: текст + ссылка в посте чата — открывается в браузере |

## Что тренер получает в итоге

- **Единый список** на событие — из всех трёх мессенджеров сразу, у каждой
  заявки видно, откуда пришёл родитель.
- **Без дублей**: если ребёнок уже записан (например, из Telegram), повторная
  запись по ссылке из ВК обновит заявку, а не создаст новую.
- **Выгрузки одной кнопкой**: готовый текст для чата, Excel (.xlsx) и
  сохранение таблицы на Google Диск — в привычное хранилище файлов тренера.
- Родитель может **изменить или удалить** заявку по той же ссылке, пока приём
  открыт — без лишних сообщений тренеру.

<!-- GitHub рендерит блок ```mermaid выше сам, а этот <script> вырезает при показе.
     На GitHub Pages (Jekyll) наоборот: блок остаётся кодом, и диаграмму рисует
     mermaid.js ниже. Один и тот же файл работает в обоих местах. -->
<script src="https://cdn.jsdelivr.net/npm/mermaid@10.9.1/dist/mermaid.min.js"></script>
<script>
  (function () {
    var blocks = document.querySelectorAll('[class*="language-mermaid"]');
    if (!blocks.length || !window.mermaid) return;
    blocks.forEach(function (block) {
      var code = block.tagName === 'CODE' ? block : (block.querySelector('code') || block);
      var holder = document.createElement('pre');
      holder.className = 'mermaid';
      holder.textContent = code.textContent;
      (block.closest('pre') || block).replaceWith(holder);
    });
    mermaid.initialize({ startOnLoad: false });
    mermaid.run({ querySelector: '.mermaid' });
  })();
</script>

<!-- Показ тренеру: достаточно открыть этот файл на GitHub — диаграмма отрисуется.
     Позже можно включить Pages: Settings → Pages → Source «Deploy from a branch»
     → папка /docs — файл станет доступен как страница /scheme -->
