/*
 * Wunschteller – Dashboard-Karten der Integration „Wunschteller“.
 *
 * wunschteller-card mit „modus“:
 *   kinder      Personenwahl mit Zähler, offene Wünsche aller Kinder, Vorschläge,
 *               Bildraster, Beilagen, Wünschen
 *   erwachsene  Bildauswahl, Fest hinzufügen, Heute kochen und offene Wünsche
 * wunschteller-speiseplan-card:
 *   ansicht: bearbeiten (Standard) oder ansehen; beim Ansehen gibt es auch für
 *   Erwachsene keine Knöpfe zum Ändern, ein Tipp öffnet nur das Rezept.
 *   Speiseplan als Tagesleiste ab heute; „Früher“ blendet links die letzten 7 Tage ein
 *   (Erwachsene: Verschieben, ab heute auch Streichen). Darunter „Geplante Gerichte“ ohne
 *   Tag; Erwachsene ordnen sie per Tipp einem Tag zu, haken sie als heute gekocht ab
 *   oder entfernen sie. Vorschläge der Planung erscheinen dort nicht.
 *   tap_action, hold_action und double_tap_action wie bei den Standard-Karten; in
 *   allen Texten werden {{ datum }}, {{ rezept_id }}, {{ gericht }}, {{ beilage_id }}
 *   (bei mehreren Beilagen mit Komma getrennt) und {{ beilage }} des angetippten Tages
 *   eingesetzt. Ohne tap_action öffnet ein
 *   Tipp das Rezept.
 *
 * Ein Tipp auf das Info-Zeichen eines Gerichts öffnet das Rezept als PDF aus Mealie,
 * durchgereicht über Home Assistant.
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
const RECIPE_URL = "/api/wunschteller/rezept";
const MAX_DAYS = 14;
const HOLD_MS = 500;
const DOUBLE_TAP_MS = 250;
const ACTION_KINDS = ["tap", "hold", "double_tap"];

// Platzhalter wie {{ datum }} in einer Aktion ersetzen. Steht ein Platzhalter allein in
// einem Wert und ist leer (z. B. kein Gericht an dem Tag), fällt der Schlüssel weg.
const DROP = Symbol("drop");

// Beilagen: beliebig viele; leere ID („egal“/„ohne“) leert die Auswahl.
const toggleSide = (sides, id) => {
  const list = [...(sides ?? [])];
  if (!id) return [];
  const at = list.indexOf(id);
  if (at >= 0) list.splice(at, 1);
  else list.push(id);
  return list;
};
const splitSides = (text) => (text ? text.split(",").filter(Boolean) : []);
const joinNames = (names) =>
  names.length <= 1 ? names.join("") : `${names.slice(0, -1).join(", ")} und ${names[names.length - 1]}`;
const fillPlaceholders = (value, vars) => {
  if (typeof value === "string") {
    const alone = value.match(/^\s*\{\{\s*(\w+)\s*\}\}\s*$/);
    if (alone && alone[1] in vars) return vars[alone[1]] ?? DROP;
    return value.replace(/\{\{\s*(\w+)\s*\}\}/g, (match, key) => (key in vars ? (vars[key] ?? "") : match));
  }
  if (Array.isArray(value)) return value.map((item) => fillPlaceholders(item, vars)).filter((item) => item !== DROP);
  if (value && typeof value === "object") {
    const out = {};
    for (const [key, item] of Object.entries(value)) {
      const filled = fillPlaceholders(item, vars);
      if (filled !== DROP) out[key] = filled;
    }
    return out;
  }
  return value;
};

// Mehrere Karten auf einer Seite teilen sich einen Abruf, wenn sie gleichzeitig laden.
let sharedLoad = null;
const loadSituation = (hass) => {
  const now = Date.now();
  if (sharedLoad && now - sharedLoad.time < 1500) return sharedLoad.promise;
  const promise = hass.callWS({
    type: "call_service",
    domain: DOMAIN,
    service: "katalog_abrufen",
    service_data: {},
    return_response: true,
  });
  sharedLoad = { time: now, promise };
  promise.catch(() => (sharedLoad = null));
  return promise;
};
const minutesText = (minutes) => {
  if (!minutes) return "";
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
};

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
  // Die Speiseplan-Karte hat einen festen Modus; wunschteller-card liest „modus“.
  static fixedMode = null;

  static getConfigElement() {
    return document.createElement(this.fixedMode ? "wunschteller-titel-editor" : "wunschteller-card-editor");
  }

  static getStubConfig() {
    return this.fixedMode ? {} : { modus: "kinder" };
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
    const modus = this.constructor.fixedMode ?? config?.modus ?? "kinder";
    if (!["kinder", "erwachsene", "speiseplan"].includes(modus)) {
      throw new Error("modus muss „kinder“ oder „erwachsene“ sein");
    }
    if (config?.tage !== undefined && !(Number.isInteger(config.tage) && config.tage >= 1 && config.tage <= MAX_DAYS)) {
      throw new Error(`tage muss eine ganze Zahl von 1 bis ${MAX_DAYS} sein`);
    }
    if (config?.ansicht !== undefined && !["ansehen", "bearbeiten"].includes(config.ansicht)) {
      throw new Error("ansicht muss „ansehen“ oder „bearbeiten“ sein");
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
    return this._isPlanMode ? 4 : 12;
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
      const result = await loadSituation(this._hass);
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

  // Tage des Speiseplans (Wunschtage, freie Plätze).
  get _windowDays() {
    return this._data.tage.slice(0, this._data.grenzen.tage ?? this._data.tage.length);
  }

  // Tage, die die Speiseplan-Karte zeigt: aus der Karte, sonst so lang wie der Speiseplan.
  get _shownDays() {
    const wanted = Number(this._config.tage) || this._data.grenzen.tage || this._data.tage.length;
    return this._data.tage.slice(0, Math.min(Math.max(wanted, 1), this._data.tage.length));
  }

  // Tag aus dem Speiseplan oder den vergangenen Tagen.
  _findDay(datum) {
    return this._data.tage.find((d) => d.datum === datum) ?? (this._data.vergangen ?? []).find((d) => d.datum === datum);
  }

  get _isPlanMode() {
    return this._config?.modus === "speiseplan";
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
    if (window?.herkunft === "fixed") status.locked = true;
    if (dish.geplant_am) {
      status.reason = `kommt am ${shortDay(dish.geplant_am)}`;
    } else if (dish.gesperrt_bis && dish.zuletzt_gekocht) {
      const ago = daysBetween(dish.zuletzt_gekocht, today);
      status.reason = ago === 0 ? "gibt es heute" : `gab es vor ${ago} ${ago === 1 ? "Tag" : "Tagen"}`;
    } else if (window?.herkunft === "fixed") {
      status.reason = "ist geplant";
    } else if (kid && !status.own && !dish.schnell && kid.aufwendig_frei === 0 && kid.frei > 0) {
      const max = this._data.grenzen.aufwendig;
      status.reason = `${max} von ${max} aufwendig`;
    } else if (kid && !status.own && dish.schnell && kid.einfach_frei === 0 && kid.frei > 0) {
      const max = this._data.grenzen.einfach;
      status.reason = `${max} von ${max} einfach`;
    }
    // Eigene offene Wünsche lassen sich immer antippen (zurücknehmen).
    status.selectable = !status.reason || Boolean(status.own);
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

  // Fester Rahmen mit Popup daneben, damit ein offenes Rezept beim Neuzeichnen bleibt.
  _ensureFrame() {
    if (this._main) return;
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><div id="main"></div><dialog id="pick" class="pick"><div id="pickbody"></div></dialog><dialog id="recipe" class="recipe"></dialog>`;
    this._main = this.shadowRoot.getElementById("main");
    const pick = this.shadowRoot.getElementById("pick");
    pick.addEventListener("click", (ev) => {
      if (ev.target === pick) pick.close();
      else this._onClick(ev);
    });
    pick.addEventListener("change", (ev) => {
      if (ev.target.id === "day" && this._selected) this._selected.day = ev.target.value || null;
      if (ev.target.id === "movedate" && this._move) {
        this._move.to = ev.target.value || null;
        this._showPick(this._moveHtml());
      }
    });
    pick.addEventListener("close", () => {
      this._pending = null;
      this._selected = null;
      this._move = null;
      this.shadowRoot.getElementById("pickbody").innerHTML = "";
      this.shadowRoot.querySelectorAll(".tile.selected").forEach((tile) => tile.classList.remove("selected"));
    });
    const dialog = this.shadowRoot.getElementById("recipe");
    dialog.addEventListener("click", (ev) => {
      if (ev.target === dialog || ev.target.closest("[data-close]")) dialog.close();
    });
    dialog.addEventListener("close", () => {
      dialog.innerHTML = "";
      this._recipeToken = null;
      if (this._blobUrl) URL.revokeObjectURL(this._blobUrl);
      this._blobUrl = null;
    });
  }

  _render() {
    this._ensureFrame();
    if (!this._data) {
      this._main.innerHTML = `<ha-card><div class="msg">${
        this._error ? `Wunschteller nicht erreichbar: ${esc(this._error)}` : "Lade Wunschteller …"
      }</div></ha-card>`;
      return;
    }
    this._indexData();
    const title = this._config.titel ?? (this._isPlanMode ? "Speiseplan" : "");
    // Scrollstand der Tagesleiste über das Neuzeichnen retten.
    const oldStrip = this._main.querySelector(".days");
    if (oldStrip) this._stripScroll = oldStrip.scrollLeft;
    let body;
    if (this._isPlanMode) body = `<section id="overview">${this._overviewHtml()}</section>`;
    else body = this._isKidsMode ? this._kidsHtml() : this._adultsHtml();
    this._main.innerHTML = `
      <ha-card>
        ${title ? `<h1 class="title">${esc(title)}</h1>` : ""}
        ${this._error ? `<div class="error">${esc(this._error)}</div>` : ""}
        ${body}
      </ha-card>`;
    this._bind();
    this._hydrateImages(this._main);
    this._observeSentinel();
    if (this._isPlanMode) this._placeStrip();
  }

  _placeStrip() {
    const strip = this._main.querySelector(".days");
    if (strip && this._stripScroll !== undefined) strip.scrollLeft = this._stripScroll;
  }

  _renderPart(id, html) {
    const el = this.shadowRoot.getElementById(id);
    if (!el) return this._render();
    el.innerHTML = html;
    this._hydrateImages(el);
    if (id === "grid") this._observeSentinel();
  }

  _overviewHtml() {
    // Ändern nur für Erwachsene und nur, wenn die Karte nicht auf „ansehen“ steht.
    const adult = !this._isKidsMode && this._data.ich.rolle === "adult" && this._config.ansicht !== "ansehen";
    const pastDays = this._data.vergangen ?? [];
    const days = [...(this._showPast ? pastDays : []), ...this._shownDays]
      .map((day) => {
        const past = day.datum < this._data.heute;
        const dish = day.gericht ? this._dish(day.gericht) : null;
        const label = day.datum === this._data.heute ? "Heute" : shortDay(day.datum);
        let body;
        if (day.name) {
          const side = day.beilage_name ? ` mit ${esc(day.beilage_name)}` : "";
          const inner = `${this._img(dish?.bild, day.name, "dayimg")}<div class="dayname">${esc(day.name)}${side}</div>`;
          body = `<div class="daydish">${inner}</div>`;
          if (adult) {
            body += `<div class="dayactions"><button class="iconbtn" data-action="move" data-day="${day.datum}" title="Verschieben" aria-label="Verschieben"><ha-icon icon="mdi:calendar-arrow-right"></ha-icon></button>${past ? "" : `<button class="iconbtn" data-action="strike" data-day="${day.datum}" title="Streichen" aria-label="Streichen"><ha-icon icon="mdi:delete-outline"></ha-icon></button>`}</div>`;
          }
        } else if (past) {
          body = `<div class="dayempty">–</div>`;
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
        const active = this._dayHasAction(day) ? " clickable" : "";
        return `<div class="day${day.datum === this._data.heute ? " today" : ""}${past ? " past" : ""}${active}" data-day-tile="${day.datum}"${active ? ` role="button" tabindex="0"` : ""}><div class="daylabel">${label}</div>${body}${hintHtml}</div>`;
      })
      .join("");
    // Ohne Tag: nur „Geplante Gerichte“, die Erwachsene bestätigt haben. Vorschläge der
    // Planung (Wünsche, Ideen) erscheinen hier nicht.
    const entryRow = (title, entries, icons) =>
      entries.length
        ? `<div class="sub">${title}</div><div class="row">${entries
            .map((e) => {
              const tile = this._miniTile(e.gericht, this._entrySides(e), `<div class="muted small">${esc(e.beschreibung)}</div>`);
              if (!adult) {
                return this._dish(e.gericht)?.rezept
                  ? `<button class="tilebtn" data-action="recipe" data-dish="${esc(e.gericht)}" title="Rezept ansehen">${tile}</button>`
                  : tile;
              }
              const buttons = icons
                .map(([action, icon, label]) => `<button class="iconbtn" data-action="${action}" data-uid="${esc(e.uid)}" title="${label}" aria-label="${label}"><ha-icon icon="${icon}"></ha-icon></button>`)
                .join("");
              return `<div class="planned"><button class="tilebtn" data-action="assign" data-uid="${esc(e.uid)}" title="Einem Tag zuordnen">${tile}</button><div class="dayactions">${buttons}</div></div>`;
            })
            .join("")}</div>`
        : "";
    const plannedRow =
      entryRow(
        "Geplante Gerichte",
        this._data.fenster.filter((e) => e.herkunft === "fixed"),
        [
          ["cook-entry", "mdi:pot-steam-outline", "Heute gekocht"],
          ["remove-entry", "mdi:delete-outline", "Entfernen"],
        ],
      );
    // Vergangene Tage nur auf Wunsch: ein schmaler Knopf am linken Rand der Leiste.
    const toggle = !pastDays.length
      ? ""
      : this._showPast
        ? `<button class="pasttoggle" data-action="past" title="Vergangene Tage ausblenden" aria-label="Vergangene Tage ausblenden"><ha-icon icon="mdi:chevron-double-right"></ha-icon><span>Ab heute</span></button>`
        : `<button class="pasttoggle" data-action="past" title="Die letzten ${pastDays.length} Tage zeigen" aria-label="Die letzten ${pastDays.length} Tage zeigen"><ha-icon icon="mdi:chevron-left"></ha-icon><span>Früher</span></button>`;
    return `<div class="days${toggle ? " withpast" : ""}">${toggle}${days}</div>${plannedRow}`;
  }

  // Beilage eines Eintrags ohne Tag: die festgelegte, sonst die zuerst gewünschte.
  _entrySides(entry) {
    if (entry.beilagen_fest?.length) return [...entry.beilagen_fest];
    return [...new Set((entry.beilagen ?? []).flatMap((s) => s.beilagen ?? []))];
  }

  // „Pommes und Reis“; unbekannte Beilagen fallen weg.
  _sideNames(sideIds) {
    return joinNames((sideIds ?? []).map((id) => this._side(id)?.name).filter(Boolean));
  }

  _miniTile(dishId, sideIds = [], extra = "") {
    const dish = this._dish(dishId);
    const sides = this._sideNames(sideIds);
    const name = dish?.name ?? "Unbekanntes Gericht";
    return `<div class="mini">${this._img(dish?.bild, name, "miniimg")}<div class="mininame">${esc(name)}${
      sides ? ` <span class="muted">mit ${esc(sides)}</span>` : ""
    }</div>${extra}</div>`;
  }

  // Kinder

  _kidsHtml() {
    const kid = this._kid;
    const me = this._data.ich;
    const people =
      me.rolle === "kid"
        ? ""
        : `<div class="people">${this._data.kinder
            .map(
              (k) =>
                `<button class="person ${k.person === this._person ? "active" : ""}" data-action="person" data-person="${esc(k.person)}">${this._avatar(k, "avatar big")}<span>${esc(k.name)}</span></button>`,
            )
            .join("")}</div>`;
    // Zähler grau rechts neben den Personen; darunter die offenen Wünsche aller Kinder.
    const picker = `<section class="kidhead">${people}${kid ? `<div class="counter">${esc(this._counterText(kid))}</div>` : ""}</section>`;
    if (!kid) {
      return `${picker}<div class="msg">${this._data.kinder.length ? "Wer wünscht sich etwas? Tippe auf dein Bild." : "Es sind noch keine Kinder eingerichtet."}</div>`;
    }
    return `${picker}
      <section id="allwishes">${this._allWishesHtml(kid)}</section>
      <section id="suggestions">${this._suggestionsHtml(kid)}</section>
      ${this._controlsHtml()}
      <section id="grid" class="grid">${this._gridHtml()}</section>`;
  }

  _counterText(kid) {
    return kid.frei === 0
      ? "Deine Wunschliste ist voll. Tippe ein Gericht an, um einen Wunsch zu tauschen."
      : `Noch ${kid.frei} ${kid.frei === 1 ? "Wunsch" : "Wünsche"} frei: ${kid.einfach_frei ?? kid.frei} einfach, ${kid.aufwendig_frei} aufwendig.`;
  }

  // Offene Wünsche aller Kinder, je Gericht und Beilage einmal; darunter alle, die es sich wünschen.
  _wishGroups() {
    const groups = new Map();
    for (const k of this._data.kinder) {
      for (const wish of k.wuensche) {
        const sides = wish.beilagen ?? [];
        const key = `${wish.gericht}|${[...sides].sort().join(",")}`;
        if (!groups.has(key)) groups.set(key, { gericht: wish.gericht, beilagen: sides, entries: [] });
        groups.get(key).entries.push({ k, wish });
      }
    }
    return [...groups.values()];
  }

  _whoHtml(entries) {
    return entries
      .map(({ k, wish }) => {
        const day = wish.wunschtag ? ` <span class="wishday" title="Wunschtag">${esc(shortDay(wish.wunschtag))}</span>` : "";
        return `<div class="who">${this._avatar(k, "badge")}<span class="nowrap">${esc(k.name)}</span>${day}</div>`;
      })
      .join("");
  }

  // Eigene Wünsche per Tipp zurücknehmen, die der anderen per Tipp mitwünschen.
  _allWishesHtml(kid) {
    const groups = this._wishGroups();
    if (!groups.length) return "";
    const tiles = groups
      .map((g) => {
        const inner = this._miniTile(g.gericht, g.beilagen, this._whoHtml(g.entries));
        if (g.entries.some(({ k }) => k.person === kid.person)) {
          return `<button class="tilebtn" data-action="dish" data-dish="${esc(g.gericht)}" title="Wunsch zurücknehmen">${inner}</button>`;
        }
        // Hat das Kind das Gericht selbst schon gewünscht, würde ein Tipp den eigenen Wunsch zurücknehmen.
        if (kid.wuensche.some((w) => w.gericht === g.gericht)) return inner;
        return `<button class="tilebtn" data-action="dish" data-dish="${esc(g.gericht)}" title="Auch wünschen">${inner}</button>`;
      })
      .join("");
    return `<div class="sub">Offene Wünsche</div><div class="row">${tiles}</div>`;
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
      const open = kid.wuensche;
      return `<div class="panel"><div class="paneltitle">Liste voll – welchen Wunsch tauschst du gegen ${esc(dish.name)}?</div>
        <div class="row">${open
          .map(
            (w) =>
              `<button class="tilebtn" data-action="swap" data-uid="${esc(w.uid)}">${this._miniTile(w.gericht, w.beilagen)}</button>`,
          )
          .join("")}</div>
        <button class="secondary" data-action="cancel">Abbrechen</button></div>`;
    }
    const chosen = pending.sides ?? [];
    const sideButtons = dish.beilagen
      .map((id) => this._side(id))
      .filter(Boolean)
      .map(
        (side) =>
          `<button class="sidetile ${chosen.includes(side.id) ? "active" : ""}" data-action="side" data-side="${esc(side.id)}" aria-pressed="${chosen.includes(side.id)}">${this._img(side.bild, side.name, "sideimg")}<span>${esc(side.name)}</span></button>`,
      )
      .join("");
    const sides = sideButtons
      ? `<div class="sub">Welche Beilagen?</div><div class="row">${sideButtons}<button class="sidetile ${chosen.length ? "" : "active"}" data-action="side" data-side=""><div class="noimg sideimg">?</div><span>egal</span></button></div>`
      : "";
    // Wunschtag: jeder Tag höchstens einmal je Kind; ein ersetzter Wunsch gibt seinen Tag frei.
    const used = new Map(
      kid.wuensche.filter((w) => w.wunschtag && w.uid !== pending.replace).map((w) => [w.wunschtag, w]),
    );
    const dayChips = this._windowDays
      .map((day) => {
        const taken = used.get(day.datum);
        const label = day.datum === this._data.heute ? "Heute" : shortDay(day.datum);
        const title = taken ? `Schon belegt: ${this._dish(taken.gericht)?.name ?? ""}` : "";
        return `<button class="chip ${pending.day === day.datum ? "active" : ""}" data-action="wish-day" data-day="${day.datum}" ${taken ? "disabled" : ""} title="${esc(title)}">${label}${taken ? " ✓" : ""}</button>`;
      })
      .join("");
    return `<div class="panel"><div class="paneltitle">${esc(dish.name)} ${this._recipeButton(dish)}</div>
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
        <select id="filter">${option("alle", "Alle", filter)}${option("schnell", "Einfach", filter)}${option("aufwendig", "Aufwendig", filter)}</select>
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
    const lock = status.locked ? `<span class="lock" title="Ist geplant">🔒</span>` : "";
    const elaborate = dish.schnell ? "" : `<span class="flag" title="Aufwendig – eher am Wochenende">Sa/So</span>`;
    const info = dish.rezept ? `<span class="info" data-action="recipe" data-dish="${esc(dish.id)}" role="button" title="Rezept ansehen">i</span>` : "";
    const time = dish.dauer ? `<span class="time">${esc(minutesText(dish.dauer))}</span>` : "";
    const reason = status.reason
      ? `<div class="reason">${esc(status.reason)}</div>`
      : status.own?.wunschtag
        ? `<div class="reason">Wunschtag ${esc(shortDay(status.own.wunschtag))}</div>`
        : "";
    const noteHtml = note ? `<div class="note">${esc(note)}</div>` : "";
    return `<button class="${classes.join(" ")}" data-action="dish" data-dish="${esc(dish.id)}">
      <div class="imgwrap">${this._img(dish.bild, dish.name, "tileimg")}<div class="badges">${badges}</div>${lock}${elaborate}${info}${time}</div>
      <div class="tilename">${esc(dish.name)}</div>${reason}${noteHtml}</button>`;
  }

  // Erwachsene

  _adultsHtml() {
    const adult = this._data.ich.rolle === "adult";
    // Fenster und Wünsche vor dem Bildraster: Das Raster lädt beim Scrollen nach und
    // würde bei 100 Gerichten alles darunter weit nach unten schieben.
    return `
      <section id="wishes">${this._openWishesHtml(adult)}</section>
      ${adult ? `<div class="hint">Tippe einen Wunsch oder unten ein Gericht an, um es festzulegen oder heute zu kochen.</div>` : `<div class="msg">Festlegen und Kochen ist nur für Erwachsene. Ihr seht hier die Übersicht.</div>`}
      ${this._controlsHtml()}
      <section id="grid" class="grid">${this._gridHtml()}</section>`;
  }

  _selectionHtml() {
    const sel = this._selected;
    if (!sel) return "";
    const dish = this._dish(sel.dish);
    if (!dish) return "";
    const sides = dish.beilagen
      .map((id) => this._side(id))
      .filter(Boolean)
      .map(
        (side) =>
          `<button class="sidetile ${sel.sides.includes(side.id) ? "active" : ""}" data-action="adult-side" data-side="${esc(side.id)}" aria-pressed="${sel.sides.includes(side.id)}">${this._img(side.bild, side.name, "sideimg")}<span>${esc(side.name)}</span></button>`,
      )
      .join("");
    const sideRow = sides
      ? `<div class="row">${sides}<button class="sidetile ${sel.sides.length ? "" : "active"}" data-action="adult-side" data-side=""><div class="noimg sideimg">–</div><span>ohne</span></button></div>`
      : "";
    return `<div class="panel selection">
      ${this._img(dish.bild_gross, dish.name, "bigimg")}
      <div class="selbody">
        <div class="paneltitle">${esc(dish.name)} ${this._recipeButton(dish)}</div>
        ${sideRow}
        <label class="daypick">Tag <input id="day" type="date" min="${this._data.heute}" value="${esc(sel.day ?? "")}"> <span class="muted">leer = ohne Tag${sel.day ? " · vorgeschlagen vom Wunschtag" : ""}</span></label>
        <div class="actions">
          <button class="primary" data-action="fix" ${this._busy ? "disabled" : ""}>Fest hinzufügen</button>
          <button class="primary" data-action="cook" ${this._busy ? "disabled" : ""}>Heute kochen</button>
          <button class="secondary" data-action="unselect">Abbrechen</button>
        </div>
      </div></div>`;
  }

  _openWishesHtml(adult) {
    const groups = this._wishGroups();
    if (!groups.length) return `<div class="sub">Offene Wünsche</div><div class="muted">Keine offenen Wünsche.</div>`;
    const tiles = groups
      .map((g) => {
        const inner = this._miniTile(g.gericht, g.beilagen, this._whoHtml(g.entries));
        // Der erste Wunschtag dient als Vorschlag für das Datum.
        const day = g.entries.find(({ wish }) => wish.wunschtag)?.wish.wunschtag ?? "";
        return adult
          ? `<button class="tilebtn" data-action="take-wish" data-dish="${esc(g.gericht)}" data-sides="${esc(g.beilagen.join(","))}" data-day="${esc(day)}">${inner}</button>`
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
    if (this._isPlanMode) this._bindDays(card);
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
      case "recipe":
        this._openRecipe(el.dataset.dish);
        break;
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
        this._isKidsMode ? this._kidPick(el.dataset.dish) : this._adultPick(el.dataset.dish, []);
        break;
      case "side":
        // Antippen nimmt eine Beilage dazu oder wieder weg; „egal“ leert die Auswahl.
        this._pending.sides = toggleSide(this._pending.sides, el.dataset.side);
        this._showPick(this._pendingHtml());
        break;
      case "wish-day":
        this._pending.day = el.dataset.day || null;
        this._showPick(this._pendingHtml());
        break;
      case "confirm-wish":
        this._wish(this._pending.dish, this._pending.sides ?? [], this._pending.replace ?? null, this._pending.day ?? null);
        break;
      case "swap": {
        const dish = this._dish(this._pending.dish);
        this._pending = { dish: dish.id, sides: [...(this._kid.beilage_vorauswahl[dish.id] ?? [])], day: null, replace: el.dataset.uid };
        this._showPick(this._pendingHtml());
        break;
      }
      case "cancel":
        this._closePick();
        break;
      case "adult-side":
        this._selected.sides = toggleSide(this._selected.sides, el.dataset.side);
        this._showPick(this._selectionHtml());
        break;
      case "take-wish":
        // Der Wunschtag ist nur ein Vorschlag für das Datum; ihr könnt ihn ändern oder leeren.
        this._adultPick(el.dataset.dish, splitSides(el.dataset.sides), el.dataset.day || null);
        break;
      case "unselect":
        this._closePick();
        break;
      case "fix":
        this._run(
          "Festgelegt",
          () => this._hass.callService(DOMAIN, "festlegen", this._serviceData(this._selected.day)),
          () => this._closePick(),
        );
        break;
      case "cook":
        this._run(
          "Für heute eingetragen",
          () => this._hass.callService(DOMAIN, "heute_kochen", this._serviceData(null)),
          () => this._closePick(),
        );
        break;
      case "move":
        this._move = { from: el.dataset.day, to: null };
        this._showPick(this._moveHtml());
        break;
      case "move-to":
        this._move.to = el.dataset.day;
        this._showPick(this._moveHtml());
        break;
      case "assign":
        // Geplantes Gericht ohne Tag einem Tag zuordnen.
        this._move = { entry: el.dataset.uid, to: null };
        this._showPick(this._moveHtml());
        break;
      case "confirm-move": {
        const entry = this._move.entry && this._data.fenster.find((e) => e.uid === this._move.entry);
        if (entry) {
          const fix = { rezept_id: entry.gericht, datum: this._move.to };
          const sides = this._entrySides(entry);
          if (sides.length) fix.beilage_id = sides;
          this._run(`Festgelegt für ${shortDay(this._move.to)}`, () => this._hass.callService(DOMAIN, "festlegen", fix), () => this._closePick());
          break;
        }
        const data = { datum: this._move.from };
        if (this._move.to) data.nach = this._move.to;
        const done = this._move.to ? `Verschoben auf ${shortDay(this._move.to)}` : "Bei den geplanten Gerichten, Tag noch offen";
        this._run(done, () => this._hass.callService(DOMAIN, "verschieben", data), () => this._closePick());
        break;
      }
      case "past":
        this._showPast = !this._showPast;
        // Eingeblendet: ganz nach links zu den vergangenen Tagen; ausgeblendet: wieder ab heute.
        this._stripScroll = 0;
        this._render();
        break;
      case "strike":
        if (confirm(`Gericht am ${shortDay(el.dataset.day)} aus dem Essensplan streichen?`)) {
          this._run("Gestrichen", () => this._hass.callService(DOMAIN, "streichen", { datum: el.dataset.day }));
        }
        break;
      case "cook-entry": {
        const name = this._dish(this._data.fenster.find((x) => x.uid === el.dataset.uid)?.gericht)?.name ?? "Gericht";
        if (!confirm(`${name} heute gekocht?`)) break;
        this._run("Für heute eingetragen", () =>
          this._hass.callService("todo", "update_item", { item: el.dataset.uid, status: "completed" }, { entity_id: this._windowEntity() }),
        );
        break;
      }
      case "remove-entry": {
        const name = this._dish(this._data.fenster.find((x) => x.uid === el.dataset.uid)?.gericht)?.name ?? "Gericht";
        if (!confirm(`${name} entfernen?`)) break;
        this._run("Entfernt", () =>
          this._hass.callService("todo", "remove_item", { item: el.dataset.uid }, { entity_id: this._windowEntity() }),
        );
        break;
      }
      default:
        break;
    }
  }

  // --- Interaktionen der Tageskacheln ---------------------------------------------

  _dayHasAction(day) {
    if (!this._isPlanMode) return false;
    const configured = ACTION_KINDS.some((kind) => {
      const action = this._config[`${kind}_action`];
      return action && action.action !== "none";
    });
    if (configured) return true;
    // Ohne eigene Aktion öffnet ein Tipp das Rezept, sofern es eins gibt.
    return !this._config.tap_action && Boolean(day.gericht && this._dish(day.gericht)?.rezept);
  }

  _bindDays(card) {
    let holdTimer = null;
    let held = false;
    let lastTap = null;
    const tileOf = (ev) => (ev.target.closest("[data-action]") ? null : ev.target.closest("[data-day-tile]"));
    card.addEventListener("pointerdown", (ev) => {
      const tile = tileOf(ev);
      if (!tile || !this._config.hold_action) return;
      held = false;
      clearTimeout(holdTimer);
      holdTimer = setTimeout(() => {
        held = true;
        this._dayAction("hold", tile.dataset.dayTile);
      }, HOLD_MS);
    });
    const stopHold = () => clearTimeout(holdTimer);
    card.addEventListener("pointerup", stopHold);
    card.addEventListener("pointercancel", stopHold);
    card.addEventListener("pointerleave", stopHold);
    card.addEventListener("click", (ev) => {
      const tile = tileOf(ev);
      if (!tile) return;
      if (held) {
        held = false;
        return;
      }
      const datum = tile.dataset.dayTile;
      if (!this._config.double_tap_action) {
        this._dayAction("tap", datum);
        return;
      }
      if (lastTap && lastTap.datum === datum) {
        clearTimeout(lastTap.timer);
        lastTap = null;
        this._dayAction("double_tap", datum);
        return;
      }
      clearTimeout(lastTap?.timer);
      lastTap = { datum, timer: setTimeout(() => ((lastTap = null), this._dayAction("tap", datum)), DOUBLE_TAP_MS) };
    });
    card.addEventListener("keydown", (ev) => {
      const tile = tileOf(ev);
      if (tile && (ev.key === "Enter" || ev.key === " ")) {
        ev.preventDefault();
        this._dayAction("tap", tile.dataset.dayTile);
      }
    });
  }

  _dayAction(kind, datum) {
    const day = this._findDay(datum);
    if (!day) return;
    const action = this._config[`${kind}_action`];
    if (!action) {
      if (kind === "tap" && day.gericht && this._dish(day.gericht)?.rezept) this._openRecipe(day.gericht);
      return;
    }
    if (action.action === "none") return;
    const vars = {
      datum: day.datum,
      rezept_id: day.gericht,
      gericht: day.name,
      beilage_id: (day.beilagen ?? []).join(",") || null,
      beilage: day.beilage_name,
    };
    // Der Handler von Home Assistant liest „<art>_action“ aus der Konfiguration.
    const config = { [`${kind}_action`]: fillPlaceholders(action, vars) };
    if (this._config.entity) config.entity = this._config.entity;
    this.dispatchEvent(new CustomEvent("hass-action", { detail: { config, action: kind }, bubbles: true, composed: true }));
  }

  // Verschieben: anderer freier Tag oder ohne Tag zu den geplanten Gerichten.
  // to: null = noch nichts gewählt, "" = ohne Tag, sonst das Datum.
  _moveHtml() {
    const move = this._move;
    if (!move) return "";
    // Entweder ein Tag (verschieben) oder ein geplantes Gericht ohne Tag (Tag zuordnen).
    const entry = move.entry ? this._data.fenster.find((e) => e.uid === move.entry) : null;
    if (move.entry && !entry) return "";
    const from = entry ? null : this._findDay(move.from);
    const dishId = entry ? entry.gericht : from?.gericht;
    const dish = dishId ? this._dish(dishId) : null;
    const name = from?.name ?? dish?.name ?? "Gericht";
    const sideName = entry ? this._sideNames(this._entrySides(entry)) : from?.beilage_name;
    const side = sideName ? ` mit ${sideName}` : "";
    const chips = this._data.tage
      .filter((d) => d.datum !== move.from)
      .map((d) => {
        const label = d.datum === this._data.heute ? "Heute" : shortDay(d.datum);
        const title = d.name ? `Schon belegt: ${d.name}` : d.abwesend ? "Ihr seid unterwegs" : "";
        return `<button class="chip ${move.to === d.datum ? "active" : ""}" data-action="move-to" data-day="${d.datum}" ${d.name ? "disabled" : ""} title="${esc(title)}">${label}${d.abwesend && !d.name ? " ✈" : ""}</button>`;
      })
      .join("");
    const inChips = this._data.tage.some((d) => d.datum === move.to);
    const later = move.to && !inChips ? move.to : "";
    const target =
      move.to === null ? "" : move.to === "" ? "ohne Tag zu den geplanten Gerichten" : `${entry ? "für" : "auf"} ${shortDay(move.to)}`;
    const since = entry ? "geplant, Tag noch offen" : from ? (from.datum === this._data.heute ? "heute" : shortDay(from.datum)) : "";
    return `<div class="panel">
      <div class="paneltitle">${esc(name)}${esc(side)} ${entry ? "einem Tag zuordnen" : "verschieben"}</div>
      <div class="muted">Bisher: ${esc(since)}</div>
      ${dish ? `<div class="moveimg">${this._img(dish.bild, name, "bigimg")}</div>` : ""}
      ${dish ? this._recipeButton(dish) : ""}
      <div class="sub">Auf einen freien Tag</div>
      <div class="chips">${chips}</div>
      <label class="daypick">Später <input id="movedate" type="date" min="${this._data.heute}" value="${esc(later)}"></label>
      ${entry ? "" : `<div class="sub">Oder ohne Tag</div>
      <div class="chips"><button class="chip ${move.to === "" ? "active" : ""}" data-action="move-to" data-day="">Geplante Gerichte, Tag noch offen</button></div>`}
      <div class="muted">Erfüllte Wünsche bleiben erfüllt; die Beilage zieht mit.</div>
      <div class="actions">
        <button class="primary" data-action="confirm-move" ${move.to === null || this._busy ? "disabled" : ""}>${entry ? "Festlegen" : "Verschieben"}${target ? ` ${esc(target)}` : ""}</button>
        <button class="secondary" data-action="cancel">Abbrechen</button>
      </div></div>`;
  }

  // Auswahl und Bestätigung im Popup; Schließen verwirft die Auswahl.
  _showPick(html) {
    const dialog = this.shadowRoot.getElementById("pick");
    const body = this.shadowRoot.getElementById("pickbody");
    if (!dialog || !html) return;
    body.innerHTML = `<button class="close pickclose" data-action="cancel" aria-label="Schließen" title="Schließen">✕</button>${html}`;
    this._hydrateImages(body);
    if (!dialog.open) dialog.showModal();
  }

  _closePick() {
    const dialog = this.shadowRoot.getElementById("pick");
    if (dialog?.open) dialog.close();
    else {
      this._pending = null;
      this._selected = null;
    }
  }

  _recipeButton(dish) {
    return dish.rezept ? `<button class="link" data-action="recipe" data-dish="${esc(dish.id)}">Rezept ansehen</button>` : "";
  }

  // Rezept-Popup: Die PDF kommt über Home Assistant aus Mealie und wird als Blob angezeigt,
  // damit ein Fehler eine Meldung ergibt statt einer leeren Fläche.
  async _openRecipe(dishId) {
    const dish = this._dish(dishId);
    const dialog = this.shadowRoot.getElementById("recipe");
    if (!dish || !dialog) return;
    const meta = [minutesText(dish.dauer), dish.schnell ? "einfach" : "aufwendig"].filter(Boolean).join(" · ");
    const token = Symbol("recipe");
    this._recipeToken = token;
    dialog.innerHTML = `
      <div class="rhead">${this._img(dish.bild, dish.name, "rimg")}
        <div class="rtitle"><b>${esc(dish.name)}</b><div class="muted">${esc(meta)}</div></div>
        <button class="close" data-close aria-label="Schließen" title="Schließen">✕</button></div>
      ${dish.beschreibung ? `<div class="rdesc">${esc(dish.beschreibung)}</div>` : ""}
      ${
        dish.rezept
          ? `<div class="rbody"><div class="rwait">Rezept wird geladen …</div></div>
             <div class="ractions"><a class="secondary" target="_blank" rel="noopener" hidden>PDF in neuem Tab öffnen</a><button class="secondary" data-close>Schließen</button></div>`
          : `<div class="rbody"><div class="rwait">Zu diesem Gericht gibt es kein Rezept in Mealie.</div></div>`
      }`;
    this._hydrateImages(dialog);
    if (!dialog.open) dialog.showModal();
    if (!dish.rezept) return;
    const wait = dialog.querySelector(".rwait");
    const url = await this._sign(`${RECIPE_URL}/${dish.id}`);
    if (this._recipeToken !== token) return;
    if (!url) {
      wait.textContent = "Das Rezept ist gerade nicht abrufbar.";
      return;
    }
    const link = dialog.querySelector("a");
    link.href = url;
    link.hidden = false;
    try {
      const response = await fetch(url);
      if (!response.ok) throw new Error(String(response.status));
      const blob = await response.blob();
      if (this._recipeToken !== token) return;
      if (this._blobUrl) URL.revokeObjectURL(this._blobUrl);
      this._blobUrl = URL.createObjectURL(blob);
      const frame = document.createElement("iframe");
      frame.title = dish.name;
      frame.src = this._blobUrl;
      wait.replaceWith(frame);
    } catch (err) {
      if (this._recipeToken !== token) return;
      wait.textContent = "Das Rezept ließ sich nicht laden. Mealie braucht dafür Version 3.31 oder neuer.";
    }
  }

  _windowEntity() {
    return this._data.fenster_liste ?? "todo.geplante_gerichte";
  }

  _serviceData(day) {
    const data = { rezept_id: this._selected.dish };
    if (this._selected.sides.length) data.beilage_id = this._selected.sides;
    if (day) data.datum = day;
    return data;
  }

  _adultPick(dishId, sideIds = [], day = null) {
    if (this._data.ich.rolle !== "adult") return;
    this._selected = { dish: dishId, sides: [...sideIds], day: day && day >= this._data.heute ? day : null };
    this._showPick(this._selectionHtml());
    this.shadowRoot.querySelectorAll(".tile").forEach((t) => t.classList.toggle("selected", t.dataset.dish === dishId));
  }

  _kidPick(dishId) {
    const kid = this._kid;
    const dish = this._dish(dishId);
    if (!kid || !dish) return;
    const status = this._dishStatus(dish, kid);
    if (status.own) {
      if (!confirm(`Deinen Wunsch ${dish.name} wirklich zurücknehmen?`)) return;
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
      this._pending = { dish: dish.id, sides: [...(kid.beilage_vorauswahl[dish.id] ?? [])], day: null };
    }
    this._showPick(this._pendingHtml());
  }

  _wish(dishId, sideIds, replace, day = null) {
    const data = { person: this._person, rezept_id: dishId };
    if (sideIds.length) data.beilage_id = sideIds;
    if (replace) data.ersetzt = replace;
    if (day) data.wunschtag = day;
    const name = this._dish(dishId)?.name ?? "Gericht";
    this._run(
      `${name} gewünscht`,
      () => this._hass.callService(DOMAIN, "wuenschen", data),
      () => this._closePick(),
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
}

const PLAN_EDITOR_SCHEMA = [
  { name: "titel", selector: { text: {} } },
  { name: "tage", selector: { number: { min: 1, max: MAX_DAYS, step: 1, mode: "box" } } },
  {
    name: "ansicht",
    selector: {
      select: {
        mode: "dropdown",
        options: [
          { value: "bearbeiten", label: "Bearbeiten" },
          { value: "ansehen", label: "Nur ansehen" },
        ],
      },
    },
  },
  { name: "tap_action", selector: { ui_action: {} } },
  { name: "hold_action", selector: { ui_action: {} } },
  { name: "double_tap_action", selector: { ui_action: {} } },
];
const PLAN_EDITOR_LABELS = {
  titel: "Überschrift (optional, sonst „Speiseplan“)",
  tage: `Anzahl Tage (1–${MAX_DAYS}, leer = so lang wie der Speiseplan)`,
  ansicht: "Ansicht",
  tap_action: "Aktion beim Tippen (leer = Rezept öffnen)",
  hold_action: "Aktion beim Halten",
  double_tap_action: "Aktion beim Doppeltippen",
};
const PLAN_EDITOR_HELP = {
  ansicht: "Bearbeiten: Erwachsene verschieben, streichen und ordnen Tage zu. Nur ansehen: keine Knöpfe zum Ändern.",
  tap_action: "Platzhalter: {{ datum }}, {{ rezept_id }}, {{ gericht }}, {{ beilage_id }} (mehrere mit Komma), {{ beilage }}",
};

class WunschtellerTitleEditor extends HTMLElement {
  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (this._form) this._form.hass = hass;
  }

  _render() {
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.schema = PLAN_EDITOR_SCHEMA;
      this._form.computeLabel = (s) => PLAN_EDITOR_LABELS[s.name] ?? s.name;
      this._form.computeHelper = (s) => PLAN_EDITOR_HELP[s.name] ?? "";
      this._form.addEventListener("value-changed", (ev) => this._update(ev.detail.value));
      this.appendChild(this._form);
    }
    if (this._hass) this._form.hass = this._hass;
    this._form.data = this._config;
  }

  _update(value) {
    const config = { ...value };
    for (const [key, item] of Object.entries(config)) {
      if (item === undefined || item === null || item === "") delete config[key];
    }
    if (config.tage !== undefined) config.tage = Math.min(Math.max(Math.round(Number(config.tage)) || 1, 1), MAX_DAYS);
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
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
  .day.past { opacity: 0.75; }
  .days.withpast { grid-template-columns: 44px; }
  .pasttoggle { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; padding: 4px 2px; border: 1px dashed var(--divider-color, #ccc); border-radius: 12px; background: none; color: var(--secondary-text-color); font: inherit; font-size: 0.7em; cursor: pointer; }
  .pasttoggle:hover { color: var(--primary-color); border-color: var(--primary-color); }
  .days { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(96px, 1fr); gap: 8px; overflow-x: auto; padding-bottom: 4px; }
  .day { border-radius: 12px; background: var(--secondary-background-color, #f3f3f3); padding: 6px; display: flex; flex-direction: column; gap: 4px; min-height: 120px; }
  .day.today { outline: 2px solid var(--primary-color); outline-offset: -2px; }
  .daylabel { font-size: 0.85em; font-weight: 600; }
  .dayimg { width: 100%; aspect-ratio: 4/3; object-fit: cover; border-radius: 8px; }
  .dayname { font-size: 0.85em; line-height: 1.2; }
  .dayempty { color: var(--secondary-text-color); font-size: 0.85em; margin: auto; }
  .link { color: var(--primary-color); font-size: 0.85em; text-decoration: underline; }
  .row { display: flex; gap: 10px; overflow-x: auto; padding-bottom: 4px; align-items: flex-start; }
  .row.wrap { flex-wrap: wrap; overflow: visible; }
  .mini { width: 120px; flex: none; display: flex; flex-direction: column; gap: 4px; }
  .miniimg { width: 120px; height: 90px; object-fit: cover; border-radius: 10px; }
  .mininame { font-size: 0.85em; line-height: 1.2; }
  .who { display: flex; align-items: center; flex-wrap: wrap; gap: 2px 4px; font-size: 0.8em; }
  .who .wishday { white-space: nowrap; font-size: 1em; }
  .nowrap { white-space: nowrap; }
  .people { display: flex; gap: 14px; flex-wrap: wrap; }
  .person { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 6px; border-radius: 14px; border: 2px solid transparent; }
  .person.active { border-color: var(--primary-color); background: var(--secondary-background-color); }
  .avatar { width: 36px; height: 36px; border-radius: 50%; object-fit: cover; flex: none; }
  .avatar.big { width: 64px; height: 64px; }
  .initials { display: inline-flex; align-items: center; justify-content: center; background: var(--primary-color); color: var(--text-primary-color, #fff); font-weight: 600; }
  .avatar.big.initials { font-size: 1.4em; }
  .kidhead { display: flex; align-items: center; gap: 8px 20px; flex-wrap: wrap; }
  .counter { color: var(--secondary-text-color); font-size: 0.9em; flex: 1 1 200px; }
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
  .selection { flex-direction: row; flex-wrap: wrap; }
  .bigimg { width: 220px; max-width: 100%; aspect-ratio: 4/3; object-fit: cover; border-radius: 12px; }
  .selbody { flex: 1 1 260px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .daypick input { padding: 6px; border-radius: 8px; border: 1px solid var(--divider-color); font: inherit; }
  .tilebtn { display: block; align-self: flex-start; }
  .planned { display: flex; flex-direction: column; gap: 2px; flex: none; }
  .planned .dayactions { justify-content: center; }
  .small { font-size: 0.8em; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; }
  .chip { padding: 6px 12px; border-radius: 16px; border: 1px solid var(--divider-color); }
  .chip.active { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  .chip[disabled] { opacity: 0.45; cursor: default; }
  .dayhints { display: flex; flex-direction: column; gap: 2px; margin-top: auto; border-top: 1px dashed var(--divider-color); padding-top: 4px; }
  .hint-item { display: flex; align-items: center; gap: 4px; font-size: 0.75em; color: var(--secondary-text-color); }
  .hint-item .badge { width: 18px; height: 18px; }
  .wishday { font-size: 0.8em; color: var(--primary-color); }
  .daydish { display: flex; flex-direction: column; gap: 4px; }
  .dayactions { display: flex; gap: 4px; justify-content: flex-end; margin-top: auto; }
  .iconbtn { width: 32px; height: 32px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; color: var(--secondary-text-color); --mdc-icon-size: 20px; }
  .iconbtn:hover, .iconbtn:focus-visible { background: var(--divider-color); color: var(--primary-text-color); }
  .moveimg .bigimg { width: 160px; }
  .day.clickable { cursor: pointer; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
  .day.clickable:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .info { position: absolute; right: 6px; bottom: 6px; width: 26px; height: 26px; border-radius: 50%; background: rgba(0,0,0,0.6); color: #fff; font: italic 600 15px/26px serif; text-align: center; }
  .time { position: absolute; right: 6px; top: 6px; background: rgba(0,0,0,0.6); color: #fff; font-size: 0.7em; padding: 2px 6px; border-radius: 8px; }
  .lock { top: 28px; }
  dialog.pick { border: none; border-radius: 16px; padding: 0; width: min(720px, 96vw); max-width: 96vw; max-height: 92vh; overflow: auto; background: var(--ha-card-background, var(--card-background-color, #fff)); color: var(--primary-text-color); box-shadow: 0 8px 32px rgba(0,0,0,0.35); }
  dialog.pick::backdrop { background: rgba(0,0,0,0.5); }
  #pickbody { position: relative; padding: 16px; }
  #pickbody .panel { border: none; padding: 0; }
  #pickbody .paneltitle { padding-right: 40px; }
  .pickclose { position: absolute; right: 10px; top: 10px; }
  dialog.recipe { border: none; border-radius: 16px; padding: 0; width: min(920px, 96vw); height: min(92vh, 1200px); max-width: 96vw; max-height: 92vh; background: var(--ha-card-background, var(--card-background-color, #fff)); color: var(--primary-text-color); box-shadow: 0 8px 32px rgba(0,0,0,0.35); }
  dialog.recipe[open] { display: flex; flex-direction: column; }
  dialog.recipe::backdrop { background: rgba(0,0,0,0.5); }
  .rhead { display: flex; gap: 12px; align-items: center; padding: 12px 16px; border-bottom: 1px solid var(--divider-color); }
  .rimg { width: 64px; height: 48px; object-fit: cover; border-radius: 8px; flex: none; }
  .rtitle { flex: 1; min-width: 0; font-size: 1.1em; }
  .close { font-size: 1.3em; padding: 4px 8px; }
  .rdesc { padding: 8px 16px; color: var(--secondary-text-color); }
  .rbody { flex: 1; display: flex; min-height: 0; background: var(--secondary-background-color, #eee); }
  .rbody iframe { flex: 1; border: none; width: 100%; height: 100%; background: #fff; }
  .rwait { margin: auto; padding: 24px; color: var(--secondary-text-color); text-align: center; }
  .ractions { display: flex; gap: 10px; justify-content: flex-end; padding: 10px 16px; border-top: 1px solid var(--divider-color); }
  .ractions a { color: inherit; text-decoration: none; }
  @media (max-width: 600px) { .controls { position: static; } .grid { grid-template-columns: repeat(auto-fill, minmax(104px, 1fr)); } }
`;

class WunschtellerSpeiseplanCard extends WunschtellerCard {
  static fixedMode = "speiseplan";
}

if (!customElements.get("wunschteller-card")) {
  customElements.define("wunschteller-card", WunschtellerCard);
  customElements.define("wunschteller-card-editor", WunschtellerCardEditor);
  customElements.define("wunschteller-speiseplan-card", WunschtellerSpeiseplanCard);
  customElements.define("wunschteller-titel-editor", WunschtellerTitleEditor);
  window.customCards = window.customCards || [];
  window.customCards.push(
    {
      type: "wunschteller-card",
      name: "Wunschteller",
      description: "Wünschen für Kinder, Festlegen und Kochen für Erwachsene – mit Bildern aus Mealie.",
      preview: false,
      documentationURL: "https://github.com/wassy92x/hass_wunschteller",
    },
    {
      type: "wunschteller-speiseplan-card",
      name: "Wunschteller: Speiseplan",
      description: "Was es an den nächsten Tagen gibt – mit Bildern und Rezept.",
      preview: false,
      documentationURL: "https://github.com/wassy92x/hass_wunschteller",
    },
  );
}
