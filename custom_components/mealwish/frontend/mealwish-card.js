/*
 * MealWish – Dashboard-Karten der Integration „MealWish“.
 *
 * mealwish-card mit „mode“:
 *   kids        Personenwahl mit Zähler, offene Wünsche aller Kinder,
 *               Bildraster, Beilagen, Wünschen
 *   adults      Bildauswahl, Planen, Heute kochen und offene Wünsche
 * mealwish-recipe-card: ein Rezept mit Bild, Zutaten und Zubereitung, über recipe_id oder
 *   entity (Attribut recipe_id); dieselbe Karte zeigt das Rezept-Popup der anderen Karten.
 * mealwish-plan-card:
 *   view: edit (Standard) oder read_only; bei read_only gibt es auch für
 *   Erwachsene keine Knöpfe zum Ändern, ein Tipp öffnet nur das Rezept.
 *   Speiseplan als Tagesleiste ab heute; „Früher“ wechselt zu ebenso vielen vergangenen
 *   Tagen (nach rechts bis gestern gescrollt), „Heute“ rechts davon wieder zurück
 *   (show_past: false blendet beide Knöpfe aus; Standard: gezeigt).
 *   (Erwachsene: Verschieben, ab heute auch Streichen). Darunter „Geplante Gerichte“ ohne
 *   Tag; Erwachsene ordnen sie per Tipp einem Tag zu, haken sie als heute gekocht ab
 *   oder entfernen sie.
 *   tap_action, hold_action und double_tap_action wie bei den Standard-Karten; in
 *   allen Texten werden {{ date }}, {{ recipe_id }}, {{ meal }}, {{ side_ids }}
 *   (bei mehreren Beilagen mit Komma getrennt) und {{ sides }} des angetippten Tages
 *   eingesetzt. Ohne tap_action öffnet ein
 *   Tipp das Rezept.
 *
 * Ein Tipp auf das Info-Zeichen eines Gerichts öffnet das Rezept als PDF aus Mealie,
 * durchgereicht über Home Assistant.
 *
 * Alle Daten kommen aus einer Antwort von mealwish.get_catalog. Änderungen
 * laufen über die Aktionen der Integration und die To-do-Aktionen; die Regeln prüft
 * immer der Server. Bilder kommen über die Bild-Durchleitung der Integration und
 * werden mit auth/sign_path signiert.
 */

const DOMAIN = "mealwish";
const CHUNK = 24;
const SIGN_SECONDS = 24 * 3600;
const MAX_DAYS = 14;
const HOLD_MS = 500;
const DOUBLE_TAP_MS = 250;
const ACTION_KINDS = ["tap", "hold", "double_tap"];

// --- Sprache ---------------------------------------------------------------------
// Texte je Sprache; fehlt die Sprache des Benutzers oder ein Text, gilt Englisch.
const TEXTS = {
  en: {
    weekdays: ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
    shortDay: (wd, d, m) => `${wd} ${m}/${d}`,
    and: "and",
    loading: "Loading MealWish …",
    unreachable: "MealWish not reachable: {error}",
    today: "Today",
    todayLower: "today",
    comesOn: "coming on {day}",
    servedToday: "served today",
    servedAgo: ({ n }) => (n === 1 ? "served 1 day ago" : `served ${n} days ago`),
    isPlanned: "is planned",
    elaborateFull: "{max} of {max} elaborate",
    quickFull: "{max} of {max} easy",
    move: "Move",
    strike: "Remove from plan",
    away: "away",
    openDay: "open",
    wishesFor: "{name} wishes for {meal}",
    wishDayHint: "Wish day – just a hint",
    viewRecipe: "View recipe",
    assignDay: "Assign to a day",
    plannedMeals: "Planned meals",
    cookedToday: "Cooked today",
    remove: "Remove",
    yes: "Yes",
    takeBackButton: "Take back",
    hidePast: "Hide past days",
    fromToday: "Today",
    showPast: "Show the last {n} days",
    earlier: "Earlier",
    unknownMeal: "No longer in Mealie",
    withSides: "with {sides}",
    whoWishes: "Who wants something? Tap your picture.",
    noKids: "No children have been set up yet.",
    listFull: "Your wish list is full. Tap a meal to swap a wish.",
    noneFree: "No wishes are free right now: meals planned by adults count too.",
    wishesLeft: ({ n, quick, elaborate }) =>
      `${n} ${n === 1 ? "wish" : "wishes"} left: ${quick} easy, ${elaborate} elaborate.`,
    wishDay: "Wish day",
    waiting: ({ n }) => (n === 0 ? "today" : `${n} ${n === 1 ? "day" : "days"}`),
    waitingTitle: ({ n }) => (n === 0 ? "Wished for today" : `Waiting for ${n} ${n === 1 ? "day" : "days"}`),
    wishDayOn: "Wish day {day}",
    takeBack: "Take back wish",
    wishToo: "Wish for it too",
    openWishes: "Open wishes",
    fairShort: "{f}/{w}",
    fairTitle: ({ name, f, w, days }) =>
      `${name}: ${f} of ${w} ${w === 1 ? "wish" : "wishes"} fulfilled or planned in the last ${days} ${days === 1 ? "day" : "days"}`,
    fairTurn: "next in line",
    fairDays: ({ days }) => `last ${days} ${days === 1 ? "day" : "days"}`,
    fairLine: ({ f, w, days }) => `${f} of ${w} fulfilled in ${days} ${days === 1 ? "day" : "days"}`,
    noOpenWishes: "No open wishes.",
    favourites: "Your favourites",
    timesWished: "{n}× wished",
    swapTitle: "{name}, your list is full – which wish do you swap for it?",
    cancel: "Cancel",
    whichSides: "Which side dishes?",
    any: "any",
    none: "none",
    alreadyTaken: "Already taken: {name}",
    forDay: "For a specific day?",
    all: "All",
    searchMeal: "Search meal",
    easy: "Easy",
    elaborate: "Elaborate",
    easyLower: "easy",
    elaborateLower: "elaborate",
    popular: "Popular",
    notEatenLong: "Not eaten for a while",
    byDuration: "Duration",
    hideUnavailable: "Hide unavailable",
    noMatch: "No meal matches the selection.",
    loadMore: "Loading more …",
    easyFlagTitle: "Easy and quick",
    moreMeals: "More meals",
    wishAs: "Wish as {name}",
    adultsOnly: "Fixing and cooking is for adults only. Here you see the overview.",
    otherDate: "Other date",
    cookedChip: "Already had it",
    planFor: "Plan for {day}",
    planToday: "Add for today",
    planOpen: "Plan without a day",
    cookedOn: "Mark as cooked on {day}",
    markCooked: "Mark as cooked",
    chooseDay: "Choose a day",
    pastNote: "In the past: counts as cooked on that day.",
    cookedNote: "Open wishes for this meal count as fulfilled today.",
    cookedDone: "Marked as cooked",
    fixedDone: "Fixed",
    cookDone: "Added for today",
    fixedFor: "Fixed for {day}",
    movedTo: "Moved to {day}",
    movedOpen: "Back with the planned meals, day still open",
    strikeConfirm: "Remove the meal on {day} from the meal plan?",
    struck: "Removed from plan",
    meal: "Meal",
    cookedConfirm: "Did you cook {name} today?",
    removeConfirm: "Remove {name}?",
    removed: "Removed",
    youAreAway: "You are away",
    targetOpen: "without a day to the planned meals",
    targetTo: "to {day}",
    sinceOpen: "planned, day still open",
    assignTitle: "Assign {meal} to a day",
    moveTitle: "Move {meal}",
    soFar: "So far: {since}",
    freeDay: "To a free day",
    orNoDay: "Or without a day",
    openChip: "Planned meals, day still open",
    moveButton: "Move",
    close: "Close",
    recipeLoading: "Loading recipe …",
    details: "Details",
    servings: "Servings",
    prepTime: "Prep",
    cookTime: "Cook",
    totalTime: "Total",
    ingredients: "Ingredients",
    instructions: "Instructions",
    noDetails: "Mealie has no further details for this recipe.",
    noRecipeToday: "No meal is planned.",
    recipeCardName: "MealWish recipe",
    recipeCardDescription: "A recipe from Mealie with picture, ingredients and instructions.",
    errRecipe: "Please set recipe_id or entity.",
    errBool: "{key} must be true or false.",
    edRecipe: "Recipe",
    edRecipeEntity: "Or recipe from an entity",
    edRecipeEntityHelp: "An entity with the attribute recipe_id, e.g. the sensor for today's meal. Used when no recipe is picked.",
    edShowDetails: "Show details",
    edDetailsExpanded: "Details expanded",
    edShowInstructions: "Show instructions",
    edInstructionsExpanded: "Instructions expanded",
    openMealie: "Open in Mealie",
    recipeFailed: "The recipe details could not be loaded from Mealie right now.",
    takeBackConfirm: "Really take back your wish {meal}?",
    takenBack: "Wish {meal} taken back",
    wished: "{meal} wished",
    errMode: "mode must be “kids” or “adults”",
    errDays: "days must be a whole number from 1 to {max}",
    errView: "view must be “edit” or “read_only”",
    errShowPast: "show_past must be true or false",
    edTitle: "Heading (optional, otherwise “Meal plan”)",
    edDays: "Number of days (1–{max}, empty = as long as the meal plan)",
    edView: "View",
    edShowPast: "Show “Earlier” / “Today” button",
    edEdit: "Edit",
    edViewOnly: "View only",
    edTap: "Tap action (empty = open recipe)",
    edHold: "Hold action",
    edDoubleTap: "Double tap action",
    edViewHelp: "Edit: adults move, remove and assign days. View only: no buttons for changes.",
    edTapHelp:
      "Placeholders: {{ date }}, {{ recipe_id }}, {{ meal }}, {{ side_ids }} (several separated by commas), {{ sides }}",
    edMode: "Mode",
    edModeKids: "Kids: wishing",
    edModeAdults: "Adults: fixing and cooking",
    edHeading: "Heading (optional)",
    cardDescription: "Wishing for kids, fixing and cooking for adults – with pictures from Mealie.",
    planCardName: "MealWish: Meal plan",
    planCardDescription: "What is on the menu in the next days – with pictures and recipes.",
  },
  de: {
    weekdays: ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"],
    shortDay: (wd, d, m) => `${wd} ${d}.${m}.`,
    and: "und",
    loading: "Lade MealWish …",
    unreachable: "MealWish nicht erreichbar: {error}",
    today: "Heute",
    todayLower: "heute",
    comesOn: "kommt am {day}",
    servedToday: "gibt es heute",
    servedAgo: ({ n }) => `gab es vor ${n} ${n === 1 ? "Tag" : "Tagen"}`,
    isPlanned: "ist geplant",
    elaborateFull: "{max} von {max} aufwendig",
    quickFull: "{max} von {max} einfach",
    move: "Verschieben",
    strike: "Streichen",
    away: "unterwegs",
    openDay: "offen",
    wishesFor: "{name} wünscht sich {meal}",
    wishDayHint: "Wunschtag – nur ein Hinweis",
    viewRecipe: "Rezept ansehen",
    assignDay: "Einem Tag zuordnen",
    plannedMeals: "Geplante Gerichte",
    cookedToday: "Heute gekocht",
    remove: "Entfernen",
    yes: "Ja",
    takeBackButton: "Zurücknehmen",
    hidePast: "Vergangene Tage ausblenden",
    fromToday: "Heute",
    showPast: "Die letzten {n} Tage zeigen",
    earlier: "Früher",
    unknownMeal: "Nicht mehr in Mealie",
    withSides: "mit {sides}",
    whoWishes: "Wer wünscht sich etwas? Tippe auf dein Bild.",
    noKids: "Es sind noch keine Kinder eingerichtet.",
    listFull: "Deine Wunschliste ist voll. Tippe ein Gericht an, um einen Wunsch zu tauschen.",
    noneFree: "Gerade ist kein Wunsch frei: Was Erwachsene geplant haben, zählt mit.",
    wishesLeft: ({ n, quick, elaborate }) =>
      `Noch ${n} ${n === 1 ? "Wunsch" : "Wünsche"} frei: ${quick} einfach, ${elaborate} aufwendig.`,
    wishDay: "Wunschtag",
    waiting: ({ n }) => (n === 0 ? "heute" : `${n} ${n === 1 ? "Tag" : "Tage"}`),
    waitingTitle: ({ n }) => (n === 0 ? "Heute gewünscht" : `Wartet seit ${n} ${n === 1 ? "Tag" : "Tagen"}`),
    wishDayOn: "Wunschtag {day}",
    takeBack: "Wunsch zurücknehmen",
    wishToo: "Auch wünschen",
    openWishes: "Offene Wünsche",
    fairShort: "{f}/{w}",
    fairTitle: ({ name, f, w, days }) =>
      `${name}: ${f} von ${w} ${w === 1 ? "Wunsch" : "Wünschen"} in den letzten ${days} ${days === 1 ? "Tag" : "Tagen"} erfüllt oder eingeplant`,
    fairTurn: "ist dran",
    fairDays: ({ days }) => `${days} ${days === 1 ? "Tag" : "Tage"}`,
    fairLine: ({ f, w, days }) => `${f} von ${w} erfüllt in ${days} ${days === 1 ? "Tag" : "Tagen"}`,
    noOpenWishes: "Keine offenen Wünsche.",
    favourites: "Deine Lieblinge",
    timesWished: "{n}× gewünscht",
    swapTitle: "{name}, deine Liste ist voll – welchen Wunsch tauschst du dafür?",
    cancel: "Abbrechen",
    whichSides: "Welche Beilagen?",
    any: "egal",
    none: "ohne",
    alreadyTaken: "Schon belegt: {name}",
    forDay: "Für einen bestimmten Tag?",
    all: "Alle",
    searchMeal: "Gericht suchen",
    easy: "Einfach",
    elaborate: "Aufwendig",
    easyLower: "einfach",
    elaborateLower: "elaborate",
    popular: "Beliebt",
    notEatenLong: "Lange nicht gegessen",
    byDuration: "Dauer",
    hideUnavailable: "Nicht wählbare ausblenden",
    noMatch: "Kein Gericht passt zur Auswahl.",
    loadMore: "Weitere laden …",
    easyFlagTitle: "Einfach und schnell",
    moreMeals: "Weitere Gerichte",
    wishAs: "Als {name} wünschen",
    adultsOnly: "Festlegen und Kochen ist nur für Erwachsene. Ihr seht hier die Übersicht.",
    otherDate: "Anderes Datum",
    cookedChip: "Gab es schon",
    planFor: "Für {day} einplanen",
    planToday: "Für heute eintragen",
    planOpen: "Ohne Tag einplanen",
    cookedOn: "Als gekocht am {day} eintragen",
    markCooked: "Als gekocht markieren",
    chooseDay: "Tag wählen",
    pastNote: "Liegt in der Vergangenheit: zählt als an diesem Tag gekocht.",
    cookedNote: "Offene Wünsche zu diesem Gericht gelten als heute erfüllt.",
    cookedDone: "Als gekocht markiert",
    fixedDone: "Festgelegt",
    cookDone: "Für heute eingetragen",
    fixedFor: "Festgelegt für {day}",
    movedTo: "Verschoben auf {day}",
    movedOpen: "Bei den geplanten Gerichten, Tag noch offen",
    strikeConfirm: "Gericht am {day} aus dem Essensplan streichen?",
    struck: "Gestrichen",
    meal: "Gericht",
    cookedConfirm: "{name} heute gekocht?",
    removeConfirm: "{name} entfernen?",
    removed: "Entfernt",
    youAreAway: "Ihr seid unterwegs",
    targetOpen: "ohne Tag zu den geplanten Gerichten",
    targetTo: "auf {day}",
    sinceOpen: "geplant, Tag noch offen",
    assignTitle: "{meal} einem Tag zuordnen",
    moveTitle: "{meal} verschieben",
    soFar: "Bisher: {since}",
    freeDay: "Auf einen freien Tag",
    orNoDay: "Oder ohne Tag",
    openChip: "Geplante Gerichte, Tag noch offen",
    moveButton: "Verschieben",
    close: "Schließen",
    recipeLoading: "Rezept wird geladen …",
    details: "Details",
    servings: "Portionen",
    prepTime: "Vorbereitung",
    cookTime: "Kochen",
    totalTime: "Gesamt",
    ingredients: "Zutaten",
    instructions: "Zubereitung",
    noDetails: "Mealie hat zu diesem Rezept keine weiteren Angaben.",
    noRecipeToday: "Es ist kein Gericht geplant.",
    recipeCardName: "MealWish Rezept",
    recipeCardDescription: "Ein Rezept aus Mealie mit Bild, Zutaten und Zubereitung.",
    errRecipe: "Bitte recipe_id oder entity angeben.",
    errBool: "{key} muss true oder false sein.",
    edRecipe: "Rezept",
    edRecipeEntity: "Oder Rezept aus einer Entität",
    edRecipeEntityHelp: "Eine Entität mit dem Attribut recipe_id, z. B. der Sensor für das heutige Gericht. Gilt, wenn kein Rezept gewählt ist.",
    edShowDetails: "Details zeigen",
    edDetailsExpanded: "Details aufgeklappt",
    edShowInstructions: "Zubereitung zeigen",
    edInstructionsExpanded: "Zubereitung aufgeklappt",
    openMealie: "In Mealie öffnen",
    recipeFailed: "Die Rezeptdetails ließen sich gerade nicht aus Mealie laden.",
    takeBackConfirm: "Deinen Wunsch {meal} wirklich zurücknehmen?",
    takenBack: "Wunsch {meal} zurückgenommen",
    wished: "{meal} gewünscht",
    errMode: "mode muss „kids“ oder „adults“ sein",
    errDays: "days muss eine ganze Zahl von 1 bis {max} sein",
    errView: "view muss „edit“ oder „read_only“ sein",
    errShowPast: "show_past muss true oder false sein",
    edTitle: "Überschrift (optional, sonst „Speiseplan“)",
    edDays: "Anzahl Tage (1–{max}, leer = so lang wie der Speiseplan)",
    edView: "Ansicht",
    edShowPast: "Knopf „Früher“ / „Heute“ zeigen",
    edEdit: "Bearbeiten",
    edViewOnly: "Nur ansehen",
    edTap: "Aktion beim Tippen (leer = Rezept öffnen)",
    edHold: "Aktion beim Halten",
    edDoubleTap: "Aktion beim Doppeltippen",
    edViewHelp: "Bearbeiten: Erwachsene verschieben, streichen und ordnen Tage zu. Nur ansehen: keine Knöpfe zum Ändern.",
    edTapHelp:
      "Platzhalter: {{ date }}, {{ recipe_id }}, {{ meal }}, {{ side_ids }} (mehrere mit Komma), {{ sides }}",
    edMode: "Modus",
    edModeKids: "Kinder: Wünschen",
    edModeAdults: "Erwachsene: Festlegen und Kochen",
    edHeading: "Überschrift (optional)",
    cardDescription: "Wünschen für Kinder, Festlegen und Kochen für Erwachsene – mit Bildern aus Mealie.",
    planCardName: "MealWish: Speiseplan",
    planCardDescription: "Was es an den nächsten Tagen gibt – mit Bildern und Rezept.",
  },
};
const FALLBACK = "en";
// Bis Home Assistant die Sprache des Benutzers meldet: Sprache der Seite.
let LANG = FALLBACK;
const pickLanguage = (value) => {
  const code = String(value || "").toLowerCase().split(/[-_]/)[0];
  return code in TEXTS ? code : FALLBACK;
};
const setLanguage = (hass) => {
  LANG = pickLanguage(hass?.locale?.language || hass?.language);
  return LANG;
};
LANG = pickLanguage(globalThis.document?.documentElement?.lang || globalThis.navigator?.language);
// Text in der Sprache des Benutzers; {name} wird ersetzt, Funktionen bekommen die Werte.
const t = (key, vars = {}) => {
  const entry = TEXTS[LANG]?.[key] ?? TEXTS[FALLBACK][key] ?? key;
  if (typeof entry === "function") return entry(vars);
  return String(entry).replace(/\{(\w+)\}/g, (match, name) => (name in vars ? String(vars[name]) : match));
};

// Platzhalter wie {{ date }} in einer Aktion ersetzen. Steht ein Platzhalter allein in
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
  names.length <= 1 ? names.join("") : `${names.slice(0, -1).join(", ")} ${t("and")} ${names[names.length - 1]}`;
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
    service: "get_catalog",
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

// Knöpfe wie sonst in Home Assistant (ha-button); fehlt es, ein schlichter Knopf.
// kind: "primary" (Hauptaktion), "danger" (Entfernen) oder "secondary" (Abbrechen, Schließen, Links).
const haButton = (kind, attrs, label) => {
  if (!customElements.get("ha-button")) {
    return attrs.includes("href=")
      ? `<a class="${kind}" ${attrs}>${label}</a>`
      : `<button class="${kind}" ${attrs}>${label}</button>`;
  }
  const look =
    kind === "primary"
      ? `variant="brand" appearance="accent"`
      : kind === "danger"
        ? `variant="danger" appearance="accent"`
        : `variant="brand" appearance="plain"`;
  return `<ha-button class="habtn ${kind}" ${look} ${attrs}>${label}</ha-button>`;
};

// Symbolknopf wie in Home Assistant (ha-icon-button); fehlt es, ein schlichter Knopf.
const INFO_PATH =
  "M11,9H13V7H11M12,20C7.59,20 4,16.41 4,12C4,7.59 7.59,4 12,4C16.41,4 20,7.59 20,12C20,16.41 16.41,20 12,20M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M11,17H13V11H11V17Z";

const haIconButton = (cls, attrs, icon, label) =>
  customElements.get("ha-icon-button")
    ? `<ha-icon-button class="${cls}" ${attrs} label="${label}"><ha-icon icon="${icon}"></ha-icon></ha-icon-button>`
    : `<button class="${cls}" ${attrs} title="${label}" aria-label="${label}"><ha-icon icon="${icon}"></ha-icon></button>`;

// Auswahl-Chip wie die Labels in Home Assistant (ha-label); fehlt es, ein schlichter Knopf.
const haChip = (active, disabled, attrs, label, title = "") => {
  const cls = `chip${active ? " active" : ""}${disabled ? " disabled" : ""}`;
  const tip = title ? ` title="${esc(title)}"` : "";
  return customElements.get("ha-label")
    ? `<ha-label dense role="button" class="${cls}" tabindex="${disabled ? -1 : 0}" aria-disabled="${disabled}" aria-pressed="${active}" ${attrs}${tip}>${label}</ha-label>`
    : `<button class="${cls}" ${attrs} ${disabled ? "disabled" : ""}${tip}>${label}</button>`;
};

// Auswahlfeld wie sonst in Home Assistant (ha-select); fehlt es, das des Browsers.
const haSelect = (id, options, value) =>
  customElements.get("ha-select")
    ? `<ha-select id="${id}" class="haselect" data-options="${esc(JSON.stringify(options))}" data-value="${esc(value)}"></ha-select>`
    : `<select id="${id}">${options
        .map((o) => `<option value="${esc(o.value)}" ${o.value === value ? "selected" : ""}>${esc(o.label)}</option>`)
        .join("")}</select>`;

const hydrateSelects = (root) => {
  root.querySelectorAll("ha-select.haselect").forEach((el) => {
    el.options = JSON.parse(el.dataset.options);
    el.value = el.dataset.value;
  });
  root.querySelectorAll("ha-input.hasearch").forEach((el) => {
    el.value = el.dataset.value;
  });
};

// Home Assistant lädt seine Datumsauswahl (ha-date-input) erst bei Bedarf. Ein kurz
// eingehängter Datums-Selektor holt sie nach; bis dahin dient das Datumsfeld des Browsers.
let dateInputLoading;
const loadDateInput = (hass) => {
  if (customElements.get("ha-date-input")) return Promise.resolve(true);
  if (!dateInputLoading && hass) {
    dateInputLoading = customElements.whenDefined("ha-selector").then(async () => {
      const probe = document.createElement("ha-selector");
      probe.hass = hass;
      probe.selector = { date: {} };
      probe.style.display = "none";
      document.body.appendChild(probe);
      const loaded = await Promise.race([
        customElements.whenDefined("ha-date-input").then(() => true),
        new Promise((resolve) => setTimeout(() => resolve(false), 10000)),
      ]);
      probe.remove();
      return loaded;
    });
  }
  return dateInputLoading ?? Promise.resolve(false);
};

// Popups als ha-dialog wie sonst in Home Assistant; bis es geladen ist, das des Browsers.
function dialogTag(id) {
  return customElements.get("ha-dialog")
    ? `<ha-dialog id="${id}" class="${id}"></ha-dialog>`
    : `<dialog id="${id}" class="${id}"></dialog>`;
}

function isHaDialog(dialog) {
  return dialog?.localName === "ha-dialog";
}

function openDialog(dialog) {
  if (isHaDialog(dialog)) dialog.open = true;
  else if (!dialog.open) dialog.showModal();
}

function closeDialog(dialog) {
  if (isHaDialog(dialog)) dialog.open = false;
  else dialog.close();
}

// Titel und Knöpfe eines Popups in Kopf und Fuß des ha-dialog.
function slotInto(dialog, content, selector, slot) {
  dialog.querySelectorAll(`:scope > [slot="${slot}"]`).forEach((el) => el.remove());
  const el = content.querySelector(selector);
  if (!el) return;
  el.slot = slot;
  dialog.append(el);
}

const parseDay = (iso) => {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d);
};
const daysBetween = (fromIso, toIso) => Math.round((parseDay(toIso) - parseDay(fromIso)) / 86400000);
// Icon vor dem Text eines ha-button (Slot „start“).
const btnIcon = (icon) => `<ha-icon slot="start" icon="${icon}"></ha-icon>`;

const shortDay = (iso) => {
  const d = parseDay(iso);
  const texts = TEXTS[LANG] ?? TEXTS[FALLBACK];
  return texts.shortDay(texts.weekdays[d.getDay()], d.getDate(), d.getMonth() + 1);
};
const initials = (name) =>
  String(name || "?")
    .split(/\s+/)
    .map((part) => part[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

class MealWishCard extends HTMLElement {
  // Die Speiseplan-Karte hat einen festen Modus; mealwish-card liest „mode“.
  static fixedMode = null;

  static getConfigElement() {
    return document.createElement(this.fixedMode ? "mealwish-plan-card-editor" : "mealwish-card-editor");
  }

  static getStubConfig() {
    return this.fixedMode ? {} : { mode: "kids" };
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
    this._ui = { tab: "", search: "", filter: "all", sort: "popular", hideBlocked: true, shown: CHUNK };
    this._pending = null; // Kinder: {meal, sides, replace?, swap?}
    this._selected = null; // Erwachsene: {meal, sides, to}
    this._busy = false;
  }

  setConfig(config) {
    const mode = this.constructor.fixedMode ?? config?.mode ?? "kids";
    if (!["kids", "adults", "plan"].includes(mode)) {
      throw new Error(t("errMode"));
    }
    if (config?.days !== undefined && !(Number.isInteger(config.days) && config.days >= 1 && config.days <= MAX_DAYS)) {
      throw new Error(t("errDays", { max: MAX_DAYS }));
    }
    if (config?.view !== undefined && !["read_only", "edit"].includes(config.view)) {
      throw new Error(t("errView"));
    }
    if (config?.show_past !== undefined && typeof config.show_past !== "boolean") {
      throw new Error(t("errShowPast"));
    }
    this._config = { ...config, mode };
    if (this._data) this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    const lang = setLanguage(hass);
    if (lang !== this._lang) {
      this._lang = lang;
      if (this._data) this._render();
    }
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
    const ids = this._data?.entities ?? [];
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
    const me = this._data.me;
    if (me.role === "kid") {
      this._person = me.person;
    } else if (this._person && !this._data.kids.some((k) => k.person === this._person)) {
      this._person = null;
    }
  }

  get _isKidsMode() {
    return this._config.mode === "kids";
  }

  // Tage des Speiseplans (Wunschtage, freie Plätze).
  get _windowDays() {
    return this._data.days.slice(0, this._data.limits.days ?? this._data.days.length);
  }

  // Tage, die die Speiseplan-Karte zeigt: aus der Karte, sonst so lang wie der Speiseplan.
  get _shownDays() {
    const wanted = Number(this._config.days) || this._data.limits.days || this._data.days.length;
    return this._data.days.slice(0, Math.min(Math.max(wanted, 1), this._data.days.length));
  }

  // Tag aus dem Speiseplan oder den vergangenen Tagen.
  _findDay(iso) {
    return this._data.days.find((d) => d.date === iso) ?? (this._data.past ?? []).find((d) => d.date === iso);
  }

  get _isPlanMode() {
    return this._config?.mode === "plan";
  }

  get _kid() {
    return this._data?.kids.find((k) => k.person === this._person) ?? null;
  }

  _meal(id) {
    return this._mealIndex?.get(id);
  }

  _side(id) {
    return this._sideIndex?.get(id);
  }

  _indexData() {
    if (this._indexedFrom === this._data) return;
    this._indexedFrom = this._data;
    this._mealIndex = new Map(this._data.meals.map((d) => [d.id, d]));
    this._sideIndex = new Map(this._data.sides.map((s) => [s.id, s]));
    this._wishedBy = new Map();
    for (const kid of this._data.kids) {
      for (const wish of kid.wishes) {
        const list = this._wishedBy.get(wish.meal) ?? [];
        list.push({ kid, wish });
        this._wishedBy.set(wish.meal, list);
      }
    }
    this._planned = new Set(this._data.window.map((e) => e.meal));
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
    if (kid.image) {
      return `<img class="${cls}" src="${esc(this._hass.hassUrl(kid.image))}" alt="${esc(kid.name)}" title="${esc(kid.name)}">`;
    }
    return `<span class="${cls} initials" title="${esc(kid.name)}">${esc(initials(kid.name))}</span>`;
  }

  // --- Regeln für die Anzeige ----------------------------------------------------

  _mealStatus(meal, kid) {
    const today = this._data.today;
    const planned = this._planned.has(meal.id);
    const status = { wishedBy: this._wishedBy.get(meal.id) ?? [], reason: null, own: null };
    if (kid) status.own = kid.wishes.find((w) => w.meal === meal.id) ?? null;
    if (meal.planned_on) {
      status.reason = t("comesOn", { day: shortDay(meal.planned_on) });
    } else if (meal.blocked_until && meal.last_cooked) {
      const ago = daysBetween(meal.last_cooked, today);
      status.reason = ago === 0 ? t("servedToday") : t("servedAgo", { n: ago });
    } else if (planned) {
      status.reason = t("isPlanned");
    } else if (kid && !status.own && !meal.quick && kid.elaborate_free === 0 && kid.free > 0) {
      const max = this._data.limits.elaborate;
      status.reason = t("elaborateFull", { max });
    } else if (kid && !status.own && meal.quick && kid.easy_free === 0 && kid.free > 0) {
      const max = this._data.limits.easy;
      status.reason = t("quickFull", { max });
    }
    // Eigene offene Wünsche lassen sich immer antippen (zurücknehmen).
    status.selectable = !status.reason || Boolean(status.own);
    return status;
  }

  _popularity(meal, kid) {
    return kid ? (kid.popular[meal.id] ?? 0) : (this._data.family_popular[meal.id] ?? 0);
  }

  _filteredMeals() {
    const kid = this._isKidsMode ? this._kid : null;
    const { tab, search, filter, sort, hideBlocked } = this._ui;
    const needle = search.trim().toLocaleLowerCase(LANG);
    let list = this._data.meals.filter((meal) => {
      if (tab && !meal.categories.includes(tab)) return false;
      if (filter === "easy" && !meal.quick) return false;
      if (filter === "elaborate" && meal.quick) return false;
      if (needle && !meal.name.toLocaleLowerCase(LANG).includes(needle)) return false;
      if (hideBlocked && !this._mealStatus(meal, kid).selectable) return false;
      return true;
    });
    const byName = (a, b) => a.name.localeCompare(b.name, LANG);
    if (sort === "az") {
      list.sort(byName);
    } else if (sort === "long") {
      const key = (d) => d.last_cooked ?? "0000-00-00";
      list.sort((a, b) => key(a).localeCompare(key(b)) || byName(a, b));
    } else if (sort === "duration") {
      // Kürzeste zuerst; Gerichte ohne lesbare Dauer am Ende.
      const minutes = (d) => (d.minutes > 0 ? d.minutes : Infinity);
      list.sort((a, b) => minutes(a) - minutes(b) || byName(a, b));
    } else {
      // Beliebt: eigene Wünsche, dann die der Familie, bei Gleichstand länger nicht gegessen.
      const family = this._data.family_popular;
      const key = (d) => d.last_cooked ?? "0000-00-00";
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
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><div id="main"></div>${dialogTag("pick")}${dialogTag("recipe")}${dialogTag("ask")}`;
    this._main = this.shadowRoot.getElementById("main");
    // ha-dialog schließt sich per X, Escape oder Klick daneben selbst, lässt „open“ aber
    // stehen; wie in Home Assistant setzt der Besitzer es zurück, sonst öffnet er nie wieder.
    this.shadowRoot.querySelectorAll("ha-dialog").forEach((d) =>
      d.addEventListener("closed", (ev) => {
        if (ev.target === d) d.open = false;
      }),
    );
    const pick = this.shadowRoot.getElementById("pick");
    pick.innerHTML = `<div id="pickbody"></div>`;
    pick.addEventListener("click", (ev) => {
      if (ev.target === pick && !isHaDialog(pick)) pick.close();
      else this._onClick(ev);
    });
    const onPickClosed = (ev) => {
      if (ev.target !== pick) return;
      this._pending = null;
      this._selected = null;
      this._move = null;
      this.shadowRoot.getElementById("pickbody").innerHTML = "";
      pick.querySelectorAll(":scope > [slot]").forEach((el) => el.remove());
      this.shadowRoot.querySelectorAll(".tile.selected").forEach((tile) => tile.classList.remove("selected"));
    };
    pick.addEventListener(isHaDialog(pick) ? "closed" : "close", onPickClosed);
    const ask = this.shadowRoot.getElementById("ask");
    ask.addEventListener("click", (ev) => {
      const answer = ev.target.closest("[data-answer]");
      if (answer) this._answer(answer.dataset.answer === "yes");
    });
    ask.addEventListener(isHaDialog(ask) ? "closed" : "close", (ev) => {
      if (ev.target === ask) this._answer(false);
    });
    const dialog = this.shadowRoot.getElementById("recipe");
    dialog.addEventListener("click", (ev) => {
      if ((ev.target === dialog && !isHaDialog(dialog)) || ev.target.closest("[data-close]")) closeDialog(dialog);
    });
    dialog.addEventListener(isHaDialog(dialog) ? "closed" : "close", (ev) => {
      if (ev.target !== dialog) return;
      dialog.innerHTML = "";
    });
  }

  _render() {
    this._ensureFrame();
    if (!this._data) {
      this._main.innerHTML = `<ha-card><div class="msg">${
        this._error ? esc(t("unreachable", { error: this._error })) : esc(t("loading"))
      }</div></ha-card>`;
      return;
    }
    this._indexData();
    const title = this._config.title ?? "";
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
    hydrateSelects(this._main);
    this._hydrateImages(this._main);
    this._observeSentinel();
    if (this._isPlanMode) this._placeStrip();
  }

  _placeStrip() {
    const strip = this._main.querySelector(".days");
    if (!strip) return;
    // Nach dem Wechsel Früher/Heute an den passenden Rand, sonst den alten Stand halten.
    if (this._stripJump) {
      const toEnd = this._stripJump === "end";
      const place = () => {
        strip.scrollLeft = toEnd ? strip.scrollWidth : 0;
        this._stripScroll = strip.scrollLeft;
      };
      place();
      requestAnimationFrame(place);
      this._stripJump = undefined;
    } else if (this._stripScroll !== undefined) {
      strip.scrollLeft = this._stripScroll;
    }
  }

  _renderPart(id, html) {
    const el = this.shadowRoot.getElementById(id);
    if (!el) return this._render();
    el.innerHTML = html;
    this._hydrateImages(el);
    if (id === "grid") this._observeSentinel();
  }

  _overviewHtml() {
    // Ändern nur für Erwachsene und nur, wenn die Karte nicht auf „read_only“ steht.
    const adult = !this._isKidsMode && this._data.me.role === "adult" && this._config.view !== "read_only";
    const pastDays = this._data.past ?? [];
    // „Früher“ ersetzt die Ansicht: ebenso viele Tage bis gestern wie sonst ab heute.
    const shown = this._shownDays;
    // Mit show_past: false gibt es keinen Blick zurück, die Leiste beginnt immer mit heute.
    const pastShown = this._config.show_past === false ? [] : pastDays.slice(-shown.length);
    const showPast = this._showPast && pastShown.length > 0;
    const days = (showPast ? pastShown : shown)
      .map((day) => {
        const past = day.date < this._data.today;
        const meal = day.meal ? this._meal(day.meal) : null;
        const label = day.date === this._data.today ? t("today") : shortDay(day.date);
        let body;
        if (day.name) {
          const sideText = this._sideNames(day.sides) || day.side_names;
          const side = sideText ? ` ${esc(t("withSides", { sides: sideText }))}` : "";
          // Erwachsene: Knöpfe rechts unten auf dem Bild, wie das „i“ im Bildraster.
          const actions = adult
            ? `<div class="dayactions overlay">${haIconButton("iconbtn", `data-action="move" data-day="${day.date}"`, "mdi:calendar-arrow-right", t("move"))}${past ? "" : `${haIconButton("iconbtn", `data-action="strike" data-day="${day.date}"`, "mdi:delete-outline", t("strike"))}`}</div>`
            : "";
          body = `<div class="daymeal"><div class="imgwrap">${this._img(meal?.image, day.name, "dayimg")}${this._timeBadge(meal)}${actions}</div><div class="dayname">${esc(day.name)}${side}</div></div>`;
        } else if (past) {
          body = `<div class="dayempty">–</div>`;
        } else if (day.away) {
          body = `<div class="dayempty">${t("away")}</div>`;
        } else {
          body = `<div class="dayempty">${t("openDay")}</div>`;
        }
        const hints = (day.wish_days ?? [])
          .map((h) => {
            const kid = this._data.kids.find((k) => k.person === h.person);
            const name = this._meal(h.meal)?.name ?? "";
            return kid ? `<span class="hint-item" title="${esc(t("wishesFor", { name: kid.name, meal: name }))}">${this._avatar(kid, "badge")}<span>${esc(name)}</span></span>` : "";
          })
          .join("");
        const hintHtml = hints ? `<div class="dayhints" title="${t("wishDayHint")}">${hints}</div>` : "";
        const active = this._dayHasAction(day) ? " clickable" : "";
        return `<div class="day${day.date === this._data.today ? " today" : ""}${past ? " past" : ""}${active}" data-day-tile="${day.date}"${active ? ` role="button" tabindex="0"` : ""}><div class="daylabel">${label}</div>${body}${hintHtml}</div>`;
      })
      .join("");
    // Ohne Tag: nur „Geplante Gerichte“, die Erwachsene übernommen haben.
    const entryRow = (title, entries, icons) =>
      entries.length
        ? `<div class="sub">${title}</div><div class="grid plannedgrid">${entries
            .map((e) => {
              const tile = this._miniTile(e.meal, this._entrySides(e), "", true);
              if (!adult) {
                return this._meal(e.meal)?.recipe
                  ? `<button class="tilebtn" data-action="recipe" data-meal="${esc(e.meal)}" title="${t("viewRecipe")}">${tile}</button>`
                  : tile;
              }
              const buttons = icons
                .map(([action, icon, label]) => haIconButton("iconbtn", `data-action="${action}" data-uid="${esc(e.uid)}"`, icon, label))
                .join("");
              return `<div class="planned"><button class="tilebtn" data-action="assign" data-uid="${esc(e.uid)}" title="${t("assignDay")}">${tile}</button><div class="dayactions overlay">${buttons}</div></div>`;
            })
            .join("")}</div>`
        : "";
    const plannedRow =
      entryRow(
        t("plannedMeals"),
        this._data.window,
        [
          ["cook-entry", "mdi:pot-steam-outline", t("cookedToday")],
          ["remove-entry", "mdi:delete-outline", t("remove")],
        ],
      );
    // Vergangene Tage nur auf Wunsch: ein schmaler Knopf links („Früher“) bzw. in der
    // Vergangenheit rechts nach den Tagen („Heute“).
    if (showPast) {
      const back = `<button class="pasttoggle" data-action="past" title="${t("hidePast")}" aria-label="${t("hidePast")}"><ha-icon icon="mdi:chevron-right"></ha-icon><span>${t("fromToday")}</span></button>`;
      return `<div class="days pastview" style="grid-template-columns: repeat(${pastShown.length}, var(--daycol)) 44px">${days}${back}</div>${plannedRow}`;
    }
    const toggle = pastShown.length
      ? `<button class="pasttoggle" data-action="past" title="${t("showPast", { n: pastShown.length })}" aria-label="${t("showPast", { n: pastShown.length })}"><ha-icon icon="mdi:chevron-left"></ha-icon><span>${t("earlier")}</span></button>`
      : "";
    return `<div class="days${toggle ? " withpast" : ""}">${toggle}${days}</div>${plannedRow}`;
  }

  // Beilage eines Eintrags ohne Tag: die festgelegte, sonst die zuerst gewünschte.
  _entrySides(entry) {
    return [...(entry.sides ?? [])];
  }

  // „Pommes und Reis“; unbekannte Beilagen fallen weg.
  _sideNames(sideIds) {
    return joinNames((sideIds ?? []).map((id) => this._side(id)?.name).filter(Boolean));
  }

  _miniTile(mealId, sideIds = [], extra = "", withTime = false) {
    const meal = this._meal(mealId);
    const sides = this._sideNames(sideIds);
    const name = meal?.name ?? t("unknownMeal");
    const img = this._img(meal?.image, name, "miniimg");
    const pic = withTime ? `<div class="imgwrap">${img}${this._timeBadge(meal)}</div>` : img;
    return `<div class="mini">${pic}<div class="mininame">${esc(name)}${
      sides ? ` <span class="muted">${esc(t("withSides", { sides }))}</span>` : ""
    }</div>${extra}</div>`;
  }

  // Dauer oben rechts auf dem Bild.
  _timeBadge(meal) {
    return meal?.minutes ? `<span class="time">${esc(minutesText(meal.minutes))}</span>` : "";
  }

  // Kinder

  _kidsHtml() {
    const kid = this._kid;
    const me = this._data.me;
    const people =
      me.role === "kid"
        ? ""
        : `<div class="people">${this._data.kids
            .map(
              (k) =>
                `<button class="person ${k.person === this._person ? "active" : ""}" data-action="person" data-person="${esc(k.person)}">${this._avatar(k, "avatar big")}<span>${esc(k.name)}</span></button>`,
            )
            .join("")}</div>`;
    // Zähler grau rechts neben den Personen; darunter die offenen Wünsche aller Kinder.
    const fair = kid && kid.wished_recent
      ? ` · ${esc(t("fairLine", { f: kid.fulfilled_recent, w: kid.wished_recent, days: this._data.limits.fair_days }))}`
      : "";
    const picker = `<section class="kidhead">${people}${kid ? `<div class="counter">${esc(this._counterText(kid))}${fair}</div>` : ""}</section>`;
    if (!kid) {
      return `${picker}<div class="msg">${this._data.kids.length ? t("whoWishes") : t("noKids")}</div>`;
    }
    return `${picker}
      <section id="allwishes">${this._allWishesHtml(kid)}</section>
      <section id="suggestions">${this._suggestionsHtml(kid)}</section>
      ${this._controlsHtml()}
      <section id="grid" class="grid">${this._gridHtml()}</section>`;
  }

  _counterText(kid) {
    // Ohne eigene Wünsche gibt es nichts zu tauschen: dann füllt Geplantes die Liste.
    if (kid.free === 0 && !kid.wishes.length) return t("noneFree");
    return kid.free === 0
      ? t("listFull")
      : t("wishesLeft", { n: kid.free, quick: kid.easy_free ?? kid.free, elaborate: kid.elaborate_free });
  }

  // Offene Wünsche aller Kinder, je Gericht und Beilage einmal; darunter alle, die es sich wünschen.
  // Wer am längsten wartet, steht vorne, in der Gruppe wie zwischen den Gruppen.
  _wishGroups() {
    const groups = new Map();
    for (const k of this._data.kids) {
      for (const wish of k.wishes) {
        const sides = wish.sides ?? [];
        const key = `${wish.meal}|${[...sides].sort().join(",")}`;
        if (!groups.has(key)) groups.set(key, { meal: wish.meal, sides: sides, entries: [] });
        groups.get(key).entries.push({ k, wish });
      }
    }
    const waited = (e) => e.wish.waiting_days ?? 0;
    const longest = (g) => Math.max(...g.entries.map(waited));
    for (const g of groups.values()) g.entries.sort((a, b) => waited(b) - waited(a));
    return [...groups.values()].sort((a, b) => longest(b) - longest(a));
  }

  _whoHtml(entries) {
    return entries
      .map(({ k, wish }) => {
        const day = wish.wish_day ? ` <span class="wishday" title="${t("wishDay")}">${esc(shortDay(wish.wish_day))}</span>` : "";
        const n = wish.waiting_days;
        const waiting = n == null ? "" : ` <span class="waiting" title="${esc(t("waitingTitle", { n }))}"><ha-icon icon="mdi:timer-sand"></ha-icon>${esc(t("waiting", { n }))}</span>`;
        return `<div class="who">${this._avatar(k, "badge")}<span class="nowrap">${esc(k.name)}</span>${waiting}${day}</div>`;
      })
      .join("");
  }

  // Eigene Wünsche per Tipp zurücknehmen, die der anderen per Tipp mitwünschen.
  _allWishesHtml(kid) {
    const groups = this._wishGroups();
    if (!groups.length) return "";
    const tiles = groups
      .map((g) => {
        const inner = this._miniTile(g.meal, g.sides, this._whoHtml(g.entries));
        if (g.entries.some(({ k }) => k.person === kid.person)) {
          return `<button class="tilebtn" data-action="meal" data-meal="${esc(g.meal)}" title="${t("takeBack")}">${inner}</button>`;
        }
        // Hat das Kind das Gericht selbst schon gewünscht, würde ein Tipp den eigenen Wunsch zurücknehmen.
        if (kid.wishes.some((w) => w.meal === g.meal)) return inner;
        // In Mealie gelöscht: mitwünschen geht nicht.
        if (!this._meal(g.meal)) return inner;
        return `<button class="tilebtn" data-action="meal" data-meal="${esc(g.meal)}" title="${t("wishToo")}">${inner}</button>`;
      })
      .join("");
    return `<div class="sub">${t("openWishes")}</div><div class="row">${tiles}</div>`;
  }

  _suggestionsHtml(kid) {
    const top = this._data.meals
      .filter((d) => {
        if (!(kid.popular[d.id] > 0)) return false;
        const status = this._mealStatus(d, kid);
        return status.selectable && !status.own;
      })
      .sort((a, b) => kid.popular[b.id] - kid.popular[a.id] || a.name.localeCompare(b.name, LANG))
      .slice(0, 8);
    if (!top.length) return "";
    return `<div class="sub">${t("favourites")}</div><div class="row">${top
      .map((d) => this._tileHtml(d, t("timesWished", { n: kid.popular[d.id] })))
      .join("")}</div>`;
  }

  _pendingHtml() {
    const pending = this._pending;
    if (!pending) return "";
    const meal = this._meal(pending.meal);
    const kid = this._kid;
    const title = `<div class="paneltitle">${esc(meal.name)} ${this._recipeButton(meal)}</div>`;
    // Wer wünscht, steht dort, wo man tippt: Profilbild und Name im Knopf bzw. in der Frage,
    // damit niemand aus Versehen für ein anderes Kind wünscht.
    const avatar = `<span slot="start" class="btnavatar">${this._avatar(kid, "badge")}</span>`;
    if (pending.swap) {
      const open = kid.wishes;
      return `<div class="panel">${title}<div class="sub wisher">${this._avatar(kid, "badge")}<span>${esc(t("swapTitle", { name: kid.name }))}</span></div>
        <div class="row">${open
          .map(
            (w) =>
              `<button class="tilebtn" data-action="swap" data-uid="${esc(w.uid)}">${this._miniTile(w.meal, w.sides)}</button>`,
          )
          .join("")}</div>
        <div class="actions">${haButton("secondary", `data-action="cancel"`, t("cancel"))}</div></div>`;
    }
    const chosen = pending.sides ?? [];
    const sideButtons = meal.sides
      .map((id) => this._side(id))
      .filter(Boolean)
      .map(
        (side) =>
          `<button class="sidetile ${chosen.includes(side.id) ? "active" : ""}" data-action="side" data-side="${esc(side.id)}" aria-pressed="${chosen.includes(side.id)}">${this._img(side.image, side.name, "sideimg")}<span>${esc(side.name)}</span></button>`,
      )
      .join("");
    const sides = sideButtons
      ? `<div class="sub">${t("whichSides")}</div><div class="row">${sideButtons}<button class="sidetile ${chosen.length ? "" : "active"}" data-action="side" data-side=""><div class="noimg sideimg">?</div><span>${t("any")}</span></button></div>`
      : "";
    // Wunschtag: jeder Tag höchstens einmal je Kind; ein ersetzter Wunsch gibt seinen Tag frei.
    const used = new Map(
      kid.wishes.filter((w) => w.wish_day && w.uid !== pending.replace).map((w) => [w.wish_day, w]),
    );
    const dayChips = this._windowDays
      .map((day) => {
        const taken = used.get(day.date);
        const label = day.date === this._data.today ? t("today") : shortDay(day.date);
        const title = taken ? t("alreadyTaken", { name: this._meal(taken.meal)?.name ?? "" }) : "";
        return haChip(pending.day === day.date, taken, `data-action="wish-day" data-day="${day.date}"`, `${label}${taken ? " ✓" : ""}`, title);
      })
      .join("");
    return `<div class="panel">${title}
      ${sides}
      <div class="sub">${t("forDay")}</div>
      <div class="chips">${haChip(!pending.day, false, `data-action="wish-day" data-day=""`, t("any"))}${dayChips}</div>
      <div class="actions">${haButton("primary", `data-action="confirm-wish"`, `${avatar}${esc(t("wishAs", { name: kid.name }))}`)}${haButton("secondary", `data-action="cancel"`, t("cancel"))}</div></div>`;
  }

  _controlsHtml() {
    const { tab, search, filter, sort, hideBlocked } = this._ui;
    const tabs = ["", ...this._data.categories]
      .map(
        (c) =>
          customElements.get("ha-label")
            ? `<ha-label dense role="button" tabindex="0" class="tab ${c === tab ? "active" : ""}" data-action="tab" data-tab="${esc(c)}">${esc(c || t("all"))}</ha-label>`
            : `<button class="tab ${c === tab ? "active" : ""}" data-action="tab" data-tab="${esc(c)}">${esc(c || t("all"))}</button>`,
      )
      .join("");
    return `<section class="controls">
      <div class="tabs">${tabs}</div>
      <div class="filters">
        ${
          customElements.get("ha-input")
            ? `<ha-input id="search" class="hasearch" appearance="material" with-clear placeholder="${t("searchMeal")}" data-value="${esc(search)}"></ha-input>`
            : `<input id="search" type="search" placeholder="${t("searchMeal")}" value="${esc(search)}">`
        }
        ${haSelect("filter", [{ value: "all", label: t("all") }, { value: "easy", label: t("easy") }, { value: "elaborate", label: t("elaborate") }], filter)}
        ${haSelect("sort", [{ value: "popular", label: t("popular") }, { value: "az", label: "A–Z" }, { value: "long", label: t("notEatenLong") }, { value: "duration", label: t("byDuration") }], sort)}
        ${
          customElements.get("ha-checkbox")
            ? `<ha-checkbox id="hide" ${hideBlocked ? "checked" : ""}>${t("hideUnavailable")}</ha-checkbox>`
            : `<label class="check"><input id="hide" type="checkbox" ${hideBlocked ? "checked" : ""}> ${t("hideUnavailable")}</label>`
        }
      </div></section>`;
  }

  _gridHtml() {
    const list = this._filteredMeals();
    if (!list.length) return `<div class="msg">${t("noMatch")}</div>`;
    // Immer ganze Reihen zeigen, mindestens eine.
    const cols = this._gridColumns();
    const shown = list.slice(0, Math.max(cols, Math.ceil(this._ui.shown / cols) * cols));
    const more = list.length > shown.length ? `<div id="sentinel" class="sentinel">${t("loadMore")}</div>` : "";
    return shown.map((d) => this._tileHtml(d)).join("") + more;
  }

  _tileHtml(meal, note = "") {
    const kid = this._isKidsMode ? this._kid : null;
    const status = this._mealStatus(meal, kid);
    const selected = !this._isKidsMode && this._selected?.meal === meal.id;
    const classes = ["tile"];
    if (!status.selectable) classes.push("dim");
    if (status.own) classes.push("own");
    if (selected) classes.push("selected");
    const badges = status.wishedBy.map(({ kid: k }) => this._avatar(k, "badge")).join("");
    // Nur einfache, schnelle Gerichte bekommen ein Symbol: den Hasen.
    const easy = meal.quick ? `<span class="flag kind" title="${t("easyFlagTitle")}" aria-label="${t("easyFlagTitle")}"><ha-icon icon="mdi:rabbit"></ha-icon></span>` : "";
    const info = this._infoBadge(meal);
    const time = this._timeBadge(meal);
    const reason = status.reason
      ? `<div class="reason">${esc(status.reason)}</div>`
      : status.own?.wish_day
        ? `<div class="reason">${esc(t("wishDayOn", { day: shortDay(status.own.wish_day) }))}</div>`
        : "";
    const noteHtml = note ? `<div class="note">${esc(note)}</div>` : "";
    return `<button class="${classes.join(" ")}" data-action="meal" data-meal="${esc(meal.id)}">
      <div class="imgwrap">${this._img(meal.image, meal.name, "tileimg")}<div class="badges">${badges}</div>${easy}${info}${time}</div>
      <div class="tilename">${esc(meal.name)}</div>${reason}${noteHtml}</button>`;
  }

  // Erwachsene

  _adultsHtml() {
    const adult = this._data.me.role === "adult";
    // Geplantes und Wünsche vor dem Bildraster: Das Raster lädt beim Scrollen nach und
    // würde bei 100 Gerichten alles darunter weit nach unten schieben.
    return `
      <section id="wishes">${this._openWishesHtml(adult)}</section>
      ${adult ? `<div class="sub gridtitle">${t("moreMeals")}</div>` : `<div class="msg">${t("adultsOnly")}</div>`}
      ${this._controlsHtml()}
      <section id="grid" class="grid">${this._gridHtml()}</section>`;
  }

  _selectionHtml() {
    const sel = this._selected;
    if (!sel) return "";
    const meal = this._meal(sel.meal);
    if (!meal) return "";
    const sides = meal.sides
      .map((id) => this._side(id))
      .filter(Boolean)
      .map(
        (side) =>
          `<button class="sidetile ${sel.sides.includes(side.id) ? "active" : ""}" data-action="adult-side" data-side="${esc(side.id)}" aria-pressed="${sel.sides.includes(side.id)}">${this._img(side.image, side.name, "sideimg")}<span>${esc(side.name)}</span></button>`,
      )
      .join("");
    const sideRow = sides
      ? `<div class="row">${sides}<button class="sidetile ${sel.sides.length ? "" : "active"}" data-action="adult-side" data-side=""><div class="noimg sideimg">–</div><span>${t("none")}</span></button></div>`
      : "";
    return `<div class="panel selection">
      ${this._img(meal.image_large, meal.name, "bigimg")}
      <div class="selbody">
        <div class="paneltitle">${esc(meal.name)} ${this._recipeButton(meal)}</div>
        ${sideRow}
        ${this._dayChoiceHtml(sel.to, { open: true, cooked: sel.fromWish })}
        <div class="actions">
          ${this._confirmButton(sel.to, "plan")}
          ${haButton("secondary", `data-action="unselect"`, t("cancel"))}
        </div>
      </div></div>`;
  }

  // Je Kind „erfüllt/gewünscht“ im Zeitraum; wer offene Wünsche hat und am seltensten dran
  // war, ist hervorgehoben, bei Gleichstand wer am längsten wartet.
  _fairHtml() {
    const kids = this._data.kids.filter((k) => k.wished_recent > 0);
    if (!kids.length) return "";
    const days = this._data.limits.fair_days;
    const waited = (k) => Math.max(0, ...k.wishes.map((w) => w.waiting_days ?? 0));
    const waiting = kids.filter((k) => k.wishes.length);
    const fewest = Math.min(...waiting.map((k) => k.fulfilled_recent));
    const longest = Math.max(0, ...waiting.filter((k) => k.fulfilled_recent === fewest).map(waited));
    const isTurn = (k) => k.wishes.length > 0 && k.fulfilled_recent === fewest && waited(k) === longest;
    const chips = kids
      .map((k) => {
        const turn = isTurn(k);
        const title = t("fairTitle", { name: k.name, f: k.fulfilled_recent, w: k.wished_recent, days }) + (turn ? ` · ${t("fairTurn")}` : "");
        return `<span class="fair ${turn ? "turn" : ""}" title="${esc(title)}">${this._avatar(k, "badge")}${esc(t("fairShort", { f: k.fulfilled_recent, w: k.wished_recent }))}</span>`;
      })
      .join("");
    return `<span class="fairs">${chips}<span class="muted fairdays">${esc(t("fairDays", { days }))}</span></span>`;
  }

  _openWishesHtml(adult) {
    const groups = this._wishGroups();
    const head = `<div class="sub fairhead"><span>${t("openWishes")}</span>${this._fairHtml()}</div>`;
    if (!groups.length) return `${head}<div class="muted">${t("noOpenWishes")}</div>`;
    const tiles = groups
      .map((g) => {
        const inner = this._miniTile(g.meal, g.sides, this._whoHtml(g.entries));
        // Der erste Wunschtag dient als Vorschlag für das Datum.
        const day = g.entries.find(({ wish }) => wish.wish_day)?.wish.wish_day ?? "";
        return adult
          ? `<button class="tilebtn" data-action="take-wish" data-meal="${esc(g.meal)}" data-sides="${esc(g.sides.join(","))}" data-day="${esc(day)}">${inner}</button>`
          : inner;
      })
      .join("");
    return `${head}<div class="row wrap">${tiles}</div>`;
  }

  // --- Bedienung -----------------------------------------------------------------

  _bind() {
    const root = this.shadowRoot;
    const card = root.querySelector("ha-card");
    card.addEventListener("click", (ev) => this._onClick(ev));
    // Kategorie-Badges (ha-label) sind keine echten Knöpfe: Enter und Leertaste nachreichen.
    card.addEventListener("keydown", (ev) => {
      if ((ev.key === "Enter" || ev.key === " ") && ev.target.localName === "ha-label") {
        ev.preventDefault();
        ev.target.click();
      }
    });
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
      const choose = (value) => {
        this._ui[key] = value;
        this._ui.shown = CHUNK;
        if (el.localName === "ha-select") el.value = value;
        this._renderPart("grid", this._gridHtml());
      };
      el?.addEventListener("change", () => choose(el.value));
      el?.addEventListener("selected", (ev) => choose(ev.detail.value));
    }
    const hide = root.getElementById("hide");
    hide?.addEventListener("change", () => {
      this._ui.hideBlocked = hide.checked;
      this._ui.shown = CHUNK;
      this._renderPart("grid", this._gridHtml());
    });
  }

  _gridColumns() {
    const grid = this.shadowRoot?.getElementById("grid");
    const template = grid ? getComputedStyle(grid).gridTemplateColumns : "";
    return Math.max(1, template && template !== "none" ? template.split(" ").length : 1);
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
    if (!el || el.disabled || el.getAttribute("aria-disabled") === "true") return;
    const { action } = el.dataset;
    switch (action) {
      case "recipe":
        this._openRecipe(el.dataset.meal);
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
      case "meal":
        this._isKidsMode ? this._kidPick(el.dataset.meal) : this._adultPick(el.dataset.meal, []);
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
        this._wish(this._pending.meal, this._pending.sides ?? [], this._pending.replace ?? null, this._pending.day ?? null);
        break;
      case "swap": {
        const meal = this._meal(this._pending.meal);
        this._pending = { meal: meal.id, sides: [...(this._kid.preferred_sides[meal.id] ?? [])], day: null, replace: el.dataset.uid };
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
        // Rezept in Mealie gelöscht: übernehmen geht nicht mehr, nur entfernen.
        if (!this._meal(el.dataset.meal)) {
          this._removeLostWishes(el.dataset.meal);
          break;
        }
        // Der Wunschtag ist nur ein Vorschlag für das Datum; ihr könnt ihn ändern oder leeren.
        this._adultPick(el.dataset.meal, splitSides(el.dataset.sides), el.dataset.day || null, true);
        break;
      case "unselect":
        this._closePick();
        break;
      case "other-date":
        this._openOtherDate();
        break;
      case "confirm-day":
        this._confirmDay();
        break;
      case "move":
        this._move = { from: el.dataset.day, to: null };
        this._showPick(this._moveHtml());
        break;
      case "move-to":
        this._chooseDay(el.dataset.day);
        break;
      case "assign":
        // Geplantes Gericht ohne Tag einem Tag zuordnen.
        this._move = { entry: el.dataset.uid, to: null };
        this._showPick(this._moveHtml());
        break;
      case "past":
        this._showPast = !this._showPast;
        // Vergangenheit: ganz nach rechts bis gestern; zurück: wieder ab heute.
        this._stripJump = this._showPast ? "end" : "start";
        this._render();
        break;
      case "strike":
        this._ask(t("strikeConfirm", { day: shortDay(el.dataset.day) }), t("remove"), true).then((yes) => {
          if (yes) this._run(t("struck"), () => this._hass.callService(DOMAIN, "clear_day", { date: el.dataset.day }));
        });
        break;
      case "cook-entry": {
        const name = this._meal(this._data.window.find((x) => x.uid === el.dataset.uid)?.meal)?.name ?? t("meal");
        const uid = el.dataset.uid;
        this._ask(t("cookedConfirm", { name }), t("yes")).then((yes) => {
          if (!yes) return;
          this._run(t("cookDone"), () =>
            this._hass.callService("todo", "update_item", { item: uid, status: "completed" }, { entity_id: this._windowEntity() }),
          );
        });
        break;
      }
      case "remove-entry": {
        const name = this._meal(this._data.window.find((x) => x.uid === el.dataset.uid)?.meal)?.name ?? t("meal");
        const uid = el.dataset.uid;
        this._ask(t("removeConfirm", { name }), t("remove"), true).then((yes) => {
          if (!yes) return;
          this._run(t("removed"), () =>
            this._hass.callService("todo", "remove_item", { item: uid }, { entity_id: this._windowEntity() }),
          );
        });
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
    return !this._config.tap_action && Boolean(day.meal && this._meal(day.meal)?.recipe);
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
      const iso = tile.dataset.dayTile;
      if (!this._config.double_tap_action) {
        this._dayAction("tap", iso);
        return;
      }
      if (lastTap && lastTap.date === iso) {
        clearTimeout(lastTap.timer);
        lastTap = null;
        this._dayAction("double_tap", iso);
        return;
      }
      clearTimeout(lastTap?.timer);
      lastTap = { date: iso, timer: setTimeout(() => ((lastTap = null), this._dayAction("tap", iso)), DOUBLE_TAP_MS) };
    });
    card.addEventListener("keydown", (ev) => {
      const tile = tileOf(ev);
      if (tile && (ev.key === "Enter" || ev.key === " ")) {
        ev.preventDefault();
        this._dayAction("tap", tile.dataset.dayTile);
      }
    });
  }

  _dayAction(kind, iso) {
    const day = this._findDay(iso);
    if (!day) return;
    const action = this._config[`${kind}_action`];
    if (!action) {
      if (kind === "tap" && day.meal && this._meal(day.meal)) this._openRecipe(day.meal);
      return;
    }
    if (action.action === "none") return;
    const vars = {
      date: day.date,
      recipe_id: day.meal,
      meal: day.name,
      side_ids: (day.sides ?? []).join(",") || null,
      sides: day.side_names,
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
    const entry = move.entry ? this._data.window.find((e) => e.uid === move.entry) : null;
    if (move.entry && !entry) return "";
    const from = entry ? null : this._findDay(move.from);
    const mealId = entry ? entry.meal : from?.meal;
    const meal = mealId ? this._meal(mealId) : null;
    const name = from?.name ?? meal?.name ?? t("meal");
    const sideName = entry ? this._sideNames(this._entrySides(entry)) : this._sideNames(from?.sides) || from?.side_names;
    const side = sideName ? ` ${t("withSides", { sides: sideName })}` : "";
    const since = entry ? t("sinceOpen") : from ? (from.date === this._data.today ? t("todayLower") : shortDay(from.date)) : "";
    return `<div class="panel">
      <div class="paneltitle">${esc(t(entry ? "assignTitle" : "moveTitle", { meal: name + side }))}</div>
      <div class="muted">${esc(t("soFar", { since }))}</div>
      ${meal ? `<div class="moveimg">${this._img(meal.image, name, "bigimg")}${this._recipeButton(meal)}</div>` : ""}
      ${this._dayChoiceHtml(move.to, { exclude: move.from, open: !entry, cooked: Boolean(entry) })}
      <div class="actions">
        ${this._confirmButton(move.to, entry ? "plan" : "move", move.from)}
        ${haButton("secondary", `data-action="cancel"`, t("cancel"))}
      </div></div>`;
  }

  // Auswahl und Bestätigung im Popup; Schließen verwirft die Auswahl.
  _showPick(html) {
    const dialog = this.shadowRoot.getElementById("pick");
    const body = this.shadowRoot.getElementById("pickbody");
    if (!dialog || !html) return;
    const place = () => {
      // Rezept-Symbol links in die Fußleiste, gegenüber den Knöpfen: braucht keine eigene Zeile.
      const recipe = body.querySelector(".reclink");
      const actions = body.querySelector(".actions");
      if (recipe && actions) actions.prepend(recipe);
    };
    if (isHaDialog(dialog)) {
      body.innerHTML = html;
      place();
      slotInto(dialog, body, ".paneltitle", "headerTitle");
      slotInto(dialog, body, ".actions", "footer");
    } else {
      body.innerHTML = `${haIconButton("close pickclose", `data-action="cancel"`, "mdi:close", t("close"))}${html}`;
      place();
    }
    this._hydrateImages(dialog);
    // Kalender für „Anderes Datum“ schon vorladen, damit er beim Tippen sofort da ist.
    loadDateInput(this._hass);
    openDialog(dialog);
  }

  // Tagesauswahl in allen Popups: freie Tage als Chips, „Anderes Datum“ öffnet den
  // Kalender, darunter „ohne Tag“ und „Gab es schon“.
  // to: null = nichts gewählt, "" = ohne Tag, "cooked" = gab es schon, sonst das Datum.
  _dayChoiceHtml(to, { exclude = null, open = false, cooked = false } = {}) {
    const days = this._data.days.filter((d) => d.date !== exclude);
    const chips = days
      .map((d) => {
        const label = d.date === this._data.today ? t("today") : shortDay(d.date);
        const title = d.name ? t("alreadyTaken", { name: d.name }) : d.away ? t("youAreAway") : "";
        return haChip(to === d.date, Boolean(d.name), `data-action="move-to" data-day="${d.date}"`, `${label}${d.away && !d.name ? " ✈" : ""}`, title);
      })
      .join("");
    const isDate = Boolean(to) && to !== "cooked";
    const other = isDate && !days.some((d) => d.date === to);
    const otherChip = haChip(other, false, `data-action="other-date"`, `<ha-icon slot="icon" icon="mdi:calendar"></ha-icon>${other ? shortDay(to) : t("otherDate")}`);
    const noDay = [
      open ? haChip(to === "", false, `data-action="move-to" data-day=""`, t("openChip")) : "",
      cooked ? haChip(to === "cooked", false, `data-action="move-to" data-day="cooked"`, t("cookedChip")) : "",
    ].join("");
    const taken = other ? this._takenBy(to, exclude) : null;
    const note = taken
      ? t("alreadyTaken", { name: taken })
      : isDate && to < this._data.today
        ? t("pastNote")
        : to === "cooked"
          ? t("cookedNote")
          : "";
    return `
      <div class="sub">${t("freeDay")}</div>
      <div class="chips">${chips}${otherChip}</div>
      ${noDay ? `<div class="sub">${t("orNoDay")}</div><div class="chips">${noDay}</div>` : ""}
      ${note ? `<div class="muted">${esc(note)}</div>` : ""}`;
  }

  // Gericht an einem Tag, auch weiter zurück als die Chips reichen (sofern bekannt).
  _takenBy(iso, exclude) {
    if (iso === exclude) return null;
    return this._findDay(iso)?.name ?? null;
  }

  // Hauptknopf: sagt, was passiert. kind: "plan" (Gericht einplanen) oder "move".
  _confirmButton(to, kind, from = null) {
    const isDate = Boolean(to) && to !== "cooked";
    let label;
    if (to === null) label = t("chooseDay");
    else if (to === "cooked") label = t("markCooked");
    else if (to === "") label = kind === "move" ? `${t("moveButton")} ${t("targetOpen")}` : t("planOpen");
    else if (kind === "move") label = `${t("moveButton")} ${t("targetTo", { day: shortDay(to) })}`;
    else if (to < this._data.today) label = t("cookedOn", { day: shortDay(to) });
    else if (to === this._data.today) label = t("planToday");
    else label = t("planFor", { day: shortDay(to) });
    const blocked = to === null || this._busy || (isDate && (to === from || Boolean(this._takenBy(to, from))));
    return haButton("primary", `data-action="confirm-day" ${blocked ? "disabled" : ""}`, esc(label));
  }

  _chooseDay(to) {
    if (this._move) {
      this._move.to = to;
      this._showPick(this._moveHtml());
    } else if (this._selected) {
      this._selected.to = to;
      this._showPick(this._selectionHtml());
    }
  }

  // „Anderes Datum“: ein verstecktes Datumsfeld von Home Assistant, dessen Eingabe ein
  // simulierter Klick öffnet; so erscheint direkt der Kalender. Home Assistant lädt
  // ha-date-input erst bei Bedarf: darauf warten; nur wenn es nicht kommt, das Datumsfeld
  // des Browsers.
  async _openOtherDate() {
    const current = this._move?.to ?? this._selected?.to;
    const value = current && current !== "cooked" ? current : "";
    const root = this.shadowRoot;
    const onValue = (iso) => {
      if (iso) this._chooseDay(iso);
    };
    if (await loadDateInput(this._hass)) {
      let el = root.getElementById("otherdate");
      if (el?.localName !== "ha-date-input") {
        el?.remove();
        el = document.createElement("ha-date-input");
        el.id = "otherdate";
        el.className = "hiddendate";
        el.addEventListener("value-changed", (ev) => onValue(ev.detail?.value));
        root.appendChild(el);
      }
      el.locale = this._hass?.locale;
      el.label = t("otherDate");
      el.value = value || undefined;
      await el.updateComplete;
      el.shadowRoot?.querySelector("ha-input")?.click();
      return;
    }
    let el = root.getElementById("otherdate");
    if (!el) {
      el = document.createElement("input");
      el.type = "date";
      el.id = "otherdate";
      el.className = "hiddendate";
      el.addEventListener("change", () => onValue(el.value));
      root.appendChild(el);
    }
    el.value = value;
    try {
      el.showPicker();
    } catch {
      el.click();
    }
  }

  _confirmDay() {
    const move = this._move;
    if (move) {
      const entry = move.entry && this._data.window.find((e) => e.uid === move.entry);
      if (entry) {
        if (move.to === "cooked") {
          this._run(t("cookedDone"), () => this._hass.callService(DOMAIN, "mark_cooked", { recipe_id: entry.meal }), () => this._closePick());
          return;
        }
        const fix = { recipe_id: entry.meal, date: move.to };
        const sides = this._entrySides(entry);
        if (sides.length) fix.side_ids = sides;
        this._run(t("fixedFor", { day: shortDay(move.to) }), () => this._hass.callService(DOMAIN, "plan_meal", fix), () => this._closePick());
        return;
      }
      const data = { date: move.from };
      if (move.to) data.new_date = move.to;
      const done = move.to ? t("movedTo", { day: shortDay(move.to) }) : t("movedOpen");
      this._run(done, () => this._hass.callService(DOMAIN, "move_meal", data), () => this._closePick());
      return;
    }
    const sel = this._selected;
    if (!sel || sel.to === null) return;
    if (sel.to === "cooked") {
      this._run(t("cookedDone"), () => this._hass.callService(DOMAIN, "mark_cooked", { recipe_id: sel.meal }), () => this._closePick());
      return;
    }
    const done = !sel.to ? t("fixedDone") : sel.to === this._data.today ? t("cookDone") : t("fixedFor", { day: shortDay(sel.to) });
    this._run(done, () => this._hass.callService(DOMAIN, "plan_meal", this._serviceData(sel.to || null)), () => this._closePick());
  }

  // Rückfrage als Dialog wie in Home Assistant; ohne ha-dialog die des Browsers.
  _ask(text, yesLabel, danger = false) {
    const dialog = this.shadowRoot.getElementById("ask");
    if (!isHaDialog(dialog)) return Promise.resolve(confirm(text));
    this._answer(false);
    dialog.withoutHeader = true;
    dialog.width = "small";
    dialog.innerHTML = `<div class="asktext">${esc(text)}</div><div class="actions" slot="footer">${haButton("secondary", `data-answer="no"`, t("cancel"))}${haButton(danger ? "danger" : "primary", `data-answer="yes"`, yesLabel)}</div>`;
    openDialog(dialog);
    return new Promise((resolve) => {
      this._asking = resolve;
    });
  }

  _answer(yes) {
    const resolve = this._asking;
    this._asking = null;
    if (!resolve) return;
    resolve(yes);
    const dialog = this.shadowRoot.getElementById("ask");
    if (dialog?.open) closeDialog(dialog);
  }

  _closePick() {
    const dialog = this.shadowRoot.getElementById("pick");
    if (dialog?.open) closeDialog(dialog);
    else {
      this._pending = null;
      this._selected = null;
    }
  }

  // „i“ unten rechts auf dem Bild öffnet das Rezept, wie bei den Kacheln im Bildraster.
  _infoBadge(meal) {
    return meal?.recipe ? `<span class="info" data-action="recipe" data-meal="${esc(meal.id)}" role="button" tabindex="0" title="${t("viewRecipe")}">i</span>` : "";
  }

  _recipeButton(meal) {
    if (!meal.recipe) return "";
    // Symbolknopf; _showPick setzt ihn links in die Fußleiste neben die Aktionsknöpfe.
    const attrs = `class="reclink" data-action="recipe" data-meal="${esc(meal.id)}"`;
    // Symbol als SVG-Pfad (mdi:information-outline): erscheint sofort, ohne Nachladen.
    return customElements.get("ha-icon-button")
      ? `<ha-icon-button ${attrs} label="${t("viewRecipe")}" path="${INFO_PATH}"></ha-icon-button>`
      : `<button ${attrs} title="${t("viewRecipe")}" aria-label="${t("viewRecipe")}"><ha-icon icon="mdi:information-outline"></ha-icon></button>`;
  }

  // Rezept-Popup: zeigt die Rezept-Karte (mealwish-recipe-card) im Dialog, unten nur der
  // Link zum Rezept in Mealie.
  _openRecipe(mealId) {
    const meal = this._meal(mealId);
    const dialog = this.shadowRoot.getElementById("recipe");
    if (!meal || !dialog) return;
    const meta = [minutesText(meal.minutes), meal.quick ? t("easyLower") : t("elaborateLower")].filter(Boolean).join(" · ");
    const subtitle = meta;
    const actions = meal.mealie
      ? haButton("secondary", `href="${esc(meal.mealie)}" target="_blank" rel="noopener"`, `${btnIcon("mdi:open-in-new")}${t("openMealie")}`)
      : "";
    const card = document.createElement(RECIPE_CARD_TAG);
    card.embedded = true;
    card.preview = meal;
    card.setConfig({ recipe_id: meal.id });
    card.hass = this._hass;
    if (isHaDialog(dialog)) {
      dialog.width = "medium";
      dialog.headerTitle = meal.name;
      dialog.headerSubtitle = subtitle;
      dialog.replaceChildren(card);
      if (actions) dialog.insertAdjacentHTML("beforeend", `<div class="ractions" slot="footer">${actions}</div>`);
    } else {
      dialog.innerHTML = `
        <div class="rhead"><div class="rtitle"><b>${esc(meal.name)}</b><div class="muted">${esc(subtitle)}</div></div>
          ${haIconButton("close", "data-close", "mdi:close", t("close"))}</div>
        <div class="rscroll"></div>
        ${actions ? `<div class="ractions">${actions}</div>` : ""}`;
      dialog.querySelector(".rscroll").append(card);
    }
    openDialog(dialog);
  }

  _windowEntity() {
    return this._data.window_list ?? "todo.planned_meals";
  }

  _serviceData(day) {
    const data = { recipe_id: this._selected.meal };
    if (this._selected.sides.length) data.side_ids = this._selected.sides;
    if (day) data.date = day;
    return data;
  }

  // fromWish: aus den offenen Wünschen übernommen; nur dann gibt es „Gab es schon“.
  _adultPick(mealId, sideIds = [], day = null, fromWish = false) {
    if (this._data.me.role !== "adult") return;
    // Der Wunschtag ist ein Vorschlag, sofern er noch frei ist; sonst ohne Tag.
    const free = this._data.days.some((d) => d.date === day && !d.name);
    this._selected = { meal: mealId, sides: [...sideIds], to: free ? day : "", fromWish };
    this._showPick(this._selectionHtml());
    this.shadowRoot.querySelectorAll(".tile").forEach((t) => t.classList.toggle("selected", t.dataset.meal === mealId));
  }

  // Wünsche zu einem in Mealie gelöschten Rezept: bleiben stehen, bis jemand sie entfernt.
  _removeLostWishes(mealId) {
    const wishes = this._data.kids.flatMap((k) =>
      k.wishes.filter((w) => w.meal === mealId).map((w) => ({ list: k.list, uid: w.uid })),
    );
    if (!wishes.length) return;
    this._ask(t("removeConfirm", { name: t("unknownMeal") }), t("remove"), true).then((yes) => {
      if (!yes) return;
      this._run(t("removed"), async () => {
        for (const { list, uid } of wishes) {
          await this._hass.callService("todo", "remove_item", { item: uid }, { entity_id: list });
        }
      });
    });
  }

  _kidPick(mealId) {
    const kid = this._kid;
    if (!kid) return;
    const meal = this._meal(mealId);
    if (!meal) {
      // Rezept in Mealie gelöscht: den eigenen Wunsch kann das Kind trotzdem zurücknehmen.
      const own = kid.wishes.find((w) => w.meal === mealId);
      if (!own) return;
      const name = t("unknownMeal");
      this._ask(t("takeBackConfirm", { meal: name }), t("takeBackButton"), true).then((yes) => {
        if (!yes) return;
        this._run(t("takenBack", { meal: name }), () =>
          this._hass.callService("todo", "remove_item", { item: own.uid }, { entity_id: kid.list }),
        );
      });
      return;
    }
    const status = this._mealStatus(meal, kid);
    if (status.own) {
      const uid = status.own.uid;
      this._ask(t("takeBackConfirm", { meal: meal.name }), t("takeBackButton"), true).then((yes) => {
        if (!yes) return;
        this._run(t("takenBack", { meal: meal.name }), () =>
          this._hass.callService("todo", "remove_item", { item: uid }, { entity_id: kid.list }),
        );
      });
      return;
    }
    if (!status.selectable) {
      this._toast(`${meal.name}: ${status.reason}`);
      return;
    }
    if (kid.free === 0 && !kid.wishes.length) {
      this._toast(t("noneFree"));
      return;
    }
    if (kid.free === 0) {
      this._pending = { meal: meal.id, swap: true };
    } else {
      this._pending = { meal: meal.id, sides: [...(kid.preferred_sides[meal.id] ?? [])], day: null };
    }
    this._showPick(this._pendingHtml());
  }

  _wish(mealId, sideIds, replace, day = null) {
    const data = { person: this._person, recipe_id: mealId };
    if (sideIds.length) data.side_ids = sideIds;
    if (replace) data.replaces = replace;
    if (day) data.wish_day = day;
    const name = this._meal(mealId)?.name ?? t("meal");
    this._run(
      t("wished", { meal: name }),
      () => this._hass.callService(DOMAIN, "wish", data),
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
  { name: "title", selector: { text: {} } },
  { name: "days", selector: { number: { min: 1, max: MAX_DAYS, step: 1, mode: "box" } } },
  {
    name: "view",
    selector: {
      select: {
        mode: "dropdown",
        options: [
          { value: "edit", label: "edEdit" },
          { value: "read_only", label: "edViewOnly" },
        ],
      },
    },
  },
  { name: "show_past", default: true, selector: { boolean: {} } },
  { name: "tap_action", selector: { ui_action: {} } },
  { name: "hold_action", selector: { ui_action: {} } },
  { name: "double_tap_action", selector: { ui_action: {} } },
];
const PLAN_EDITOR_LABELS = {
  title: "edTitle",
  days: "edDays",
  view: "edView",
  show_past: "edShowPast",
  tap_action: "edTap",
  hold_action: "edHold",
  double_tap_action: "edDoubleTap",
};
const PLAN_EDITOR_HELP = { view: "edViewHelp", tap_action: "edTapHelp" };
// Schema mit den Texten der aktuellen Sprache.
const planEditorSchema = () =>
  PLAN_EDITOR_SCHEMA.map((field) =>
    field.selector.select
      ? {
          ...field,
          selector: {
            select: {
              ...field.selector.select,
              options: field.selector.select.options.map((o) => ({ ...o, label: t(o.label) })),
            },
          },
        }
      : field,
  );

class MealWishPlanCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    const lang = setLanguage(hass);
    if (this._form && lang !== this._lang) {
      this._lang = lang;
      this._form.schema = planEditorSchema();
    }
    if (this._form) this._form.hass = hass;
  }

  _render() {
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._lang = LANG;
      this._form.schema = planEditorSchema();
      this._form.computeLabel = (s) => (PLAN_EDITOR_LABELS[s.name] ? t(PLAN_EDITOR_LABELS[s.name], { max: MAX_DAYS }) : s.name);
      // Hilfetexte enthalten {{ … }}; die werden nicht ersetzt, weil t nur {name} kennt.
      this._form.computeHelper = (s) => (PLAN_EDITOR_HELP[s.name] ? t(PLAN_EDITOR_HELP[s.name]) : "");
      this._form.addEventListener("value-changed", (ev) => this._update(ev.detail.value));
      this.appendChild(this._form);
    }
    if (this._hass) this._form.hass = this._hass;
    // Ohne Angabe ist der Knopf an; so zeigt es auch der Schalter.
    this._form.data = { show_past: true, ...this._config };
  }

  _update(value) {
    const config = { ...value };
    for (const [key, item] of Object.entries(config)) {
      if (item === undefined || item === null || item === "") delete config[key];
    }
    if (config.days !== undefined) config.days = Math.min(Math.max(Math.round(Number(config.days)) || 1, 1), MAX_DAYS);
    // Standard (an) nicht in die Konfiguration schreiben.
    if (config.show_past === true) delete config.show_past;
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
  }
}

// Editor der Wunsch-Karte, wie der Speiseplan-Editor mit ha-form.
const cardEditorSchema = () => [
  {
    name: "mode",
    required: true,
    selector: {
      select: {
        mode: "dropdown",
        options: [
          { value: "kids", label: t("edModeKids") },
          { value: "adults", label: t("edModeAdults") },
        ],
      },
    },
  },
  { name: "title", selector: { text: {} } },
];
const CARD_EDITOR_LABELS = { mode: "edMode", title: "edHeading" };

class MealWishCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = { mode: "kids", ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    const lang = setLanguage(hass);
    if (this._form && lang !== this._lang) {
      this._lang = lang;
      this._form.schema = cardEditorSchema();
    }
    if (this._form) this._form.hass = hass;
  }

  _render() {
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._lang = LANG;
      this._form.schema = cardEditorSchema();
      this._form.computeLabel = (s) => t(CARD_EDITOR_LABELS[s.name]);
      this._form.addEventListener("value-changed", (ev) => this._update(ev.detail.value));
      this.appendChild(this._form);
    }
    if (this._hass) this._form.hass = this._hass;
    this._form.data = this._config;
  }

  _update(value) {
    const config = { ...value };
    if (!config.title) delete config.title;
    if (!config.mode) config.mode = "kids";
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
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
  .gridtitle { margin: 0 0 -12px; }
  button { font: inherit; color: inherit; background: none; border: none; cursor: pointer; padding: 0; text-align: inherit; }
  img.broken { visibility: hidden; }
  .noimg { display: flex; align-items: center; justify-content: center; background: var(--secondary-background-color, #eee); color: var(--secondary-text-color); font-weight: 600; }
  .day.past { opacity: 0.75; }
  .days.withpast { grid-template-columns: 44px; }
  .pasttoggle { position: relative; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; padding: 4px 2px; border: 1px dashed var(--divider-color, #ccc); border-radius: 12px; background: none; color: var(--secondary-text-color); font: inherit; font-size: 0.7em; cursor: pointer; }
  /* Symbol genau mittig, Text darunter, ohne das Symbol zu verschieben. */
  .pasttoggle span { position: absolute; top: calc(50% + 16px); left: 2px; right: 2px; }
  .pasttoggle:hover { color: var(--primary-color); border-color: var(--primary-color); }
  /* Breite einer Tageskachel; in der mobilen Ansicht fest und etwas größer. */
  :host { --daycol: minmax(120px, 1fr); }
  .days { display: grid; grid-auto-flow: column; grid-auto-columns: var(--daycol); gap: 8px; overflow-x: auto; padding-bottom: 4px; }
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
  .fairhead { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 12px; }
  .fairs { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 4px 8px; font-weight: 400; font-size: 0.85em; }
  .fair { display: inline-flex; align-items: center; gap: 3px; padding: 1px 6px 1px 1px; border-radius: 12px; border: 1px solid transparent; white-space: nowrap; }
  .fair .badge { width: 20px; height: 20px; border-width: 0; }
  .fair.turn { border-color: var(--primary-color); color: var(--primary-color); font-weight: 600; }
  .fairdays { font-size: 0.9em; }
  .who .waiting { display: inline-flex; align-items: center; gap: 1px; white-space: nowrap; color: var(--secondary-text-color); }
  .who .waiting ha-icon { --mdc-icon-size: 13px; }
  .nowrap { white-space: nowrap; }
  .people { display: flex; gap: 14px; flex-wrap: wrap; }
  .person { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 6px; border-radius: 14px; border: 2px solid transparent; }
  .person.active { border-color: var(--primary-color); background: var(--secondary-background-color); }
  .avatar { width: 36px; height: 36px; border-radius: 50%; object-fit: cover; flex: none; }
  .avatar.big { width: 64px; height: 64px; }
  .wisher { display: flex; align-items: center; gap: 8px; }
  .btnavatar { display: inline-flex; margin-right: 6px; vertical-align: middle; }
  .btnavatar .badge { width: 26px; height: 26px; border-width: 1px; }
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
  ha-button.habtn { border: none; padding: 0; background: none; border-radius: 0; color: inherit; font-weight: inherit; }
  ha-button.habtn[disabled] { opacity: 1; }
  .actions > .reclink { margin-inline-end: auto; align-self: center; color: var(--secondary-text-color); }
  .haselect { min-width: 160px; }
  /* Leere Bereiche (z. B. keine Vorschläge) sollen keinen zusätzlichen Abstand bringen. */
  ha-card > section:empty { display: none; }
  .sidetile { width: 96px; flex: none; display: flex; flex-direction: column; align-items: center; gap: 4px; border-radius: 12px; padding: 4px; border: 2px solid transparent; }
  .sidetile.active { border-color: var(--primary-color); }
  .sideimg { width: 88px; height: 66px; object-fit: cover; border-radius: 8px; }
  .controls { display: flex; flex-direction: column; gap: 8px; position: sticky; top: 0; background: var(--ha-card-background, var(--card-background-color, #fff)); z-index: 2; padding: 6px 0; }
  .tabs { display: flex; gap: 6px; overflow-x: auto; }
  .tab { padding: 6px 12px; border-radius: 16px; background: var(--secondary-background-color); white-space: nowrap; }
  .tab.active { background: var(--primary-color); color: var(--text-primary-color, #fff); }
  ha-label.tab { padding: 0; background: none; cursor: pointer; flex: none; }
  ha-label.tab.active { background: none; border-color: var(--primary-color); --ha-label-background-color: var(--primary-color); --ha-label-text-color: var(--text-primary-color, #fff); }
  .filters { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .filters input[type=search], .filters select { padding: 8px; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); font: inherit; }
  .filters input[type=search], .filters .hasearch { flex: 1 1 180px; }
  .filters .hasearch { --ha-input-padding-bottom: 0; }
  .check { display: flex; align-items: center; gap: 6px; font-size: 0.9em; }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(165px, 1fr)); gap: 12px; }
  .tile { display: flex; flex-direction: column; gap: 4px; border-radius: 14px; padding: 4px; border: 2px solid transparent; }
  .row .tile { width: 140px; flex: none; }
  .tile.own { border-color: var(--primary-color); }
  .tile.selected { border-color: var(--accent-color, var(--primary-color)); background: var(--secondary-background-color); }
  .tile.dim .tileimg, .tile.dim .tilename { opacity: 0.45; filter: grayscale(0.7); }
  .imgwrap { position: relative; }
  .tileimg { width: 100%; aspect-ratio: 4/3; object-fit: cover; border-radius: 10px; display: block; }
  .badges { position: absolute; left: 4px; bottom: 4px; display: flex; gap: 2px; }
  .badge { width: 24px; height: 24px; border-radius: 50%; object-fit: cover; border: 2px solid var(--card-background-color, #fff); font-size: 0.6em; }
  .flag { position: absolute; left: 6px; top: 6px; background: rgba(0,0,0,0.6); color: #fff; font-size: 0.7em; padding: 2px 6px; border-radius: 8px; }
  .flag.kind { display: flex; align-items: center; justify-content: center; width: 24px; height: 24px; padding: 0; border-radius: 50%; --mdc-icon-size: 16px; }
  .tilename { font-size: 0.95em; line-height: 1.25; }
  .reason, .note { font-size: 0.78em; color: var(--secondary-text-color); }
  .sentinel { grid-column: 1 / -1; text-align: center; color: var(--secondary-text-color); padding: 12px; }
  .selection { flex-direction: row; flex-wrap: wrap; }
  .bigimg { width: 220px; max-width: 100%; aspect-ratio: 4/3; object-fit: cover; border-radius: 12px; }
  .selbody { flex: 1 1 260px; display: flex; flex-direction: column; gap: 10px; min-width: 0; }
  .hiddendate { position: fixed; left: 50%; top: 50%; width: 1px; height: 1px; overflow: hidden; opacity: 0; pointer-events: none; }
  .tilebtn { display: block; align-self: flex-start; }
  .planned { display: flex; flex-direction: column; gap: 2px; flex: none; }
  .planned { position: relative; }
  .daymeal .imgwrap, .mini .imgwrap { display: flex; }
  .dayactions.overlay { position: absolute; bottom: 6px; right: 6px; margin: 0; gap: 4px; }
  /* Geplante Gerichte: Bild 90px hoch; die Knöpfe liegen neben der Kachel, nicht in ihr. */
  /* Gleich groß wie die Kacheln im Bildraster der Auswahl: gleiches Raster, Bild 4:3,
     6px Innenabstand wie Rand und Polster einer .tile. */
  .plannedgrid .planned { padding: 6px; container-type: inline-size; }
  .plannedgrid .tilebtn { align-self: stretch; width: 100%; }
  .plannedgrid .mini { width: 100%; }
  .plannedgrid .miniimg { width: 100%; height: auto; aspect-ratio: 4/3; display: block; }
  .plannedgrid .mininame { font-size: 0.95em; line-height: 1.25; }
  .planned .dayactions.overlay { bottom: auto; top: calc(75cqw - 28px); right: 12px; }
  .dayactions.overlay ha-icon-button.iconbtn { --ha-icon-button-size: 28px; --mdc-icon-size: 18px; border-radius: 50%; background: rgba(0,0,0,0.6); color: #fff; }
  .dayactions.overlay ha-icon-button.iconbtn:hover { background: rgba(0,0,0,0.75); }
  .small { font-size: 0.8em; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; }
  ha-label.chip { padding: 0; border: 1px solid var(--outline-color, var(--divider-color)); cursor: pointer; }
  ha-label.chip.active { background: none; border-color: var(--primary-color); --ha-label-background-color: var(--primary-color); --ha-label-text-color: var(--text-primary-color, #fff); }
  ha-label.chip.disabled { opacity: 0.45; cursor: default; }
  .chip { padding: 6px 12px; border-radius: 16px; border: 1px solid var(--divider-color); }
  .chip.active { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  .chip[disabled] { opacity: 0.45; cursor: default; }
  .dayhints { display: flex; flex-direction: column; gap: 2px; margin-top: auto; border-top: 1px dashed var(--divider-color); padding-top: 4px; }
  .hint-item { display: flex; align-items: center; gap: 4px; font-size: 0.75em; color: var(--secondary-text-color); }
  .hint-item .badge { width: 18px; height: 18px; }
  .wishday { font-size: 0.8em; color: var(--primary-color); }
  .daymeal { display: flex; flex-direction: column; gap: 4px; }
  .dayactions { display: flex; gap: 4px; justify-content: flex-end; margin-top: auto; }
  ha-icon-button.iconbtn { width: auto; height: auto; border-radius: 0; --ha-icon-button-size: 32px; --ha-icon-button-padding-inline: 0; --mdc-icon-size: 20px; color: var(--secondary-text-color); }
  ha-icon-button.iconbtn:hover { background: none; }
  ha-icon-button.close { font-size: inherit; padding: 0; --ha-icon-button-size: 40px; --mdc-icon-size: 22px; }
  .iconbtn { width: 32px; height: 32px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; color: var(--secondary-text-color); --mdc-icon-size: 20px; }
  .iconbtn:hover, .iconbtn:focus-visible { background: var(--divider-color); color: var(--primary-text-color); }
  .moveimg .bigimg { width: 160px; }
  .day.clickable { cursor: pointer; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
  .day.clickable:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  .info { position: absolute; right: 6px; bottom: 6px; width: 26px; height: 26px; border-radius: 50%; background: rgba(0,0,0,0.6); color: #fff; font: italic 600 15px/26px serif; text-align: center; }
  .time { position: absolute; right: 6px; top: 6px; background: rgba(0,0,0,0.6); color: #fff; font-size: 0.7em; padding: 2px 6px; border-radius: 8px; }
  dialog.pick { border: none; border-radius: 16px; padding: 0; width: min(720px, 96vw); max-width: 96vw; max-height: 92vh; overflow: auto; background: var(--ha-card-background, var(--card-background-color, #fff)); color: var(--primary-text-color); box-shadow: 0 8px 32px rgba(0,0,0,0.35); }
  dialog.pick::backdrop { background: rgba(0,0,0,0.5); }
  #pickbody { position: relative; padding: 16px; }
  #pickbody .panel { border: none; padding: 0; }
  #pickbody .paneltitle { padding-right: 40px; }
  .pickclose { position: absolute; right: 10px; top: 10px; }
  ha-dialog.pick #pickbody { padding: 0; }
  ha-dialog.ask .asktext { padding-top: var(--ha-space-6, 24px); font-size: 1.1em; }
  ha-dialog.pick .paneltitle { padding: 0; font: inherit; display: flex; align-items: center; gap: 8px; min-width: 0; }
  ha-dialog .actions, ha-dialog .ractions { justify-content: flex-end; flex-wrap: wrap; gap: var(--ha-space-3, 12px); padding: var(--ha-space-3, 12px) var(--ha-space-4, 16px) var(--ha-space-4, 16px); border: none; }
  dialog.recipe { border: none; border-radius: 16px; padding: 0; width: min(580px, 96vw); max-height: 92vh; background: var(--ha-card-background, var(--card-background-color, #fff)); color: var(--primary-text-color); box-shadow: 0 8px 32px rgba(0,0,0,0.35); }
  dialog.recipe[open] { display: flex; flex-direction: column; }
  dialog.recipe::backdrop { background: rgba(0,0,0,0.5); }
  .rhead { display: flex; gap: 12px; align-items: center; padding: 12px 16px; }
  .rtitle { flex: 1; min-width: 0; font-size: 1.1em; }
  .rscroll { overflow: auto; padding: 0 16px 16px; }
  .close { font-size: 1.3em; padding: 4px 8px; }
  .ractions { display: flex; gap: 10px; justify-content: flex-end; flex-wrap: wrap; padding: 10px 16px; border-top: 1px solid var(--divider-color); }
  .ractions a { color: inherit; text-decoration: none; }
  @media (max-width: 600px) { .controls { position: static; } .grid { grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 10px; } .tilename, .plannedgrid .mininame { font-size: 1em; } }
  /* Mobil: Tageskacheln etwas größer; die geplanten Gerichte als Zeile in derselben Größe,
     die Knöpfe auf den Bildern näher am Rand. */
  @media (max-width: 600px) {
    :host { --daycol: 150px; }
    .plannedgrid { grid-template-columns: none; grid-auto-flow: column; grid-auto-columns: var(--daycol); gap: 8px; overflow-x: auto; padding-bottom: 4px; }
    .plannedgrid .mininame { font-size: 0.85em; line-height: 1.2; }
    .dayactions.overlay { bottom: 3px; right: 3px; gap: 2px; }
    .planned .dayactions.overlay { top: calc(75cqw - 25px); right: 9px; }
  }
`;


// --- Rezept-Karte ------------------------------------------------------------------
// Zeigt ein Rezept: Bild, Titel, Beschreibung und aufklappbare Details (Portionen, Zeiten,
// Zutaten, Zubereitung) aus Mealie. Auf dem Dashboard mit „recipe_id“ oder „entity“
// (eine Entität mit dem Attribut recipe_id, z. B. der Sensor für das heutige Gericht);
// im Rezept-Popup der anderen Karten eingebettet ohne eigenen Rahmen und Titel.
const RECIPE_CARD_TAG = "mealwish-recipe-card";
// Optionale Einstellungen der Rezept-Karte mit Standardwerten: Details offen, Zubereitung zu.
const RECIPE_DEFAULTS = {
  show_details: true,
  details_expanded: true,
  show_instructions: true,
  instructions_expanded: false,
};

const RECIPE_STYLE = `
  :host { display: block; }
  ha-card { overflow: hidden; }
  .wrap { display: flex; flex-direction: column; gap: 12px; padding: 16px; }
  :host([embedded]) .wrap { padding: 0; }
  .rhero { display: block; width: 100%; aspect-ratio: 16 / 9; object-fit: cover; border-radius: 12px; background: var(--secondary-background-color); }
  .noimg.rhero { display: flex; align-items: center; justify-content: center; font-size: 2em; color: var(--secondary-text-color); }
  .rtitle { font-size: 1.2em; font-weight: 500; }
  .muted { color: var(--secondary-text-color); font-size: 0.9em; }
  .rdesc { color: var(--secondary-text-color); }
  .rdetails > summary { cursor: pointer; color: var(--primary-color); font-weight: 500; width: fit-content; }
  .rcontent { display: flex; flex-direction: column; gap: 4px; margin-top: 8px; }
  .rchips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 6px; }
  .rchip { padding: 2px 10px; border-radius: 12px; background: var(--secondary-background-color); font-size: 0.85em; }
  .sub { font-weight: 600; margin: 4px 0 2px; }
  ul, ol { margin: 0 0 4px; padding-left: 22px; }
  li { margin: 2px 0; }
  .rsection { margin: 6px 0 2px; font-weight: 600; }
  .actions { display: flex; justify-content: flex-end; }
  .actions a { color: inherit; text-decoration: none; }
  .msg { color: var(--secondary-text-color); padding: 8px 0; }
`;

class MealWishRecipeCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement(`${RECIPE_CARD_TAG}-editor`);
  }

  static getStubConfig() {
    return { entity: "sensor.mealwish_meal_today" };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._recipe = null;
    this._recipeId = null;
    this._error = null;
    this._signed = new Map();
  }

  // Im Popup: ohne Rahmen, Titel und Mealie-Knopf (die stehen im Dialog).
  set embedded(value) {
    this.toggleAttribute("embedded", Boolean(value));
  }

  get embedded() {
    return this.hasAttribute("embedded");
  }

  // Angaben aus dem Katalog, damit Bild und Text sofort stehen, bevor Mealie antwortet.
  set preview(meal) {
    this._preview = meal;
  }

  setConfig(config) {
    if (!config?.recipe_id && !config?.entity) throw new Error(t("errRecipe"));
    for (const key of Object.keys(RECIPE_DEFAULTS)) {
      if (config[key] !== undefined && typeof config[key] !== "boolean") throw new Error(t("errBool", { key }));
    }
    this._config = { ...config };
    this._recipeId = null;
    if (this._hass) this._update();
  }

  set hass(hass) {
    this._hass = hass;
    const lang = setLanguage(hass);
    if (lang !== this._lang) {
      this._lang = lang;
      this._render();
    }
    this._update();
  }

  get hass() {
    return this._hass;
  }

  getCardSize() {
    return 8;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 4 };
  }

  _currentId() {
    if (this._config?.recipe_id) return String(this._config.recipe_id);
    const state = this._config?.entity ? this._hass?.states?.[this._config.entity] : null;
    return state?.attributes?.recipe_id ? String(state.attributes.recipe_id) : null;
  }

  _update() {
    const id = this._currentId();
    if (id === this._recipeId) return;
    this._recipeId = id;
    this._recipe = null;
    this._error = null;
    this._render();
    if (id) this._load(id);
  }

  async _load(id) {
    try {
      const res = await this._hass.callWS({
        type: "call_service",
        domain: DOMAIN,
        service: "get_recipe",
        service_data: { recipe_id: id },
        return_response: true,
      });
      if (this._recipeId !== id) return;
      this._recipe = res?.response ?? null;
    } catch (err) {
      if (this._recipeId !== id) return;
      this._error = err?.message || String(err);
    }
    this._render();
  }

  _sign(path) {
    let promise = this._signed.get(path);
    if (!promise) {
      promise = this._hass
        .callWS({ type: "auth/sign_path", path, expires: SIGN_SECONDS })
        .then((res) => this._hass.hassUrl(res.path))
        .catch(() => null);
      this._signed.set(path, promise);
    }
    return promise;
  }

  _render() {
    if (!this._config) return;
    const meal = this._recipe ?? (this._preview && this._preview.id === this._recipeId ? this._preview : null);
    let body;
    if (!this._recipeId) {
      body = `<div class="msg">${t("noRecipeToday")}</div>`;
    } else if (!meal) {
      body = `<div class="msg">${this._error ? esc(this._error) : t("recipeLoading")}</div>`;
    } else {
      const image = meal.image_large || meal.image;
      const meta = [minutesText(meal.minutes), meal.quick === true ? t("easyLower") : meal.quick === false ? t("elaborateLower") : ""]
        .filter(Boolean)
        .join(" · ");
      const head = this.embedded
        ? ""
        : `<div><div class="rtitle">${esc(meal.name)}</div>${meta ? `<div class="muted">${esc(meta)}</div>` : ""}</div>`;
      const option = (key) => this._config[key] ?? RECIPE_DEFAULTS[key];
      const section = (show, expanded, title, content) =>
        option(show) && content
          ? `<details class="rdetails"${option(expanded) ? " open" : ""}><summary>${title}</summary><div class="rcontent">${content}</div></details>`
          : "";
      const parts = this._recipe?.details ? this._detailsHtml(this._recipe.details) : null;
      const details = this._recipe
        ? parts
          ? parts.details
          : `<div class="msg">${t("recipeFailed")}</div>`
        : `<div class="msg">${this._error ? esc(this._error) : t("recipeLoading")}</div>`;
      const mealie =
        !this.embedded && meal.mealie
          ? `<div class="actions">${haButton("secondary", `href="${esc(meal.mealie)}" target="_blank" rel="noopener"`, `${btnIcon("mdi:open-in-new")}${t("openMealie")}`)}</div>`
          : "";
      body = `
        ${image ? `<img class="rhero" data-src="${esc(image)}" alt="${esc(meal.name)}">` : ""}
        ${head}
        ${meal.description ? `<div class="rdesc">${esc(meal.description)}</div>` : ""}
        ${section("show_details", "details_expanded", t("details"), details)}
        ${section("show_instructions", "instructions_expanded", t("instructions"), parts?.steps)}
        ${mealie}`;
    }
    const wrap = `<div class="wrap">${body}</div>`;
    this.shadowRoot.innerHTML = `<style>${RECIPE_STYLE}</style>${this.embedded ? wrap : `<ha-card>${wrap}</ha-card>`}`;
    this.shadowRoot.querySelectorAll("img[data-src]").forEach((img) => {
      this._sign(img.dataset.src).then((url) => {
        if (url) img.src = url;
      });
    });
  }

  _detailsHtml(details) {
    const duration = (value) => (typeof value === "number" ? minutesText(value) : value ? String(value) : "");
    const chips = [
      [t("servings"), details.servings],
      [t("prepTime"), duration(details.prep_time)],
      [t("cookTime"), duration(details.cook_time)],
      [t("totalTime"), duration(details.total_time)],
    ]
      .filter(([, value]) => value)
      .map(([label, value]) => `<span class="rchip">${esc(label)}: ${esc(value)}</span>`)
      .join("");
    const lines = (text) => esc(text).replace(/\n/g, "<br>");
    // Abschnittstitel stehen zwischen den Listen, damit die Schritte durchgehend zählen.
    const list = (items, tag) => {
      let html = "";
      let open = false;
      let count = 0;
      for (const item of items) {
        if (item.section) {
          if (open) html += `</${tag}>`;
          html += `<div class="rsection">${esc(item.section)}</div>`;
          open = false;
        }
        if (!item.text) continue;
        if (!open) {
          html += tag === "ol" && count ? `<ol start="${count + 1}">` : `<${tag}>`;
          open = true;
        }
        html += `<li>${lines(item.text)}</li>`;
        count += 1;
      }
      return open ? `${html}</${tag}>` : html;
    };
    const ingredients = details.ingredients?.length ? `<div class="sub">${t("ingredients")}</div>${list(details.ingredients, "ul")}` : "";
    // Ein Abschnitt, der nur „Zubereitung“ heißt, wiederholt die Überschrift des Bereichs.
    const heading = new Set(Object.values(TEXTS).map((texts) => texts.instructions?.toLowerCase()));
    const instructions = (details.instructions ?? []).map((item) =>
      item.section && heading.has(item.section.trim().toLowerCase()) ? { ...item, section: null } : item,
    );
    const steps = instructions.length ? list(instructions, "ol") : "";
    const html = `${chips ? `<div class="rchips">${chips}</div>` : ""}${ingredients}`;
    return { details: html || `<div class="msg">${t("noDetails")}</div>`, steps };
  }
}

const RECIPE_EDITOR_LABELS = {
  recipe_id: "edRecipe",
  entity: "edRecipeEntity",
  show_details: "edShowDetails",
  details_expanded: "edDetailsExpanded",
  show_instructions: "edShowInstructions",
  instructions_expanded: "edInstructionsExpanded",
};
const RECIPE_EDITOR_HELP = { entity: "edRecipeEntityHelp" };

class MealWishRecipeCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    const lang = setLanguage(hass);
    if (this._form && lang !== this._lang) {
      this._lang = lang;
      this._form.schema = this._schema();
    }
    if (this._form) this._form.hass = hass;
    // Auswahl der Rezepte aus dem Katalog von mealwish.get_catalog.
    if (first) {
      loadSituation(hass)
        .then((res) => {
          const data = res?.response ?? {};
          this._options = [...(data.meals ?? []), ...(data.sides ?? [])].map((m) => ({ value: m.id, label: m.name }));
          if (this._form) this._form.schema = this._schema();
        })
        .catch(() => {});
    }
  }

  _schema() {
    return [
      { name: "recipe_id", selector: { select: { mode: "dropdown", custom_value: true, options: this._options ?? [] } } },
      { name: "entity", selector: { entity: { domain: "sensor" } } },
      ...Object.entries(RECIPE_DEFAULTS).map(([name, value]) => ({ name, default: value, selector: { boolean: {} } })),
    ];
  }

  _render() {
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._lang = LANG;
      this._form.computeLabel = (s) => t(RECIPE_EDITOR_LABELS[s.name]);
      this._form.computeHelper = (s) => (RECIPE_EDITOR_HELP[s.name] ? t(RECIPE_EDITOR_HELP[s.name]) : undefined);
      this._form.addEventListener("value-changed", (ev) => this._update(ev.detail.value));
      this.appendChild(this._form);
    }
    this._form.schema = this._schema();
    if (this._hass) this._form.hass = this._hass;
    this._form.data = { ...RECIPE_DEFAULTS, ...this._config };
  }

  _update(value) {
    const config = { ...value };
    for (const key of ["recipe_id", "entity"]) if (!config[key]) delete config[key];
    // Nur Abweichungen vom Standard landen in der Konfiguration.
    for (const [key, value] of Object.entries(RECIPE_DEFAULTS)) if (config[key] === value) delete config[key];
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
  }
}

class MealWishPlanCard extends MealWishCard {
  static fixedMode = "plan";
}

if (!customElements.get("mealwish-card")) {
  customElements.define("mealwish-card", MealWishCard);
  customElements.define("mealwish-card-editor", MealWishCardEditor);
  customElements.define("mealwish-plan-card", MealWishPlanCard);
  customElements.define("mealwish-plan-card-editor", MealWishPlanCardEditor);
  customElements.define(RECIPE_CARD_TAG, MealWishRecipeCard);
  customElements.define(`${RECIPE_CARD_TAG}-editor`, MealWishRecipeCardEditor);
  window.customCards = window.customCards || [];
  window.customCards.push(
    {
      type: "mealwish-card",
      name: "MealWish for Mealie",
      description: t("cardDescription"),
      preview: false,
      documentationURL: "https://github.com/wassy92x/hass_mealwish",
    },
    {
      type: "mealwish-plan-card",
      name: t("planCardName"),
      description: t("planCardDescription"),
      preview: false,
      documentationURL: "https://github.com/wassy92x/hass_mealwish",
    },
    {
      type: RECIPE_CARD_TAG,
      name: t("recipeCardName"),
      description: t("recipeCardDescription"),
      preview: false,
      documentationURL: "https://github.com/wassy92x/hass_mealwish",
    },
  );
}
