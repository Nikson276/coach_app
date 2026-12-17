/* Alpine-компоненты: страница события (родители) и админ-страница (копирование).
   Загружается до alpine.min.js (оба defer — порядок сохраняется). */

function postJSON(url, payload) {
  return fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload || {}),
  });
}

function detectTelegram() {
  return typeof window !== "undefined" &&
    window.Telegram && window.Telegram.WebApp &&
    typeof window.Telegram.WebApp.initData === "string"
    ? window.Telegram.WebApp
    : null;
}

/* ── Лендинг `/`: автомаршрут внутри Mini App ───────────────── */

function tgEntryPage() {
  return {
    entryStatus: "",
    async init() {
      const tg = detectTelegram();
      // вне Telegram (ВК/Max/браузер) лендинг просто остаётся заглушкой
      if (!tg) return;
      // видимый маркер: строка появляется только на свежей странице в Telegram
      this.entryStatus = "Telegram: проверка входа…";
      if (!tg.initData) {
        this.entryStatus = "Telegram: пустой initData — откройте мини-апп из бота";
        console.warn("[tg-entry] initData пуст");
        return;
      }
      const startParam = (tg.initDataUnsafe && tg.initDataUnsafe.start_param) || "";
      try {
        const response = await postJSON("/api/tg-entry", {
          init_data: tg.initData,
          start_param: startParam,
        });
        if (!response.ok) {
          this.entryStatus = "Сервер ответил " + response.status + " на /api/tg-entry";
          console.warn("[tg-entry] сервер ответил", response.status);
          return;
        }
        const data = await response.json();
        if (data.redirect) {
          window.location.replace(data.redirect);
          return;
        }
        this.entryStatus = ""; // обычный пользователь: остаёмся на заглушке
      } catch (e) {
        this.entryStatus = "Нет связи с сервером — проверьте туннель и домен мини-аппа";
        console.warn("[tg-entry] сеть недоступна:", e);
      }
    },
  };
}

/* ── Публичная страница события ─────────────────────────────── */

function eventPage() {
  const bootstrap = window.BOOTSTRAP || {};
  let newMemberSeq = 0;

  return {
    ev: bootstrap.event || {},
    step: "loading",
    phoneDisplay: "",
    phoneError: "",
    phone: "",
    me: null,
    members: [],
    newMembers: [],
    selected: {},
    forms: {},
    submitting: false,
    fieldErrors: {},
    payloadKeys: [],
    results: [],
    successMessage: "",
    errorMessage: "",
    tg: detectTelegram(),

    async init() {
      if (this.tg) {
        try {
          this.tg.ready();
          this.tg.expand();
          if (this.tg.disableVerticalSwipes) this.tg.disableVerticalSwipes();
        } catch (e) { /* старый клиент — не критично */ }
      }
      if (!this.ev || !this.ev.slug) {
        this.errorMessage = "Событие не найдено.";
        this.step = "error";
        return;
      }
      if (!this.ev.is_active) {
        this.step = "closed";
        return;
      }
      if (bootstrap.me) {
        this.useMe(bootstrap.me);
        return;
      }
      // Mini App: пробуем авторизоваться по initData
      if (this.tg && this.tg.initData) {
        try {
          const response = await postJSON(
            `/api/auth/telegram?event=${encodeURIComponent(this.ev.slug)}`,
            { init_data: this.tg.initData }
          );
          if (response.ok) {
            const data = await response.json();
            if (data.authenticated) {
              this.useMe(data);
              return;
            }
          }
        } catch (e) { /* сеть — покажем шаг телефона */ }
      }
      this.step = "phone";
    },

    useMe(me) {
      this.me = me;
      this.phone = me.phone || "";
      this.members = me.members || [];
      this.selected = {};
      this.forms = {};
      for (const member of this.members) {
        this.selected[member.id] = !!member.registered;
        const reg = member.registered ? member.registration : null;
        this.forms[member.id] = {
          full_name: member.full_name,
          birth_date: (reg && reg.birth_date) || member.birth_date || "",
          belt_kyu: (reg && reg.belt_kyu) || member.belt_kyu || "",
          age: (reg && reg.age) || "",
          weight: (reg && reg.weight) || "",
          height_size: (reg && reg.height_size) || "",
          comment: (reg && reg.comment) || "",
        };
      }
      this.step = "members";
    },

    /* --- телефон --- */

    formatPhone() {
      let digits = this.phoneDisplay.replace(/\D/g, "");
      if (digits.startsWith("8")) digits = "7" + digits.slice(1);
      if (digits && !digits.startsWith("7")) digits = "7" + digits;
      digits = digits.slice(0, 11);
      let out = "";
      if (digits.length > 0) out = "+7";
      if (digits.length > 1) out += " (" + digits.slice(1, 4);
      if (digits.length >= 4) out += ")";
      if (digits.length > 4) out += " " + digits.slice(4, 7);
      if (digits.length > 7) out += "-" + digits.slice(7, 9);
      if (digits.length > 9) out += "-" + digits.slice(9, 11);
      this.phoneDisplay = out;
    },

    async submitPhone() {
      if (this.submitting) return;
      const digits = this.phoneDisplay.replace(/\D/g, "");
      if (digits.length !== 11) {
        this.phoneError = "Введите номер полностью: 11 цифр";
        return;
      }
      this.phoneError = "";
      this.submitting = true;
      try {
        const response = await postJSON(
          `/api/auth/phone?event=${encodeURIComponent(this.ev.slug)}`,
          { phone: this.phoneDisplay, init_data: this.tg ? this.tg.initData : "" }
        );
        if (response.status === 400) {
          this.phoneError = "Проверьте номер — должно быть 11 цифр, начиная с 7";
          return;
        }
        if (response.status === 429) {
          this.phoneError = "Слишком много попыток, подождите минуту";
          return;
        }
        if (!response.ok) {
          this.phoneError = "Не получилось войти. Попробуйте ещё раз.";
          return;
        }
        const data = await response.json();
        if (data.authenticated) this.useMe(data);
        else this.phoneError = "Не получилось войти. Попробуйте ещё раз.";
      } catch (e) {
        this.phoneError = "Нет соединения. Проверьте интернет и попробуйте снова.";
      } finally {
        this.submitting = false;
      }
    },

    /* --- участники --- */

    addNew() {
      newMemberSeq += 1;
      const id = -newMemberSeq;
      this.newMembers.push({
        localId: id,
        full_name: "",
        birth_date: "",
        belt_kyu: "",
        age: "",
        weight: "",
        height_size: "",
        comment: "",
      });
    },

    removeNew(localId) {
      this.newMembers = this.newMembers.filter((m) => m.localId !== localId);
    },

    formatDate(memberId) {
      const form = this.forms[memberId];
      if (!form) return;
      const digits = form.birth_date.replace(/\D/g, "").slice(0, 8);
      let out = digits.slice(0, 2);
      if (digits.length > 2) out += "." + digits.slice(2, 4);
      if (digits.length > 4) out += "." + digits.slice(4, 8);
      form.birth_date = out;
    },

    suggestAge(memberId) {
      const form = this.forms[memberId];
      if (!form || form.age) return;
      const age = ageFromBirthDate(form.birth_date);
      if (age !== null) form.age = String(age);
    },

    err(key, field, isNew) {
      const prefix = isNew ? "n" + key : "m" + key;
      return this.fieldErrors[prefix + ":" + field] || "";
    },

    selectedCount() {
      return Object.values(this.selected).filter(Boolean).length + this.newMembers.length;
    },

    async submit() {
      if (this.submitting) return;
      // записанные участники, с которых сняли галочку, будут удалены из заявки
      const removeIds = this.members
        .filter((m) => m.registered && !this.selected[m.id])
        .map((m) => m.id);
      if (this.selectedCount() === 0 && removeIds.length === 0) {
        this.errorMessage = "Отметьте хотя бы одного участника или добавьте нового.";
        this.step = "error";
        return;
      }
      this.submitting = true;
      this.fieldErrors = {};
      this.payloadKeys = [];

      const membersPayload = [];
      for (const member of this.members) {
        if (!this.selected[member.id]) continue;
        this.payloadKeys.push({ key: "m" + member.id, isNew: false });
        membersPayload.push({ member_id: member.id, ...this.forms[member.id] });
      }
      for (const novel of this.newMembers) {
        this.payloadKeys.push({ key: "n" + novel.localId, isNew: true });
        membersPayload.push({
          member_id: null,
          full_name: novel.full_name,
          birth_date: novel.birth_date,
          belt_kyu: novel.belt_kyu,
          age: novel.age,
          weight: novel.weight,
          height_size: novel.height_size,
          comment: novel.comment,
        });
      }

      const payload = { members: membersPayload };
      if (removeIds.length) payload.remove_member_ids = removeIds;

      try {
        const response = await postJSON(
          `/api/events/${encodeURIComponent(this.ev.slug)}/registrations`,
          payload
        );
        if (response.status === 409) {
          this.step = "closed";
          return;
        }
        if (response.status === 422) {
          const data = await response.json();
          const errors = data.errors || [];
          for (const item of errors) {
            const mapped = this.payloadKeys[item.index];
            if (mapped) {
              this.fieldErrors[mapped.key + ":" + item.field] = item.message;
            }
          }
          if (errors.length === 0) {
            this.errorMessage = "Проверьте заполненные поля.";
            this.step = "error";
          }
          return;
        }
        if (!response.ok) {
          this.errorMessage = "Не удалось отправить заявку. Попробуйте ещё раз.";
          this.step = "error";
          return;
        }
        const data = await response.json();
        this.results = data.results || [];
        this.successMessage = data.message || "Готово!";
        this.step = "success";
      } catch (e) {
        this.errorMessage = "Нет соединения. Проверьте интернет и попробуйте снова.";
        this.step = "error";
      } finally {
        this.submitting = false;
      }
    },

    async backToMembers() {
      // подтягиваем свежее состояние (кто записан, какие данные сохранены)
      try {
        const response = await fetch(
          `/api/me?event=${encodeURIComponent(this.ev.slug)}`
        );
        if (response.ok) {
          const data = await response.json();
          this.useMe(data);
          return;
        }
      } catch (e) { /* остаёмся на текущем состоянии */ }
      this.step = "members";
    },

    async logout() {
      try { await postJSON("/api/auth/logout", {}); } catch (e) { /* игнорируем */ }
      this.me = null;
      this.phone = "";
      this.members = [];
      this.newMembers = [];
      this.step = this.ev && this.ev.is_active ? "phone" : "closed";
    },
  };
}

function ageFromBirthDate(value) {
  const match = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(value || "");
  if (!match) return null;
  const day = parseInt(match[1], 10);
  const month = parseInt(match[2], 10);
  const year = parseInt(match[3], 10);
  const birth = new Date(year, month - 1, day);
  if (birth.getFullYear() !== year || birth.getMonth() !== month - 1 || birth.getDate() !== day) {
    return null;
  }
  const today = new Date();
  let age = today.getFullYear() - year;
  const beforeBirthday =
    today.getMonth() < month - 1 ||
    (today.getMonth() === month - 1 && today.getDate() < day);
  if (beforeBirthday) age -= 1;
  return age >= 0 && age < 120 ? age : null;
}

/* ── Админ-страница события: копирование и подтверждения ────── */

async function copyText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (e) { /* пробуем запасной путь */ }
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.focus();
  textarea.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
  document.body.removeChild(textarea);
  return ok;
}

/* Rich-копирование: кладём в буфер и plain, и text/html — Telegram при
   вставке понимает html-флейвор и показывает жирный как в сообщении. */
async function copyRich(html, plain) {
  if (navigator.clipboard && window.ClipboardItem && navigator.clipboard.write && window.isSecureContext) {
    try {
      await navigator.clipboard.write([
        new ClipboardItem({
          "text/plain": new Blob([plain], { type: "text/plain" }),
          "text/html": new Blob([html], { type: "text/html" }),
        }),
      ]);
      return true;
    } catch (e) { /* нет поддержки rich-буфера — обычный текст */ }
  }
  return copyText(plain);
}

function adminEventPage() {
  const bootstrap = window.BOOTSTRAP || {};
  return {
    copied: "",
    data: bootstrap.data || {},
    deleting: null,

    async copy(kind) {
      let ok;
      if (kind === "tgPost") {
        // в html-флейворе \n не разрывает строку (пробелы схлопываются) —
        // переносами в HTML являются <br>; plain-версия несёт \n как есть
        const html = (this.data.tgPost || "").replace(/\n/g, "<br>");
        ok = await copyRich(html, this.data.tgPostPlain || "");
      } else {
        ok = await copyText(this.data[kind] || "");
      }
      this.copied = ok ? kind : "fail:" + kind;
      setTimeout(() => { this.copied = ""; }, 2000);
    },

    exportXlsx() {
      // В Telegram webview обычная ссылка <a download> не работает: файл
      // открывается прямо в окне мини-аппа и «назад» нет. Правильный путь —
      // WebApp.downloadFile (Bot API 8.0+), запасной — внешний браузер,
      // там скачивание работает, а мини-апп остаётся открытым.
      const url = new URL(this.data.xlsxUrl || "", window.location.origin).href;
      const filename = this.data.xlsxName || "export.xlsx";
      const tg = detectTelegram();
      if (tg && typeof tg.downloadFile === "function") {
        try {
          tg.downloadFile(url, filename);
          return;
        } catch (e) { console.warn("downloadFile не сработал:", e); }
      }
      if (tg && typeof tg.openLink === "function") {
        tg.openLink(url);
        return;
      }
      window.location.href = url; // обычный браузер
    },
  };
}
