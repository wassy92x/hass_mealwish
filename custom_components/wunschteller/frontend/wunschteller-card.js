/*
 * Wunschteller – Dashboard-Karte der Integration „Wunschteller“.
 *
 * Modi:
 *   kinder      Übersicht, Personenwahl, Vorschläge, Bildraster, Beilagen, Wünschen
 *   erwachsene  Übersicht, Status, Bildauswahl, Fest hinzufügen, Heute kochen,
 *               Speiseplan und offene Wünsche
 *
 * Alle Daten kommen aus einer Antwort von wunschteller.katalog_abrufen. Änderungen
 * laufen über die Aktionen der Integration und die To-do-Aktionen; die Regeln prüft
 * immer der Server. Bilder kommen über die Bild-Durchleitung der Integration und
 * werden mit auth/sign_path signiert.
 */

const DOMAIN = "wunschteller";
const CHUNK = 24;
const SIGN_SECONDS = 24 * 3600;
const WEEKDAYS = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const parseDay = (iso) => {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
};
const daysBetween = (fromIso, toIso) => Math.round((parseDay(toIso) - parseDay(fromIso)) / 86400000);
const shortDay = (iso) => {
  const d = parseDay(iso);
  return `${WEEKDAYS[d.getDay()]} ${d.getDate()}.${d.getMonth() + 1}.`;
};
const initials = (name) =>
  String(name || "?")
    .split(/\s+/)
    .map((part) => part[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

class WunschtellerCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("wunschteller-card-editor");
  }

  static getStubConfig() {
    return { modus: "kinder" };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;
    this._error = null;
    this._loading = false;
    this._watchKey = "";
    this._signed = new Map();
    this._person = null; // gewähltes Kind
    this._ui = { tab: "", search: "", filter: "alle", sort: "beliebt", hideBlocked: false, shown: CHUNK };
    this._pending = null; // Kinder: {dish, sides, replace?, swap?}
    this._selected = null; // Erwachsene: {dish, side, day}
    this._busy = false;
  }

  setConfig(config) {
    const modus = config?.modus ?? "kinder";
    if (!["kinder", "erwachsene"].includes(modus)) {
      throw new Error("modus muss „kinder“ oder „erwachsene“ sein");
    }
    this._config = { ...config, modus };
    if (this._data) this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first) {
      this._load();
      return;
    }
    const key = this._computeWatchKey();
    if (key !== this._watchKey) {
      this._watchKey = key;
      clearTimeout(this._reloadTimer);
      this._reloadTimer = setTimeout(() => this._load(), 300);
    }
  }

  get hass() {
    return this._hass;
  }

  getCardSize() {
    return 12;
  }

  getGridOptions() {
    return { columns: "full", min_columns: 6 };
  }

  connectedCallback() {
    if (this._hass && !this._data && !this._loading) this._load();
  }

  disconnectedCallback() {
    this._observer?.disconnect();
    clearTimeout(this._reloadTimer);
  }

  // --- Daten ---------------------------------------------------------------------

  _computeWatchKey() {
    const ids = this._data?.entitaeten ?? [];
    return ids.map((id) => `${id}:${this._hass.states[id]?.last_updated ?? ""}`).join("|");
  }

  async _load() {
    if (!this._hass || this._loading) return;
    this._loading = true;
    try {
      const result = await this._hass.callWS({
        type: "call_service",
        domain: DOMAIN,
        service: "katalog_abrufen",
        service_data: {},
        return_response: true,
      });
      this._data = result.response;
      this._error = null;
      this._watchKey = this._computeWatchKey();
      this._adoptPerson();
    } catch (err) {
      this._error = err?.message || String(err);
    } finally {
      this._loading = false;
    }
    this._render();
  }

  _adoptPerson() {
    const me = this._data.ich;
    if (me.rolle === "kid") {
      this._person = me.person;
    } else if (this._person && !this._data.kinder.some((k) => k.person === this._person)) {
      this._person = null;
    }
  }

  get _isKidsMode() {
    return this._config.modus === "kinder";
  }

  get _kid() {
    return this._data?.kinder.find((k) => k.person === this._person) ?? null;
  }

  _dish(id) {
    return this._dishIndex?.get(id);
  }

  _side(id) {
    return this._sideIndex?.get(id);
  }

  _indexData() {
    if (this._indexedFrom === this._data) return;
    this._indexedFrom = this._data;
    this._dishIndex = new Map(this._data.gerichte.map((d) => [d.id, d]));
    this._sideIndex = new Map(this._data.beilagen.map((s) => [s.id, s]));
    this._wishedBy = new Map();
    for (const kid of this._data.kinder) {
      for (const wish of kid.wuensche) {
        const list = this._wishedBy.get(wish.gericht) ?? [];
        list.push({ kid, wish });
        this._wishedBy.set(wish.gericht, list);
      }
    }
    this._inWindow = new Map(this._data.fenster.map((e) => [e.gericht, e]));
  }

  // --- Bilder --------------------------------------------------------------------

  _sign(path) {
    if (!path) return Promise.resolve(null);
    let promise = this._signed.get(path);
    if (!promise) {
      promise = this._hass
        .callWS({ type: "auth/sign_path", path, expires: SIGN_SECONDS })
        .then((res) => this._hass.hassUrl(res.path))
        .catch(() => {
          this._signed.delete(path);
          return null;
        });
      this._signed.set(path, promise);
    }
    return promise;
  }

  _hydrateImages(root) {
    root.querySelectorAll("img[data-src]").forEach((img) => {
      const path = img.dataset.src;
      img.removeAttribute("data-src");
      this._sign(path).then((url) => {
        if (url) img.src = url;
        else img.classList.add("broken");
      });
    });
  }

  _img(path, alt, cls = "") {
    if (!path) return `<div class="noimg ${cls}">${esc(initials(alt))}</div>`;
    return `<img class="${cls}" data-src="${esc(path)}" alt="${esc(alt)}" loading="lazy">`;
  }

  _avatar(kid, cls = "avatar") {
    if (kid.bild) {
      return `<img class="${cls}" src="${esc(this._hass.hassUrl(kid.bild))}" alt="${esc(kid.name)}" title="${esc(kid.name)}">`;
    }
    return `<span class="${cls} initials" title="${esc(kid.name)}">${esc(initials(kid.name))}</span>`;
  }

  // --- Regeln für die Anzeige ----------------------------------------------------

  _dishStatus(dish, kid) {
    const today = this._data.heute;
    const window = this._inWindow.get(dish.id);
    const status = { wishedBy: this._wishedBy.get(dish.id) ?? [], window, reason: null, own: null };
    if (kid) status.own = kid.wuensche.find((w) => w.gericht === dish.id) ?? null;
    if (window && window.herkunft !== "idea") status.locked = true;
    if (dish.geplant_am) {
      status.reason = `kommt am ${shortDay(dish.geplant_am)}`;
    } else if (dish.gesperrt_bis && dish.zuletzt_gekocht) {
      const ago = daysBetween(dish.zuletzt_gekocht, today);
      status.reason = ago === 0 ? "gibt es heute" : `gab es vor ${ago} ${ago === 1 ? "Tag" : "Tagen"}`;
    } else if (window?.herkunft === "fixed") {
      status.reason = "kommt sicher";
    } else if (kid && !status.own && !dish.schnell && kid.aufwendig_frei === 0) {
      const max = this._data.grenzen.aufwendig;
      status.reason = `${max} von ${max} aufwendig`;
    }
    status.selectable = !status.reason || (status.own && !status.reason.startsWith("kommt"));
    if (status.own) status.selectable = true;
    return status;
  }

  _popularity(dish, kid) {
    return kid ? (kid.beliebt[dish.id] ?? 0) : (this._data.familie_beliebt[dish.id] ?? 0);
  }

  _filteredDishes() {
    const kid = this._isKidsMode ? this._kid : null;
    const { tab, search, filter, sort, hideBlocked } = this._ui;
    const needle = search.trim().toLocaleLowerCase("de");
    let list = this._data.gerichte.filter((dish) => {
      if (tab && !dish.kategorien.includes(tab)) return false;
      if (filter === "schnell" && !dish.schnell) return false;
      if (filter === "aufwendig" && dish.schnell) return false;
      if (needle && !dish.name.toLocaleLowerCase("de").includes(needle)) return false;
      if (hideBlocked && !this._dishStatus(dish, kid).selectable) return false;
      return true;
    });
    const byName = (a, b) => a.name.localeCompare(b.name, "de");
    if (sort === "az") {
      list.sort(byName);
    } else if (sort === "lange") {
      const key = (d) => d.zuletzt_gekocht ?? "0000-00-00";
      list.sort((a, b) => key(a).localeCompare(key(b)) || byName(a, b));
    } else {
      // Beliebt: eigene Wünsche, dann die der Familie, bei Gleichstand länger nicht gegessen.
      const family = this._data.familie_beliebt;
      const key = (d) => d.zuletzt_gekocht ?? "0000-00-00";
      list.sort(
        (a, b) =>
          this._popularity(b, kid) - this._popularity(a, kid) ||
          (family[b.id] ?? 0) - (family[a.id] ?? 0) ||
          key(a).localeCompare(key(b)) ||
          byName(a, b),
      );
    }
    return list;
  }

  // --- Darstellung ---------------------------------------------------------------

  _render() {
    const root = this.shadowRoot;
    if (!this._data) {
      root.innerHTML = `<style>${STYLE}</style><ha-card><div class="msg">${
        this._error ? `Wunschteller nicht erreichbar: ${esc(this._error)}` : "Lade Wunschteller …"
      }</div></ha-card>`;
      return;
    }
    this._indexData();
    const title = this._config.titel;
    root.innerHTML = `<style>${STYLE}</style>
      <ha-card>
        ${title ? `<h1 class="title">${esc(title)}</h1>` : ""}
        ${this._error ? `<div class="error">${esc(this._error)}</div>` : ""}
        <section id="overview">${this._overviewHtml()}</section>
        ${this._isKidsMode ? this._kidsHtml() : this._adultsHtml()}
      </ha-card>`;
    this._bind();
    this._hydrateImages(root);
    this._observeSentinel();
  }

  _renderPart(id, html) {
    const el = this.shadowRoot.getElementById(id);
    if (!el) return this._render();
    el.innerHTML = html;
    this._hydrateImages(el);
    if (id === "grid") this._observeSentinel();
  }

  _overviewHtml() {
    const adult = !this._isKidsMode && this._data.ich.rolle === "adult";
    const days = this._data.tage
      .map((day) => {
        const dish = day.gericht ? this._dish(day.gericht) : null;
        const label = day.datum === this._data.heute ? "Heute" : shortDay(day.datum);
        let body;
        if (day.name) {
          const side = day.beilage_name ? ` mit ${esc(day.beilage_name)}` : "";
          body = `${this._img(dish?.bild, day.name, "dayimg")}<div class="dayname">${esc(day.name)}${side}</div>`;
          if (adult) body += `<button class="link" data-action="strike" data-day="${day.datum}">Streichen</button>`;
        } else if (day.abwesend) {
          body = `<div class="dayempty">unterwegs</div>`;
        } else {
          body = `<div class="dayempty">offen</div>`;
        }
        const hints = (day.wunschtage ?? [])
          .map((h) => {
            const kid = this._data.kinder.find((k) => k.person === h.person);
            const name = this._dish(h.gericht)?.name ?? "";
            return kid ? `<span class="hint-item" title="${esc(`${kid.name} wünscht sich ${name}`)}">${this._avatar(kid, "badge")}<span>${esc(name)}</span></span>` : "";
          })
          .join("");
        const hintHtml = hints ? `<div class="dayhints" title="Wunschtag – nur ein Hinweis">${hints}</div>` : "";
        return `<div class="day ${day.datum === this._data.heute ? "today" : ""}"><div class="daylabel">${label}</div>${body}${hintHtml}</div>`;
      })
      .join("");
    const fixed = this._data.fenster.filter((e) => e.herkunft === "fixed");
    const fixedRow = fixed.length
      ? `<div class="sub">Kommt sicher, Tag noch offen</div><div class="row">${fixed
          .map((e) => this._miniTile(e.gericht, e.beilage))
          .join("")}</div>`
      : "";
    return `<div class="sub">Das gibt es sicher</div><div class="days">${days}</div>${fixedRow}`;
  }

  _miniTile(dishId, sideId, extra = "") {
    const dish = this._dish(dishId);
    const side = sideId ? this._side(sideId) : null;
    const name = dish?.name ?? "Unbekanntes Gericht";
    return `<div class="mini">${this._img(dish?.bild, name, "miniimg")}<div class="mininame">${esc(name)}${
      side ? ` <span class="muted">mit ${esc(side.name)}</span>` : ""
    }</div>${extra}</div>`;
  }

  // Kinder

  _kidsHtml() {
    const kid = this._kid;
    const me = this._data.ich;
    const picker =
      me.rolle === "kid"
        ? ""
        : `<section class="people">${this._data.kinder
            .map(
              (k) =>
                `<button class="person ${k.person === this._person ? "active" : ""}" data-action="person" data-person="${esc(k.person)}">${this._avatar(k, "avatar big")}<span>${esc(k.name)}</span></button>`,
            )
            .join("")}</section>`;
    if (!kid) {
      return `${picker}<div class="msg">${this._data.kinder.length ? "Wer wünscht sich etwas? Tippe auf dein Bild." : "Es sind noch keine Kinder eingerichtet."}</div>`;
    }
    return `${picker}
      <section id="kidstatus">${this._kidStatusHtml(kid)}</section>
      <section id="pending">${this._pendingHtml()}</section>
      <section id="suggestions">${this._suggestionsHtml(kid)}</section>
      ${this._controlsHtml()}
      <section id="grid" class="grid">${this._gridHtml()}</section>`;
  }

  _kidStatusHtml(kid) {
    const elaborate = kid.aufwendig_frei;
    const counter =
      kid.frei === 0
        ? "Deine Wunschliste ist voll. Tippe ein Gericht an, um einen Wunsch zu tauschen."
        : `Noch ${kid.frei} ${kid.frei === 1 ? "Wunsch" : "Wünsche"} frei, davon ${elaborate} aufwendig.`;
    const drag = `<span class="dragme" data-drag="1" title="Auf ein Gericht ziehen">${this._avatar(kid, "avatar")}</span>`;
    return `<div class="counter">${drag}<span>${esc(counter)}</span></div>`;
  }

  _suggestionsHtml(kid) {
    const top = this._data.gerichte
      .filter((d) => {
        if (!(kid.beliebt[d.id] > 0)) return false;
        const status = this._dishStatus(d, kid);
        return status.selectable && !status.own;
      })
      .sort((a, b) => kid.beliebt[b.id] - kid.beliebt[a.id] || a.name.localeCompare(b.name, "de"))
      .slice(0, 8);
    if (!top.length) return "";
    return `<div class="sub">Deine Lieblinge</div><div class="row">${top
      .map((d) => this._tileHtml(d, `${kid.beliebt[d.id]}× gewünscht`))
      .join("")}</div>`;
  }

  _pendingHtml() {
    const pending = this._pending;
    if (!pending) return "";
    const dish = this._dish(pending.dish);
    const kid = this._kid;
    if (pending.swap) {
      const open = kid.wuensche.filter((w) => !w.gesperrt);
      return `<div class="panel"><div class="paneltitle">Liste voll – welchen Wunsch tauschst du gegen ${esc(dish.name)}?</div>
        <div class="row">${open
          .map(
            (w) =>
              `<button class="tilebtn" data-action="swap" data-uid="${esc(w.uid)}">${this._miniTile(w.gericht, w.beilage)}</button>`,
          )
          .join("")}</div>
        ${open.length ? "" : `<div class="muted">Alle deine Wünsche stehen schon im Speiseplan.</div>`}
        <button class="secondary" data-action="cancel">Abbrechen</button></div>`;
    }
    const preselect = pending.side;
    const sideButtons = dish.beilagen
      .map((id) => this._side(id))
      .filter(Boolean)
      .map(
        (side) =>
          `<button class="sidetile ${preselect === side.id ? "active" : ""}" data-action="side" data-side="${esc(side.id)}">${this._img(side.bild, side.name, "sideimg")}<span>${esc(side.name)}</span></button>`,
      )
      .join("");
    const sides = sideButtons
      ? `<div class="sub">Mit welcher Beilage?</div><div class="row">${sideButtons}<button class="sidetile ${preselect === null ? "active" : ""}" data-action="side" data-side=""><div class="noimg sideimg">?</div><span>egal</span></button></div>`
      : "";
    // Wunschtag: jeder Tag höchstens einmal je Kind; ein ersetzter Wunsch gibt seinen Tag frei.
    const used = new Map(
      kid.wuensche.filter((w) => w.wunschtag && w.uid !== pending.replace).map((w) => [w.wunschtag, w]),
    );
    const dayChips = this._data.tage
      .map((day) => {
        const taken = used.get(day.datum);
        const label = day.datum === this._data.heute ? "Heute" : shortDay(day.datum);
        const title = taken ? `Schon belegt: ${this._dish(taken.gericht)?.name ?? ""}` : "";
        return `<button class="chip ${pending.day === day.datum ? "active" : ""}" data-action="wish-day" data-day="${day.datum}" ${taken ? "disabled" : ""} title="${esc(title)}">${label}${taken ? " ✓" : ""}</button>`;
      })
      .join("");
    return `<div class="panel"><div class="paneltitle">${esc(dish.name)}</div>
      ${sides}
      <div class="sub">Für einen bestimmten Tag?</div>
      <div class="chips"><button class="chip ${pending.day ? "" : "active"}" data-action="wish-day" data-day="">egal</button>${dayChips}</div>
      <div class="muted">Der Tag ist nur ein Hinweis für die Erwachsenen.</div>
      <div class="actions"><button class="primary" data-action="confirm-wish">Wünschen</button><button class="secondary" data-action="cancel">Abbrechen</button></div></div>`;
  }

  _controlsHtml() {
    const { tab, search, filter, sort, hideBlocked } = this._ui;
    const tabs = ["", ...this._data.kategorien]
      .map(
        (c) =>
          `<button class="tab ${c === tab ? "active" : ""}" data-action="tab" data-tab="${esc(c)}">${esc(c || "Alle")}</button>`,
      )
      .join("");
    const option = (value, label, current) =>
      `<option value="${value}" ${value === current ? "selected" : ""}>${label}</option>`;
    return `<section class="controls">
      <div class="tabs">${tabs}</div>
      <div class="filters">
        <input id="search" type="search" placeholder="Gericht suchen" value="${esc(search)}">
        <select id="filter">${option("alle", "Alle", filter)}${option("schnell", "Schnell", filter)}${option("aufwendig", "Aufwendig", filter)}</select>
        <select id="sort">${option("beliebt", "Beliebt", sort)}${option("az", "A–Z", sort)}${option("lange", "Lange nicht gegessen", sort)}</select>
        <label class="check"><input id="hide" type="checkbox" ${hideBlocked ? "checked" : ""}> Nicht wählbare ausblenden</label>
      </div></section>`;
  }

  _gridHtml() {
    const list = this._filteredDishes();
    if (!list.length) return `<div class="msg">Kein Gericht passt zur Auswahl.</div>`;
    const shown = list.slice(0, this._ui.shown);
    const more = list.length > shown.length ? `<div id="sentinel" class="sentinel">Weitere laden …</div>` : "";
    return shown.map((d) => this._tileHtml(d)).join("") + more;
  }

  _tileHtml(dish, note = "") {
    const kid = this._isKidsMode ? this._kid : null;
    const status = this._dishStatus(dish, kid);
    const selected = !this._isKidsMode && this._selected?.dish === dish.id;
    const classes = ["tile"];
    if (!status.selectable) classes.push("dim");
    if (status.own) classes.push("own");
    if (selected) classes.push("selected");
    const badges = status.wishedBy.map(({ kid: k }) => this._avatar(k, "badge")).join("");
    const lock = status.locked ? `<span class="lock" title="Steht im Speiseplan">🔒</span>` : "";
    const elaborate = dish.schnell ? "" : `<span class="flag" title="Aufwendig">Sa/So</span>`;
    const reason = status.reason
      ? `<div class="reason">${esc(status.reason)}</div>`
      : status.own?.wunschtag
        ? `<div class="reason">Wunschtag ${esc(shortDay(status.own.wunschtag))}</div>`
        : "";
    const noteHtml = note ? `<div class="note">${esc(note)}</div>` : "";
    return `<button class="${classes.join(" ")}" data-action="dish" data-dish="${esc(dish.id)}">
      <div class="imgwrap">${this._img(dish.bild, dish.name, "tileimg")}<div class="badges">${badges}</div>${lock}${elaborate}</div>
      <div class="tilename">${esc(dish.name)}</div>${reason}${noteHtml}</button>`;
  }

  // Erwachsene

  _adultsHtml() {
    const adult = this._data.ich.rolle === "adult";
    // Fenster und Wünsche vor dem Bildraster: Das Raster lädt beim Scrollen nach und
    // würde bei 100 Gerichten alles darunter weit nach unten schieben.
    return `
      <section id="status">${this._statusHtml()}</section>
      <section id="window">${this._windowHtml(adult)}</section>
      <section id="wishes">${this._openWishesHtml(adult)}</section>
      ${adult ? `<section id="selection">${this._selectionHtml()}</section>` : `<div class="msg">Festlegen und Kochen ist nur für Erwachsene. Ihr seht hier die Übersicht.</div>`}
      ${this._controlsHtml()}
      <section id="grid" class="grid">${this._gridHtml()}</section>`;
  }

  _statusHtml() {
    const slots = this._data.tage.filter((d) => !d.abwesend && !d.name).length;
    const used = this._data.fenster.length;
    const kids = this._data.kinder
      .map((k) => {
        const parts = [`${k.frei} frei`];
        if (k.wartet_tage !== null) parts.unshift(`wartet ${k.wartet_tage} ${k.wartet_tage === 1 ? "Tag" : "Tage"}`);
        return `<div class="kidstat">${this._avatar(k, "avatar")}<div><b>${esc(k.name)}</b><div class="muted">${parts.join(" · ")}</div></div></div>`;
      })
      .join("");
    return `<div class="sub">Status</div><div class="statline">Speiseplan: ${used} von ${slots} freien Tagen belegt</div><div class="kidstats">${kids}</div>`;
  }

  _selectionHtml() {
    const sel = this._selected;
    if (!sel) return `<div class="hint">Tippe einen Wunsch oder unten ein Gericht an, um es festzulegen oder heute zu kochen.</div>`;
    const dish = this._dish(sel.dish);
    if (!dish) return "";
    const sides = dish.beilagen
      .map((id) => this._side(id))
      .filter(Boolean)
      .map(
        (side) =>
          `<button class="sidetile ${sel.side === side.id ? "active" : ""}" data-action="adult-side" data-side="${esc(side.id)}">${this._img(side.bild, side.name, "sideimg")}<span>${esc(side.name)}</span></button>`,
      )
      .join("");
    const sideRow = sides
      ? `<div class="row">${sides}<button class="sidetile ${sel.side ? "" : "active"}" data-action="adult-side" data-side=""><div class="noimg sideimg">–</div><span>ohne</span></button></div>`
      : "";
    return `<div class="panel selection">
      ${this._img(dish.bild_gross, dish.name, "bigimg")}
      <div class="selbody">
        <div class="paneltitle">${esc(dish.name)}</div>
        ${sideRow}
        <label class="daypick">Tag <input id="day" type="date" min="${this._data.heute}" value="${esc(sel.day ?? "")}"> <span class="muted">leer = ohne Tag${sel.day ? " · vorgeschlagen vom Wunschtag" : ""}</span></label>
        <div class="actions">
          <button class="primary" data-action="fix" ${this._busy ? "disabled" : ""}>Fest hinzufügen</button>
          <button class="primary" data-action="cook" ${this._busy ? "disabled" : ""}>Heute kochen</button>
          <button class="secondary" data-action="unselect">Abbrechen</button>
        </div>
      </div></div>`;
  }

  _windowHtml(adult) {
    const entries = this._data.fenster;
    if (!entries.length) return `<div class="sub">Speiseplan</div><div class="muted">Der Speiseplan ist leer.</div>`;
    const rows = entries
      .map((entry) => {
        const dish = this._dish(entry.gericht);
        const weekend = entry.art === "weekend" && dish && !dish.schnell ? `<span class="flag inline">Sa/So</span>` : "";
        const buttons = adult
          ? `<div class="rowactions"><button class="secondary" data-action="cook-entry" data-uid="${esc(entry.uid)}">Heute gekocht</button><button class="link" data-action="remove-entry" data-uid="${esc(entry.uid)}">Entfernen</button></div>`
          : "";
        return `<div class="winrow">${this._img(dish?.bild, dish?.name ?? "?", "winimg")}<div class="wintext"><b>${esc(dish?.name ?? "Unbekanntes Gericht")}</b> ${weekend}<div class="muted">${esc(entry.beschreibung)}</div></div>${buttons}</div>`;
      })
      .join("");
    return `<div class="sub">Speiseplan</div>${rows}`;
  }

  _openWishesHtml(adult) {
    const items = this._data.kinder.flatMap((kid) => kid.wuensche.map((wish) => ({ kid, wish })));
    if (!items.length) return `<div class="sub">Offene Wünsche</div><div class="muted">Keine offenen Wünsche.</div>`;
    const tiles = items
      .map(({ kid, wish }) => {
        const day = wish.wunschtag ? `<div class="wishday">Wunschtag ${esc(shortDay(wish.wunschtag))}</div>` : "";
        const extra = `<div class="who">${this._avatar(kid, "badge")} ${esc(kid.name)}${wish.gesperrt ? " · 🔒" : ""}</div>${day}`;
        const inner = this._miniTile(wish.gericht, wish.beilage, extra);
        return adult
          ? `<button class="tilebtn" data-action="take-wish" data-dish="${esc(wish.gericht)}" data-side="${esc(wish.beilage ?? "")}" data-day="${esc(wish.wunschtag ?? "")}">${inner}</button>`
          : inner;
      })
      .join("");
    return `<div class="sub">Offene Wünsche</div><div class="row wrap">${tiles}</div>`;
  }

  // --- Bedienung -----------------------------------------------------------------

  _bind() {
    const root = this.shadowRoot;
    const card = root.querySelector("ha-card");
    card.addEventListener("click", (ev) => this._onClick(ev));
    // Über die Karte, weil Teile wie die Auswahl einzeln neu gezeichnet werden.
    card.addEventListener("change", (ev) => {
      if (ev.target.id === "day" && this._selected) this._selected.day = ev.target.value || null;
    });
    const search = root.getElementById("search");
    search?.addEventListener("input", () => {
      this._ui.search = search.value;
      this._ui.shown = CHUNK;
      this._renderPart("grid", this._gridHtml());
    });
    for (const [id, key] of [
      ["filter", "filter"],
      ["sort", "sort"],
    ]) {
      const el = root.getElementById(id);
      el?.addEventListener("change", () => {
        this._ui[key] = el.value;
        this._ui.shown = CHUNK;
        this._renderPart("grid", this._gridHtml());
      });
    }
    const hide = root.getElementById("hide");
    hide?.addEventListener("change", () => {
      this._ui.hideBlocked = hide.checked;
      this._ui.shown = CHUNK;
      this._renderPart("grid", this._gridHtml());
    });
    root.querySelectorAll("[data-drag]").forEach((el) => el.addEventListener("pointerdown", (ev) => this._startDrag(ev)));
  }

  _observeSentinel() {
    this._observer?.disconnect();
    const sentinel = this.shadowRoot.getElementById("sentinel");
    if (!sentinel) return;
    this._observer = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        this._ui.shown += CHUNK;
        this._renderPart("grid", this._gridHtml());
      }
    });
    this._observer.observe(sentinel);
  }

  _onClick(ev) {
    const el = ev.target.closest("[data-action]");
    if (!el || el.disabled) return;
    const { action } = el.dataset;
    switch (action) {
      case "person":
        this._person = el.dataset.person;
        this._pending = null;
        this._render();
        break;
      case "tab":
        this._ui.tab = el.dataset.tab;
        this._ui.shown = CHUNK;
        this.shadowRoot.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === el));
        this._renderPart("grid", this._gridHtml());
        break;
      case "dish":
        this._isKidsMode ? this._kidPick(el.dataset.dish) : this._adultPick(el.dataset.dish, null);
        break;
      case "side":
        this._pending.side = el.dataset.side || null;
        this._renderPart("pending", this._pendingHtml());
        break;
      case "wish-day":
        this._pending.day = el.dataset.day || null;
        this._renderPart("pending", this._pendingHtml());
        break;
      case "confirm-wish":
        this._wish(this._pending.dish, this._pending.side, this._pending.replace ?? null, this._pending.day ?? null);
        break;
      case "swap": {
        const dish = this._dish(this._pending.dish);
        this._pending = { dish: dish.id, side: this._kid.beilage_vorauswahl[dish.id] ?? null, day: null, replace: el.dataset.uid };
        this._renderPart("pending", this._pendingHtml());
        break;
      }
      case "cancel":
        this._pending = null;
        this._renderPart("pending", "");
        break;
      case "adult-side":
        this._selected.side = el.dataset.side || null;
        this._renderPart("selection", this._selectionHtml());
        break;
      case "take-wish":
        // Der Wunschtag ist nur ein Vorschlag für das Datum; ihr könnt ihn ändern oder leeren.
        this._adultPick(el.dataset.dish, el.dataset.side || null, el.dataset.day || null);
        break;
      case "unselect":
        this._selected = null;
        this._render();
        break;
      case "fix":
        this._run(
          "Festgelegt",
          () => this._hass.callService(DOMAIN, "festlegen", this._serviceData(this._selected.day)),
          () => (this._selected = null),
        );
        break;
      case "cook":
        this._run(
          "Für heute eingetragen",
          () => this._hass.callService(DOMAIN, "heute_kochen", this._serviceData(null)),
          () => (this._selected = null),
        );
        break;
      case "strike":
        if (confirm(`Gericht am ${shortDay(el.dataset.day)} aus dem Essensplan streichen?`)) {
          this._run("Gestrichen", () => this._hass.callService(DOMAIN, "streichen", { datum: el.dataset.day }));
        }
        break;
      case "cook-entry":
        this._run("Für heute eingetragen", () =>
          this._hass.callService("todo", "update_item", { item: el.dataset.uid, status: "completed" }, { entity_id: this._windowEntity() }),
        );
        break;
      case "remove-entry":
        this._run("Aus dem Speiseplan entfernt", () =>
          this._hass.callService("todo", "remove_item", { item: el.dataset.uid }, { entity_id: this._windowEntity() }),
        );
        break;
      default:
        break;
    }
  }

  _windowEntity() {
    return this._data.fenster_liste ?? "todo.speiseplan";
  }

  _serviceData(day) {
    const data = { rezept_id: this._selected.dish };
    if (this._selected.side) data.beilage_id = this._selected.side;
    if (day) data.datum = day;
    return data;
  }

  _adultPick(dishId, sideId, day = null) {
    if (this._data.ich.rolle !== "adult") return;
    this._selected = { dish: dishId, side: sideId, day: day && day >= this._data.heute ? day : null };
    this._renderPart("selection", this._selectionHtml());
    this.shadowRoot.querySelectorAll(".tile").forEach((t) => t.classList.toggle("selected", t.dataset.dish === dishId));
    this.shadowRoot.getElementById("selection")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  _kidPick(dishId) {
    const kid = this._kid;
    const dish = this._dish(dishId);
    if (!kid || !dish) return;
    const status = this._dishStatus(dish, kid);
    if (status.own) {
      if (status.own.gesperrt) {
        this._toast(`${dish.name} steht schon im Speiseplan und lässt sich nicht mehr zurücknehmen.`);
        return;
      }
      this._run(`Wunsch ${dish.name} zurückgenommen`, () =>
        this._hass.callService("todo", "remove_item", { item: status.own.uid }, { entity_id: kid.liste }),
      );
      return;
    }
    if (!status.selectable) {
      this._toast(`${dish.name}: ${status.reason}`);
      return;
    }
    if (kid.frei === 0) {
      this._pending = { dish: dish.id, swap: true };
    } else {
      this._pending = { dish: dish.id, side: kid.beilage_vorauswahl[dish.id] ?? null, day: null };
    }
    this._renderPart("pending", this._pendingHtml());
    this.shadowRoot.getElementById("pending")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  _wish(dishId, sideId, replace, day = null) {
    const data = { person: this._person, rezept_id: dishId };
    if (sideId) data.beilage_id = sideId;
    if (replace) data.ersetzt = replace;
    if (day) data.wunschtag = day;
    const name = this._dish(dishId)?.name ?? "Gericht";
    this._run(
      `${name} gewünscht`,
      () => this._hass.callService(DOMAIN, "wuenschen", data),
      () => (this._pending = null),
    );
  }

  async _run(success, call, onSuccess = null) {
    if (this._busy) return false;
    this._busy = true;
    try {
      await call();
      onSuccess?.();
      this._toast(success);
      await this._load();
      return true;
    } catch (err) {
      // callService zeigt die Meldung des Servers schon selbst an.
      return false;
    } finally {
      this._busy = false;
    }
  }

  _toast(message) {
    this.dispatchEvent(new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }));
  }

  // Eigenes Bild auf eine Kachel ziehen (Maus und Finger).
  _startDrag(ev) {
    const kid = this._kid;
    if (!kid) return;
    ev.preventDefault();
    const ghost = document.createElement("div");
    ghost.className = "ghost";
    ghost.innerHTML = this._avatar(kid, "avatar big");
    this.shadowRoot.appendChild(ghost);
    const move = (e) => {
      ghost.style.transform = `translate(${e.clientX - 28}px, ${e.clientY - 28}px)`;
      this._dropTarget(e)?.classList.add("droptarget");
      this.shadowRoot.querySelectorAll(".droptarget").forEach((t) => t !== this._dropTarget(e) && t.classList.remove("droptarget"));
    };
    const up = (e) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", up);
      ghost.remove();
      const tile = this._dropTarget(e);
      this.shadowRoot.querySelectorAll(".droptarget").forEach((t) => t.classList.remove("droptarget"));
      if (tile && e.type === "pointerup") this._kidPick(tile.dataset.dish);
    };
    move(ev);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", up);
  }

  _dropTarget(e) {
    const el = this.shadowRoot.elementFromPoint?.(e.clientX, e.clientY);
    return el?.closest?.(".tile") ?? null;
  }
}

class WunschtellerCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = { modus: "kinder", ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
  }

  _render() {
    const c = this._config;
    this.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:12px;padding:8px 0">
        <label>Modus<br>
          <select id="modus" style="width:100%;padding:8px">
            <option value="kinder" ${c.modus === "kinder" ? "selected" : ""}>Kinder: Wünschen</option>
            <option value="erwachsene" ${c.modus === "erwachsene" ? "selected" : ""}>Erwachsene: Festlegen und Kochen</option>
          </select>
        </label>
        <label>Überschrift (optional)<br>
          <input id="titel" style="width:100%;padding:8px;box-sizing:border-box" value="${esc(c.titel ?? "")}">
        </label>
      </div>`;
    this.querySelector("#modus").addEventListener("change", (ev) => this._update({ modus: ev.target.value }));
    this.querySelector("#titel").addEventListener("change", (ev) => this._update({ titel: ev.target.value || undefined }));
  }

  _update(change) {
    this._config = { ...this._config, ...change };
    if (!this._config.titel) delete this._config.titel;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: this._config }, bubbles: true, composed: true }));
  }
}

const STYLE = `
  :host { display: block; }
  ha-card { padding: 16px; display: flex; flex-direction: column; gap: 14px; }
  .title { margin: 0; font-size: 1.5em; font-weight: 500; }
  .msg, .hint { color: var(--secondary-text-color); padding: 8px 0; }
  .error { color: var(--error-color, #db4437); }
  .muted { color: var(--secondary-text-color); font-size: 0.9em; }
  .sub { font-weight: 600; margin: 4px 0 6px; }
  button { font: inherit; color: inherit; background: none; border: none; cursor: pointer; padding: 0; text-align: inherit; }
  img.broken { visibility: hidden; }
  .noimg { display: flex; align-items: center; justify-content: center; background: var(--secondary-background-color, #eee); color: var(--secondary-text-color); font-weight: 600; }
  .days { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(96px, 1fr); gap: 8px; overflow-x: auto; padding-bottom: 4px; }
  .day { border-radius: 12px; background: var(--secondary-background-color, #f3f3f3); padding: 6px; display: flex; flex-direction: column; gap: 4px; min-height: 120px; }
  .day.today { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .daylabel { font-size: 0.85em; font-weight: 600; }
  .dayimg { width: 100%; aspect-ratio: 4/3; object-fit: cover; border-radius: 8px; }
  .dayname { font-size: 0.85em; line-height: 1.2; }
  .dayempty { color: var(--secondary-text-color); font-size: 0.85em; margin: auto; }
  .link { color: var(--primary-color); font-size: 0.85em; text-decoration: underline; }
  .row { display: flex; gap: 10px; overflow-x: auto; padding-bottom: 4px; }
  .row.wrap { flex-wrap: wrap; overflow: visible; }
  .mini { width: 120px; flex: none; display: flex; flex-direction: column; gap: 4px; }
  .miniimg { width: 120px; height: 90px; object-fit: cover; border-radius: 10px; }
  .mininame { font-size: 0.85em; line-height: 1.2; }
  .who { display: flex; align-items: center; gap: 4px; font-size: 0.8em; }
  .people { display: flex; gap: 14px; flex-wrap: wrap; }
  .person { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 6px; border-radius: 14px; border: 2px solid transparent; }
  .person.active { border-color: var(--primary-color); background: var(--secondary-background-color); }
  .avatar { width: 36px; height: 36px; border-radius: 50%; object-fit: cover; flex: none; }
  .avatar.big { width: 64px; height: 64px; }
  .initials { display: inline-flex; align-items: center; justify-content: center; background: var(--primary-color); color: var(--text-primary-color, #fff); font-weight: 600; }
  .avatar.big.initials { font-size: 1.4em; }
  .counter { display: flex; align-items: center; gap: 10px; font-size: 1.05em; }
  .dragme { cursor: grab; touch-action: none; }
  .ghost { position: fixed; left: 0; top: 0; pointer-events: none; z-index: 10; opacity: 0.85; }
  .panel { border-radius: 14px; border: 1px solid var(--divider-color); padding: 12px; display: flex; flex-direction: column; gap: 10px; }
  .paneltitle { font-weight: 600; font-size: 1.05em; }
  .actions { display: flex; gap: 10px; flex-wrap: wrap; }
  .primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-radius: 10px; padding: 10px 16px; font-weight: 600; }
  .primary[disabled] { opacity: 0.5; cursor: default; }
  .secondary { border: 1px solid var(--divider-color); border-radius: 10px; padding: 8px 14px; }
  .sidetile { width: 96px; flex: none; display: flex; flex-direction: column; align-items: center; gap: 4px; border-radius: 12px; padding: 4px; border: 2px solid transparent; }
  .sidetile.active { border-color: var(--primary-color); }
  .sideimg { width: 88px; height: 66px; object-fit: cover; border-radius: 8px; }
  .controls { display: flex; flex-direction: column; gap: 8px; position: sticky; top: 0; background: var(--ha-card-background, var(--card-background-color, #fff)); z-index: 2; padding: 6px 0; }
  .tabs { display: flex; gap: 6px; overflow-x: auto; }
  .tab { padding: 6px 12px; border-radius: 16px; background: var(--secondary-background-color); white-space: nowrap; }
  .tab.active { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  .filters { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .filters input[type=search], .filters select { padding: 8px; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); font: inherit; }
  .filters input[type=search] { flex: 1 1 180px; }
  .check { display: flex; align-items: center; gap: 6px; font-size: 0.9em; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 12px; }
  .tile { display: flex; flex-direction: column; gap: 4px; border-radius: 14px; padding: 4px; border: 2px solid transparent; }
  .row .tile { width: 140px; flex: none; }
  .tile.own { border-color: var(--primary-color); }
  .tile.selected { border-color: var(--accent-color, var(--primary-color)); background: var(--secondary-background-color); }
  .tile.dim .tileimg, .tile.dim .tilename { opacity: 0.45; filter: grayscale(0.7); }
  .tile.droptarget { outline: 3px dashed var(--primary-color); outline-offset: -3px; }
  .imgwrap { position: relative; }
  .tileimg { width: 100%; aspect-ratio: 4/3; object-fit: cover; border-radius: 10px; display: block; }
  .badges { position: absolute; left: 4px; bottom: 4px; display: flex; gap: 2px; }
  .badge { width: 24px; height: 24px; border-radius: 50%; object-fit: cover; border: 2px solid var(--card-background-color, #fff); font-size: 0.6em; }
  .lock { position: absolute; right: 6px; top: 4px; font-size: 1.1em; }
  .flag { position: absolute; left: 6px; top: 6px; background: rgba(0,0,0,0.6); color: #fff; font-size: 0.7em; padding: 2px 6px; border-radius: 8px; }
  .flag.inline { position: static; }
  .tilename { font-size: 0.9em; line-height: 1.2; }
  .reason, .note { font-size: 0.78em; color: var(--secondary-text-color); }
  .sentinel { grid-column: 1 / -1; text-align: center; color: var(--secondary-text-color); padding: 12px; }
  .statline { margin-bottom: 6px; }
  .kidstats { display: flex; gap: 16px; flex-wrap: wrap; }
  .kidstat { display: flex; gap: 8px; align-items: center; }
  .selection { flex-direction: row; flex-wrap: wrap; }
  .bigimg { width: 220px; max-width: 100%; aspect-ratio: 4/3; object-fit: cover; border-radius: 12px; }
  .selbody { flex: 1 1 260px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .daypick input { padding: 6px; border-radius: 8px; border: 1px solid var(--divider-color); font: inherit; }
  .winrow { display: flex; gap: 10px; align-items: center; padding: 6px 0; border-bottom: 1px solid var(--divider-color); }
  .winimg { width: 72px; height: 54px; object-fit: cover; border-radius: 8px; flex: none; }
  .wintext { flex: 1; min-width: 0; }
  .rowactions { display: flex; flex-direction: column; gap: 4px; align-items: flex-end; }
  .tilebtn { display: block; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; }
  .chip { padding: 6px 12px; border-radius: 16px; border: 1px solid var(--divider-color); }
  .chip.active { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  .chip[disabled] { opacity: 0.45; cursor: default; }
  .dayhints { display: flex; flex-direction: column; gap: 2px; margin-top: auto; border-top: 1px dashed var(--divider-color); padding-top: 4px; }
  .hint-item { display: flex; align-items: center; gap: 4px; font-size: 0.75em; color: var(--secondary-text-color); }
  .hint-item .badge { width: 18px; height: 18px; }
  .wishday { font-size: 0.8em; color: var(--primary-color); }
  @media (max-width: 600px) { .controls { position: static; } .grid { grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); } }
`;

if (!customElements.get("wunschteller-card")) {
  customElements.define("wunschteller-card", WunschtellerCard);
  customElements.define("wunschteller-card-editor", WunschtellerCardEditor);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "wunschteller-card",
    name: "Wunschteller",
    description: "Wünschen für Kinder, Festlegen und Kochen für Erwachsene – mit Bildern aus Mealie.",
    preview: false,
    documentationURL: "https://github.com/wassy92x/hass_wunschteller",
  });
}
