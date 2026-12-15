/*
 * Errands card (custom:errands-card), shipped with the Errands integration.
 *
 * Lists errands (automations labelled "Errand") with re-arm, edit and cancel,
 * and has a form to create one: name, "at date and time" or any trigger,
 * optional conditions, and actions. The trigger, condition and action editors
 * are Home Assistant's own (ha-automation-*); they are not a public API, so
 * when they cannot be loaded the form falls back to JSON text fields.
 */

const CARD_VERSION = "0.1.0";

const STATUS_LABELS = {
  pending: "Pending",
  overdue: "Overdue",
  done: "Done",
  paused: "Paused",
};

const pad = (n) => String(n).padStart(2, "0");

/** Date -> value for <input type="datetime-local"> in the browser's time zone. */
const toLocalInput = (date) =>
  `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}` +
  `T${pad(date.getHours())}:${pad(date.getMinutes())}`;

const escapeHtml = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );

let editorsPromise;

/** Load HA's automation editor elements, which the config panel loads lazily. */
function loadEditors() {
  if (customElements.get("ha-automation-action")) return Promise.resolve(true);
  if (!editorsPromise) {
    editorsPromise = (async () => {
      try {
        const resolver = document.createElement("partial-panel-resolver");
        const routes = resolver._getRoutes({
          x: { component_name: "config", url_path: "x" },
        });
        await routes.routes.x.load();
        const configPanel = document.createElement("ha-panel-config");
        await configPanel.routerOptions.routes.automation.load();
        await Promise.race([
          Promise.all([
            customElements.whenDefined("ha-automation-trigger"),
            customElements.whenDefined("ha-automation-condition"),
            customElements.whenDefined("ha-automation-action"),
          ]),
          new Promise((_, reject) => setTimeout(() => reject(new Error("timeout")), 10000)),
        ]);
        return true;
      } catch (err) {
        // eslint-disable-next-line no-console
        console.warn("errands-card: HA automation editors not available", err);
        return false;
      }
    })();
  }
  return editorsPromise;
}

class ErrandsCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._errands = [];
    this._signature = null;
    this._rearmOpen = null;
    this._formOpen = false;
    this._error = null;
    this._built = false;
  }

  static getStubConfig() {
    return { title: "Errands" };
  }

  setConfig(config) {
    this._config = { title: "Errands", show_done: true, ...config };
    if (this._built) this._renderList();
  }

  getCardSize() {
    return 2 + this._errands.length;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._built) this._build();
    for (const el of this.shadowRoot.querySelectorAll("[data-editor]")) el.hass = hass;
    const signature = this._computeSignature(hass);
    if (signature !== this._signature) {
      this._signature = signature;
      this._refresh();
    }
  }

  get hass() {
    return this._hass;
  }

  connectedCallback() {
    // Re-render every minute so "overdue" shows up without a state change.
    this._timer = setInterval(() => this._renderList(), 60000);
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  /** Changes whenever an automation or a due sensor changes, so we re-fetch. */
  _computeSignature(hass) {
    const parts = [];
    for (const [id, st] of Object.entries(hass.states)) {
      if (id.startsWith("automation.") || id.startsWith("sensor.errand_")) {
        parts.push(id, st.state, st.last_changed, st.attributes.last_triggered ?? "");
      }
    }
    for (const [id, ent] of Object.entries(hass.entities || {})) {
      if (id.startsWith("automation.") && ent.labels?.length) parts.push(id, ent.labels.join(","));
    }
    return parts.join("|");
  }

  async _refresh() {
    try {
      const result = await this._hass.callWS({
        type: "call_service",
        domain: "errands",
        service: "list",
        service_data: {},
        return_response: true,
      });
      this._errands = result.response.errands;
      this._error = null;
    } catch (err) {
      this._error = `Could not load errands: ${err.message || err}`;
    }
    this._renderList();
  }

  async _call(service, data, returnResponse = false) {
    this._error = null;
    try {
      const result = await this._hass.callWS({
        type: "call_service",
        domain: "errands",
        service,
        service_data: data,
        ...(returnResponse ? { return_response: true } : {}),
      });
      return result?.response;
    } catch (err) {
      this._error = err.message || String(err);
      this._renderList();
      throw err;
    }
  }

  // ------------------------------------------------------------------ layout

  _build() {
    this._built = true;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 12px 16px 16px; }
        .header { display: flex; align-items: center; justify-content: space-between; }
        .title { font-size: var(--ha-card-header-font-size, 24px); font-weight: 400; padding: 4px 0 8px; }
        .empty { color: var(--secondary-text-color); padding: 8px 0; }
        .error { color: var(--error-color); padding: 4px 0; white-space: pre-wrap; }
        .row { display: flex; gap: 12px; align-items: center; padding: 8px 0;
               border-top: 1px solid var(--divider-color); }
        .row:first-child { border-top: none; }
        .main { flex: 1; min-width: 0; }
        .name { font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .sub { color: var(--secondary-text-color); font-size: 0.9em;
               overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .chip { font-size: 0.8em; padding: 2px 8px; border-radius: 12px; white-space: nowrap;
                background: var(--secondary-background-color); }
        .chip.pending { color: var(--primary-color); }
        .chip.overdue { color: var(--error-color); }
        .chip.done { color: var(--success-color, #43a047); }
        .chip.paused { color: var(--secondary-text-color); }
        .actions { display: flex; gap: 4px; flex-wrap: wrap; justify-content: flex-end; }
        button { font: inherit; font-size: 0.9em; cursor: pointer; border-radius: 6px;
                 border: 1px solid var(--divider-color); background: none;
                 color: var(--primary-color); padding: 4px 10px; }
        button.primary { background: var(--primary-color); color: var(--text-primary-color, #fff);
                         border-color: var(--primary-color); }
        button.danger { color: var(--error-color); }
        button:disabled { opacity: 0.5; cursor: default; }
        .rearm { display: flex; gap: 8px; align-items: center; padding: 0 0 8px; flex-wrap: wrap; }
        input[type="text"], input[type="datetime-local"], textarea {
          font: inherit; padding: 6px 8px; border-radius: 6px; color: var(--primary-text-color);
          border: 1px solid var(--divider-color); background: var(--card-background-color); }
        textarea { width: 100%; box-sizing: border-box; min-height: 80px; font-family: monospace; }
        form { display: flex; flex-direction: column; gap: 12px; padding-top: 8px;
               border-top: 1px solid var(--divider-color); margin-top: 8px; }
        form label.field { display: flex; flex-direction: column; gap: 4px; font-weight: 500; }
        .when { display: flex; gap: 16px; flex-wrap: wrap; }
        .section-title { font-weight: 500; }
        .hint { color: var(--secondary-text-color); font-size: 0.9em; }
        .form-buttons { display: flex; gap: 8px; justify-content: flex-end; }
      </style>
      <ha-card>
        <div class="header">
          <div class="title"></div>
          <button id="new" class="primary" hidden>New errand</button>
        </div>
        <div id="error" class="error" hidden></div>
        <div id="list"></div>
        <div id="form-host"></div>
      </ha-card>`;
    this.shadowRoot.getElementById("new").addEventListener("click", () => this._openForm());
    const list = this.shadowRoot.getElementById("list");
    list.addEventListener("click", (ev) => this._onListClick(ev));
    // Keep a typed re-arm time when the list re-renders on state changes.
    list.addEventListener("input", (ev) => {
      if (ev.target.dataset.rearmAt) this._rearmValue = ev.target.value;
    });
    this._renderList();
  }

  _status(errand) {
    if (errand.status === "pending" && errand.due && new Date(errand.due) <= new Date()) {
      return "overdue";
    }
    return errand.status;
  }

  _formatDate(iso) {
    if (!iso) return "";
    const lang = this._hass?.locale?.language || navigator.language;
    return new Date(iso).toLocaleString(lang, {
      weekday: "short",
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  _renderList() {
    if (!this._built) return;
    const root = this.shadowRoot;
    root.querySelector(".title").textContent = this._config?.title ?? "Errands";
    const isAdmin = Boolean(this._hass?.user?.is_admin);
    root.getElementById("new").hidden = !isAdmin || this._formOpen;

    const errorEl = root.getElementById("error");
    errorEl.hidden = !this._error;
    errorEl.textContent = this._error || "";

    const errands = this._errands.filter(
      (e) => this._config?.show_done !== false || e.status !== "done",
    );
    const list = root.getElementById("list");
    if (!errands.length) {
      list.innerHTML = `<div class="empty">No errands.</div>`;
      return;
    }
    list.innerHTML = errands
      .map((e) => {
        const status = this._status(e);
        const when = e.due
          ? `Due ${this._formatDate(e.due)}`
          : e.trigger_summary || "";
        const ran = e.last_triggered && status === "done" ? ` · ran ${this._formatDate(e.last_triggered)}` : "";
        const id = escapeHtml(e.entity_id);
        const rearmRow =
          this._rearmOpen === e.entity_id
            ? `<div class="rearm">
                 ${e.due_entity_id ? `<input type="datetime-local" data-rearm-at="${id}"
                     value="${this._rearmValue ?? toLocalInput(this._suggestDue(e))}">` : ""}
                 <button class="primary" data-act="rearm-confirm" data-id="${id}">Arm</button>
                 <button data-act="rearm-close" data-id="${id}">Close</button>
               </div>`
            : "";
        return `
          <div class="row">
            <div class="main">
              <div class="name">${escapeHtml(e.name)}</div>
              <div class="sub" title="${escapeHtml(when)}">${escapeHtml(when)}${escapeHtml(ran)}</div>
            </div>
            <span class="chip ${status}">${STATUS_LABELS[status] || status}</span>
            <div class="actions">
              ${status === "pending" || status === "overdue" ? "" :
                `<button data-act="rearm" data-id="${id}">Re-arm</button>`}
              ${isAdmin ? `<button data-act="edit" data-id="${escapeHtml(e.automation_id)}">Edit</button>` : ""}
              ${status === "pending" || status === "overdue" ?
                `<button data-act="cancel" data-id="${id}">Cancel</button>` : ""}
              ${isAdmin ? `<button class="danger" data-act="delete" data-id="${id}">Delete</button>` : ""}
            </div>
          </div>${rearmRow}`;
      })
      .join("");
  }

  /** Next due time to offer when re-arming: the old time moved forward by whole days. */
  _suggestDue(errand) {
    const now = new Date();
    const due = errand.due ? new Date(errand.due) : new Date(now.getTime() + 3600000);
    while (due <= now) due.setDate(due.getDate() + 1);
    return due;
  }

  async _onListClick(ev) {
    const button = ev.target.closest("button[data-act]");
    if (!button) return;
    const { act, id } = button.dataset;
    if (act === "rearm") {
      this._rearmOpen = id;
      this._rearmValue = undefined;
      this._renderList();
    } else if (act === "rearm-close") {
      this._rearmOpen = null;
      this._renderList();
    } else if (act === "rearm-confirm") {
      const input = this.shadowRoot.querySelector(`[data-rearm-at="${CSS.escape(id)}"]`);
      const data = { entity_id: id };
      if (input) {
        if (!input.value) return;
        data.at = new Date(input.value).toISOString();
      }
      button.disabled = true;
      try {
        await this._call("rearm", data);
        this._rearmOpen = null;
        this._rearmValue = undefined;
      } finally {
        button.disabled = false;
      }
      this._refresh();
    } else if (act === "edit") {
      history.pushState(null, "", `/config/automation/edit/${encodeURIComponent(id)}`);
      window.dispatchEvent(new CustomEvent("location-changed"));
    } else if (act === "cancel") {
      await this._call("cancel", { entity_id: id });
      this._refresh();
    } else if (act === "delete") {
      const errand = this._errands.find((e) => e.entity_id === id);
      // eslint-disable-next-line no-alert
      if (!confirm(`Delete the errand "${errand?.name ?? id}" and its automation?`)) return;
      await this._call("cancel", { entity_id: id, delete: true });
      this._refresh();
    }
  }

  // -------------------------------------------------------------------- form

  async _openForm() {
    this._formOpen = true;
    this._renderList();
    const host = this.shadowRoot.getElementById("form-host");
    host.innerHTML = `<div class="hint">Loading the automation editors…</div>`;
    const editors = await loadEditors();
    this._draft = { triggers: [], conditions: [], actions: [] };
    const inTomorrow = new Date(Date.now() + 86400000);
    inTomorrow.setMinutes(0, 0, 0);

    host.innerHTML = `
      <form>
        <label class="field">Name
          <input type="text" name="name" required placeholder="Switch off the hallway light">
        </label>
        <div>
          <div class="section-title">When</div>
          <div class="when">
            <label><input type="radio" name="when" value="at" checked> At date and time</label>
            <label><input type="radio" name="when" value="trigger"> On a trigger</label>
          </div>
          <div id="when-at" style="padding-top:8px">
            <input type="datetime-local" name="at" value="${toLocalInput(inTomorrow)}">
          </div>
          <div id="when-trigger" hidden></div>
        </div>
        <div>
          <label><input type="checkbox" name="use-conditions"> Only if conditions pass</label>
          <div id="conditions" hidden></div>
        </div>
        <div>
          <div class="section-title">Do</div>
          <div id="actions"></div>
        </div>
        ${editors ? "" : `<div class="hint">Home Assistant's trigger and action editors could not
          be loaded in this version, so enter them as JSON lists, for example
          [{"action": "light.turn_off", "target": {"entity_id": "light.hallway"}}].</div>`}
        <div class="form-buttons">
          <button type="button" id="cancel-form">Cancel</button>
          <button type="submit" class="primary">Save</button>
        </div>
      </form>`;

    const form = host.querySelector("form");
    const mount = (containerId, tag, prop) => {
      const container = form.querySelector(`#${containerId}`);
      if (editors) {
        const el = document.createElement(tag);
        el.dataset.editor = prop;
        el.hass = this._hass;
        el.narrow = false;
        el[prop] = [];
        el.addEventListener("value-changed", (ev) => {
          ev.stopPropagation();
          this._draft[prop] = ev.detail.value;
          el[prop] = ev.detail.value;
        });
        container.appendChild(el);
      } else {
        const ta = document.createElement("textarea");
        ta.dataset.json = prop;
        ta.placeholder = "[]";
        container.appendChild(ta);
      }
    };
    mount("when-trigger", "ha-automation-trigger", "triggers");
    mount("conditions", "ha-automation-condition", "conditions");
    mount("actions", "ha-automation-action", "actions");

    form.addEventListener("change", (ev) => {
      if (ev.target.name === "when") {
        const at = form.elements.when.value === "at";
        form.querySelector("#when-at").hidden = !at;
        form.querySelector("#when-trigger").hidden = at;
      } else if (ev.target.name === "use-conditions") {
        form.querySelector("#conditions").hidden = !ev.target.checked;
      }
    });
    form.querySelector("#cancel-form").addEventListener("click", () => this._closeForm());
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      this._submit(form);
    });
    form.elements.name.focus();
  }

  _closeForm() {
    this._formOpen = false;
    this.shadowRoot.getElementById("form-host").innerHTML = "";
    this._renderList();
  }

  _value(form, prop) {
    const ta = form.querySelector(`[data-json="${prop}"]`);
    if (!ta) return this._draft[prop] || [];
    if (!ta.value.trim()) return [];
    const parsed = JSON.parse(ta.value);
    return Array.isArray(parsed) ? parsed : [parsed];
  }

  async _submit(form) {
    const submit = form.querySelector('button[type="submit"]');
    let data;
    try {
      data = {
        name: form.elements.name.value.trim(),
        actions: this._value(form, "actions"),
      };
      if (form.elements.when.value === "at") {
        if (!form.elements.at.value) throw new Error("Pick a date and time.");
        data.at = new Date(form.elements.at.value).toISOString();
      } else {
        data.triggers = this._value(form, "triggers");
        if (!data.triggers.length) throw new Error("Add a trigger.");
      }
      if (form.elements["use-conditions"].checked) {
        const conditions = this._value(form, "conditions");
        if (conditions.length) data.conditions = conditions;
      }
      if (!data.name) throw new Error("Give the errand a name.");
      if (!data.actions.length) throw new Error("Add an action.");
    } catch (err) {
      this._error = err.message;
      this._renderList();
      return;
    }
    submit.disabled = true;
    try {
      await this._call("create", data, true);
      this._closeForm();
      this._refresh();
    } catch (_err) {
      // _call shows the error.
    } finally {
      submit.disabled = false;
    }
  }
}

if (!customElements.get("errands-card")) {
  customElements.define("errands-card", ErrandsCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "errands-card",
    name: "Errands",
    description: "List, re-arm and create errands (automations that run once).",
    documentationURL: "https://github.com/sefranz/ha-errands",
  });
  // eslint-disable-next-line no-console
  console.info(`%c ERRANDS-CARD %c ${CARD_VERSION} `, "background:#03a9f4;color:#fff", "");
}
