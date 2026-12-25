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

/* ── Лендинг `/`: кабинет родителя (CA-002) ─────────────────── */

function cabinetPage() {
  const bootstrap = window.BOOTSTRAP || {};
  const me = bootstrap.me || null;
  const emptyEvents = { active: [], completed: [] };

  return {
    me,
    events: (me && me.events) || emptyEvents,
    viewerAdmin: !!bootstrap.viewer_admin,
    entryMode: bootstrap.entry_mode || "auto", // CA-004: auto для /, cabinet для /family
    entryStatus: "",
    phoneDisplay: "",
    phoneError: "",
    pin: "",
    pinError: "",
    needPin: false,
    submitting: false,
    // «Мои участники» (CA-003)
    adding: false,
    editingId: null,
    deletingId: null,
    form: { full_name: "", birth_date: "", belt_kyu: "" },
    formErrors: {},
    notice: "",
    deleteError: null,
    tg: detectTelegram(),

    async init() {
      if (this.tg) {
        try {
          this.tg.ready();
          this.tg.expand();
        } catch (e) { /* старый клиент — не критично */ }
      }
      if (this.tg && this.tg.initData) {
        // Mini App: вызов выполняется ВСЕГДА (CA-004), даже когда кабинет уже
        // отрисован по cookie — иначе тренер с семейной cookie не попадёт в /admin
        await this.runTgEntry();
        return;
      }
      // вне Telegram (ВК/Max/браузер): кабинет уже отрисован по cookie,
      // иначе остаётся форма входа
    },

    async runTgEntry() {
      this.entryStatus = "Telegram: проверка входа…";
      try {
        const response = await postJSON("/api/tg-entry", {
          init_data: this.tg.initData,
          start_param: (this.tg.initDataUnsafe && this.tg.initDataUnsafe.start_param) || "",
          mode: this.entryMode,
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
        if (data.authenticated && !this.me) {
          // cookie поставлена, но кабинет ещё не отрисован — перезагружаем
          window.location.reload();
          return;
        }
        // Telegram не привязан к семье: вход по телефону + PIN привяжет его (FR-8)
        this.entryStatus = "";
      } catch (e) {
        this.entryStatus = "Нет связи с сервером — проверьте туннель и домен мини-аппа";
        console.warn("[tg-entry] сеть недоступна:", e);
      }
    },

    async goAdmin() {
      // «Кабинет тренера» из кабинета (CA-004): через tg-entry обновляем
      // админ-cookie и переходим по редиректу; при сбое — просто /admin
      try {
        if (this.tg && this.tg.initData) {
          const response = await postJSON("/api/tg-entry", {
            init_data: this.tg.initData,
            start_param: "",
            mode: "auto",
          });
          if (response.ok) {
            const data = await response.json();
            if (data.redirect) {
              window.location.replace(data.redirect);
              return;
            }
          }
        }
      } catch (e) { /* fallback ниже */ }
      window.location.href = "/admin";
    },

    /* --- вход по телефону (+ PIN для существующего номера) --- */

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

    async submitLogin() {
      if (this.submitting) return;
      const digits = this.phoneDisplay.replace(/\D/g, "");
      if (digits.length !== 11) {
        this.phoneError = "Введите номер полностью: 11 цифр";
        return;
      }
      this.phoneError = "";
      if (this.needPin && !/^\d{4}$/.test(this.pin)) {
        this.pinError = "Введите 4-значный код";
        return;
      }
      this.pinError = "";
      this.submitting = true;
      try {
        const response = await postJSON("/api/auth/phone", {
          phone: this.phoneDisplay,
          pin: this.needPin ? this.pin : "",
          login_only: true, // на `/` новые номера не создаются (FR-14)
          init_data: this.tg ? this.tg.initData : "",
        });
        if (response.ok) {
          const data = await response.json();
          if (data.authenticated) {
            this.applyMe(data);
            return;
          }
        }
        const data = await response.json().catch(() => ({}));
        const detail = data.detail || {};
        if (response.status === 404) {
          this.phoneError = "Этот номер ещё не записан — откройте ссылку на мероприятие из чата группы.";
        } else if (detail.code === "pin_required") {
          this.needPin = true; // номер известен: показываем поле PIN
        } else if (detail.code === "invalid_pin") {
          this.pinError = "Неверный код. Осталось попыток: " + detail.attempts_left;
        } else if (response.status === 423 || detail.code === "pin_locked") {
          this.pinError = "Слишком много неверных попыток. Подождите "
            + (detail.minutes || 10) + " мин или попросите тренера сбросить код.";
        } else if (response.status === 400) {
          this.phoneError = "Проверьте номер — должно быть 11 цифр, начиная с 7";
        } else if (response.status === 429) {
          this.phoneError = "Слишком много попыток, подождите минуту";
        } else {
          this.phoneError = "Не получилось войти. Попробуйте ещё раз.";
        }
      } catch (e) {
        this.phoneError = "Нет соединения. Проверьте интернет и попробуйте снова.";
      } finally {
        this.submitting = false;
      }
    },

    applyMe(data) {
      this.me = data;
      this.events = data.events || emptyEvents;
      this.needPin = false;
      this.pin = "";
    },

    /* --- «Мои участники» (CA-003) --- */

    memberYears(m) {
      return [m.birth_date ? m.birth_date + " г. р." : "", m.belt_kyu]
        .filter(Boolean).join(" · ");
    },

    isRegistered(id) {
      return this.events.active.some((card) =>
        card.members.some((m) => m.member_id === id)
      );
    },

    formErr(field) {
      return this.formErrors[field] || "";
    },

    openAdd() {
      this.adding = true;
      this.editingId = null;
      this.form = { full_name: "", birth_date: "", belt_kyu: "" };
      this.formErrors = {};
      this.notice = "";
    },

    openEdit(m) {
      this.adding = false;
      this.editingId = m.id;
      this.form = {
        full_name: m.full_name,
        birth_date: m.birth_date || "",
        belt_kyu: m.belt_kyu || "",
      };
      this.formErrors = {};
      this.notice = "";
    },

    cancelForm() {
      this.adding = false;
      this.editingId = null;
      this.formErrors = {};
    },

    async submitMemberForm() {
      if (this.submitting) return;
      this.formErrors = {};
      this.submitting = true;
      try {
        const url = this.adding
          ? "/api/family/members"
          : `/api/family/members/${this.editingId}/edit`;
        const response = await postJSON(url, this.form);
        if (response.ok) {
          const data = await response.json();
          if (data.ok) {
            const action = data.action;
            this.applyMe(data);
            this.cancelForm();
            if (action === "revived") this.notice = "Профиль возвращён из архива.";
            return;
          }
        }
        if (response.status === 401) {
          // сессия истекла: показываем форму входа
          this.me = null;
          this.events = emptyEvents;
          return;
        }
        const data = await response.json().catch(() => ({}));
        for (const err of data.errors || []) this.formErrors[err.field] = err.message;
        if (!Object.keys(this.formErrors).length) {
          this.formErrors.full_name = "Не получилось сохранить. Попробуйте ещё раз.";
        }
      } catch (e) {
        this.formErrors.full_name = "Нет соединения. Проверьте интернет и попробуйте снова.";
      } finally {
        this.submitting = false;
      }
    },

    askDelete(id) {
      this.deletingId = this.deletingId === id ? null : id;
      this.deleteError = null;
    },

    async deleteMember(m) {
      if (this.submitting) return;
      this.submitting = true;
      try {
        const response = await postJSON(`/api/family/members/${m.id}/delete`, {});
        if (response.ok) {
          const data = await response.json();
          if (data.ok) {
            const action = data.action;
            this.applyMe(data);
            this.deletingId = null;
            this.deleteError = null;
            if (action === "archived") {
              this.notice = "Участник скрыт из списка — его заявки в архиве сохранены.";
            }
            return;
          }
        }
        if (response.status === 401) {
          this.me = null;
          this.events = emptyEvents;
          return;
        }
        const data = await response.json().catch(() => ({}));
        if (data.code === "has_active_registrations") {
          this.deleteError = { events: data.events || [] };
          return;
        }
        this.notice = "Не получилось удалить. Попробуйте ещё раз.";
      } catch (e) {
        this.notice = "Нет соединения. Проверьте интернет и попробуйте снова.";
      } finally {
        this.submitting = false;
      }
    },

    async logout() {
      try { await postJSON("/api/auth/logout", {}); } catch (e) { /* игнорируем */ }
      this.me = null;
      this.events = emptyEvents;
      this.phoneDisplay = "";
      this.pin = "";
      this.needPin = false;
    },

    memberParams(m) {
      return [m.age ? m.age + " лет" : "", m.height_size, m.weight ? m.weight + " кг" : ""]
        .filter(Boolean).join(" · ");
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
    needPin: false,
    pin: "",
    pinError: "",
    newPin: "",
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
      if (!this.ev.is_active || this.ev.status !== "active") {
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
          birth_date: yearOnly((reg && reg.birth_date) || member.birth_date || ""),
          belt_kyu: (reg && reg.belt_kyu) || member.belt_kyu || "",
          age: (reg && reg.age) || "",
          weight: (reg && reg.weight) || "",
          height_size: (reg && reg.height_size) || "",
          comment: (reg && reg.comment) || "",
          club: (reg && reg.club) || "",
          coach: (reg && reg.coach) || "",
          city: (reg && reg.city) || "",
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
      if (this.needPin && !/^\d{4}$/.test(this.pin)) {
        this.pinError = "Введите 4-значный код";
        return;
      }
      this.pinError = "";
      this.submitting = true;
      try {
        const response = await postJSON(
          `/api/auth/phone?event=${encodeURIComponent(this.ev.slug)}`,
          {
            phone: this.phoneDisplay,
            pin: this.needPin ? this.pin : "",
            init_data: this.tg ? this.tg.initData : "",
          }
        );
        if (response.ok) {
          const data = await response.json();
          if (data.authenticated) {
            if (data.is_new) this.newPin = data.pin_code; // показываем сразу (CA-002, FR-6)
            this.useMe(data);
            return;
          }
        }
        const data = await response.json().catch(() => ({}));
        const detail = data.detail || {};
        if (response.status === 400) {
          this.phoneError = "Проверьте номер — должно быть 11 цифр, начиная с 7";
        } else if (detail.code === "pin_required") {
          this.needPin = true; // номер уже записан: просим PIN (CA-002, FR-7)
        } else if (detail.code === "invalid_pin") {
          this.pinError = "Неверный код. Осталось попыток: " + detail.attempts_left;
        } else if (response.status === 423 || detail.code === "pin_locked") {
          this.pinError = "Слишком много неверных попыток. Подождите "
            + (detail.minutes || 10) + " мин или попросите тренера сбросить код.";
        } else if (response.status === 429) {
          this.phoneError = "Слишком много попыток, подождите минуту";
        } else {
          this.phoneError = "Не получилось войти. Попробуйте ещё раз.";
        }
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
        club: "",
        coach: "",
        city: "",
      });
    },

    removeNew(localId) {
      this.newMembers = this.newMembers.filter((m) => m.localId !== localId);
    },

    suggestAge(memberId) {
      const form = this.forms[memberId];
      if (!form || form.age) return;
      const age = ageFromBirthYear(form.birth_date);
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
          club: novel.club,
          coach: novel.coach,
          city: novel.city,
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
      const open = this.ev && this.ev.is_active && this.ev.status === "active";
      this.step = open ? "phone" : "closed";
    },
  };
}

function ageFromBirthYear(value) {
  // принимает «ГГГГ» или полную дату «ДД.ММ.ГГГГ» (старые профили)
  const match = /(\d{4})\s*$/.exec(value || "");
  if (!match) return null;
  const year = parseInt(match[1], 10);
  const now = new Date().getFullYear();
  const age = now - year;
  return age >= 0 && age < 120 ? age : null;
}

/* старые профили могут хранить «ДД.ММ.ГГГГ» — поле ввода теперь только год */
function yearOnly(value) {
  const match = /(\d{4})\s*$/.exec(value || "");
  return match ? match[1] : value || "";
}

/* ── Реестр «Участники клуба» (CA-002): живой поиск ─────────── */

function familiesPage() {
  const bootstrap = window.BOOTSTRAP || {};
  return {
    query: "",
    deleting: null,
    families: bootstrap.families || [],

    filtered() {
      const raw = this.query.trim().toLowerCase();
      if (!raw) return this.families;
      const digits = raw.replace(/\D/g, "");
      return this.families.filter((f) => {
        if (f.search && f.search.includes(raw)) return true;
        // поиск по цифрам телефона («9991234567» или «1234567»)
        if (digits && digits.length >= 3 && (f.phone_raw || "").includes(digits)) return true;
        return false;
      });
    },
  };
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
