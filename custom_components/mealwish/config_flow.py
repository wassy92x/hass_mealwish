"""Einrichtungsdialog und „Konfigurieren“ von MealWish."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
    TimeSelector,
)

from .const import (
    CONF_ABSENCE_FROM,
    CONF_ABSENCE_TO,
    CONF_ADULTS,
    CONF_BLOCK_DAYS,
    CONF_CATALOG_TIME,
    CONF_CLEANUP_TIME,
    CONF_HISTORY_DAYS,
    CONF_KIDS,
    CONF_MAX_ELABORATE,
    CONF_MAX_QUICK,
    CONF_MAX_WISHES,
    CONF_MEALIE_ENTRY_ID,
    CONF_MEALIE_EXTERNAL_URL,
    CONF_MEALIE_URL,
    CONF_QUICK_CRITERIA,
    CONF_QUICK_MINUTES,
    CONF_REPLAN_TIME,
    CONF_TAG_QUICK,
    CONF_TAG_SIDE,
    CONF_TAG_SIDE_PREFIX,
    CONF_UPDATE_MINUTES,
    CONF_WINDOW_DAYS,
    DEFAULT_OPTIONS,
    DOMAIN,
    INPUT_DATETIME_DOMAIN,
    LIMITS,
    MEALIE_DOMAIN,
    NAME,
    PERSON_DOMAIN,
    QUICK_BY_TAG,
    QUICK_CRITERIA,
)

PERSON_SELECTOR = EntitySelector(EntitySelectorConfig(domain=PERSON_DOMAIN, multiple=True))
ABSENCE_SELECTOR = EntitySelector(EntitySelectorConfig(domain=INPUT_DATETIME_DOMAIN))
URL_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.URL))
TEXT_SELECTOR = TextSelector()
CRITERIA_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=list(QUICK_CRITERIA),
        multiple=True,
        mode=SelectSelectorMode.LIST,
        translation_key=CONF_QUICK_CRITERIA,
    )
)
# Reihenfolge im Formular: erst Speiseplan und Wünsche, dann die Zeiträume.
PLAN_NUMBERS = (CONF_WINDOW_DAYS, CONF_MAX_WISHES, CONF_MAX_QUICK, CONF_MAX_ELABORATE)
TIME_NUMBERS = (CONF_BLOCK_DAYS, CONF_HISTORY_DAYS)
# Nächtliche Arbeiten: Rezeptkatalog holen, neu planen, aufräumen.
SCHEDULE_TIMES = (CONF_CATALOG_TIME, CONF_REPLAN_TIME, CONF_CLEANUP_TIME)


def _mealie_selector(hass: HomeAssistant) -> SelectSelector:
    options = [
        SelectOptionDict(value=entry.entry_id, label=entry.title)
        for entry in hass.config_entries.async_entries(MEALIE_DOMAIN)
    ]
    return SelectSelector(SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN))


def _number_selector(key: str) -> NumberSelector:
    low, high = LIMITS[key]
    return NumberSelector(
        NumberSelectorConfig(min=low, max=high, step=1, mode=NumberSelectorMode.BOX)
    )


def _normalize_url(url: str) -> str:
    return url.strip().rstrip("/")


def validate_people(hass: HomeAssistant, user_input: dict[str, Any]) -> dict[str, str]:
    """Prüft Kinder und Erwachsene; gibt Fehler je Feld zurück."""
    errors: dict[str, str] = {}
    kids: list[str] = user_input.get(CONF_KIDS) or []
    adults: list[str] = user_input.get(CONF_ADULTS) or []

    if not kids:
        errors[CONF_KIDS] = "no_kids"
    if not adults:
        errors[CONF_ADULTS] = "no_adults"
    elif set(kids) & set(adults):
        errors[CONF_ADULTS] = "kid_and_adult"
    else:
        for person in adults:
            state = hass.states.get(person)
            if state is None or not state.attributes.get("user_id"):
                errors[CONF_ADULTS] = "adult_without_user"
                break
    return errors


def validate_mealie_entry(hass: HomeAssistant, entry_id: str) -> str | None:
    """Prüft, ob die gewählte Mealie-Integration geladen ist."""
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != MEALIE_DOMAIN:
        return "mealie_not_found"
    if entry.state is not ConfigEntryState.LOADED:
        return "mealie_not_loaded"
    return None


class MealWishConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einrichtung über Einstellungen → Geräte & Dienste."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Einziger Schritt: Mealie und Personen."""
        if not self.hass.config_entries.async_entries(MEALIE_DOMAIN):
            return self.async_abort(reason="no_mealie")

        errors: dict[str, str] = {}
        if user_input is not None:
            if mealie_error := validate_mealie_entry(self.hass, user_input[CONF_MEALIE_ENTRY_ID]):
                errors[CONF_MEALIE_ENTRY_ID] = mealie_error
            errors |= validate_people(self.hass, user_input)
            if not errors:
                return self.async_create_entry(
                    title=NAME,
                    data={CONF_MEALIE_ENTRY_ID: user_input[CONF_MEALIE_ENTRY_ID]},
                    options={
                        **DEFAULT_OPTIONS,
                        CONF_KIDS: user_input[CONF_KIDS],
                        CONF_ADULTS: user_input[CONF_ADULTS],
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_MEALIE_ENTRY_ID): _mealie_selector(self.hass),
                vol.Required(CONF_KIDS): PERSON_SELECTOR,
                vol.Required(CONF_ADULTS): PERSON_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Andere Mealie-Integration wählen."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            if mealie_error := validate_mealie_entry(self.hass, user_input[CONF_MEALIE_ENTRY_ID]):
                errors[CONF_MEALIE_ENTRY_ID] = mealie_error
            else:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)

        schema = vol.Schema({vol.Required(CONF_MEALIE_ENTRY_ID): _mealie_selector(self.hass)})
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or entry.data),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """„Konfigurieren“."""
        return MealWishOptionsFlow()


class MealWishOptionsFlow(OptionsFlow):
    """Alles, was sich im Lauf der Zeit ändern kann."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ein Formular mit Personen, Abwesenheit, Tags und Grenzen."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = validate_people(self.hass, user_input)
            mealie_url = _normalize_url(user_input.get(CONF_MEALIE_URL) or "")
            if mealie_url and not mealie_url.startswith(("http://", "https://")):
                errors[CONF_MEALIE_URL] = "invalid_url"
            external_url = _normalize_url(user_input.get(CONF_MEALIE_EXTERNAL_URL) or "")
            if external_url and not external_url.startswith(("http://", "https://")):
                errors[CONF_MEALIE_EXTERNAL_URL] = "invalid_url"
            if bool(user_input.get(CONF_ABSENCE_FROM)) != bool(user_input.get(CONF_ABSENCE_TO)):
                errors[CONF_ABSENCE_TO] = "absence_incomplete"
            criteria = [
                c for c in QUICK_CRITERIA if c in (user_input.get(CONF_QUICK_CRITERIA) or [])
            ]
            if not criteria:
                errors[CONF_QUICK_CRITERIA] = "no_quick_criteria"
            tag_quick = str(user_input.get(CONF_TAG_QUICK) or "").strip()
            if QUICK_BY_TAG in criteria and not tag_quick:
                errors[CONF_TAG_QUICK] = "empty_tag"
            if not str(user_input.get(CONF_TAG_SIDE, "")).strip():
                errors[CONF_TAG_SIDE] = "empty_tag"
            numbers = {key: int(user_input[key]) for key in LIMITS}
            if numbers[CONF_MAX_QUICK] > numbers[CONF_MAX_WISHES]:
                errors[CONF_MAX_QUICK] = "quick_above_max"
            if numbers[CONF_MAX_ELABORATE] > numbers[CONF_MAX_WISHES]:
                errors[CONF_MAX_ELABORATE] = "elaborate_above_max"
            if not errors:
                options: dict[str, Any] = {
                    CONF_KIDS: user_input[CONF_KIDS],
                    CONF_ADULTS: user_input[CONF_ADULTS],
                    CONF_QUICK_CRITERIA: criteria,
                    CONF_TAG_QUICK: tag_quick,
                    CONF_TAG_SIDE: user_input[CONF_TAG_SIDE].strip(),
                    # Präfix bewusst nicht kürzen: das Leerzeichen nach dem Doppelpunkt gehört dazu.
                    CONF_TAG_SIDE_PREFIX: user_input[CONF_TAG_SIDE_PREFIX],
                    **numbers,
                    **{key: user_input[key] for key in SCHEDULE_TIMES},
                }
                if mealie_url:
                    options[CONF_MEALIE_URL] = mealie_url
                if external_url:
                    options[CONF_MEALIE_EXTERNAL_URL] = external_url
                if user_input.get(CONF_ABSENCE_FROM):
                    options[CONF_ABSENCE_FROM] = user_input[CONF_ABSENCE_FROM]
                    options[CONF_ABSENCE_TO] = user_input[CONF_ABSENCE_TO]
                return self.async_create_entry(data=options)

        fields: dict[Any, Any] = {
            vol.Required(CONF_KIDS): PERSON_SELECTOR,
            vol.Required(CONF_ADULTS): PERSON_SELECTOR,
            vol.Optional(CONF_MEALIE_URL): URL_SELECTOR,
            vol.Optional(CONF_MEALIE_EXTERNAL_URL): URL_SELECTOR,
            vol.Optional(CONF_ABSENCE_FROM): ABSENCE_SELECTOR,
            vol.Optional(CONF_ABSENCE_TO): ABSENCE_SELECTOR,
        }
        fields |= {vol.Required(key): _number_selector(key) for key in PLAN_NUMBERS}
        fields |= {
            vol.Required(CONF_QUICK_CRITERIA): CRITERIA_SELECTOR,
            vol.Required(CONF_QUICK_MINUTES): _number_selector(CONF_QUICK_MINUTES),
            vol.Optional(CONF_TAG_QUICK): TEXT_SELECTOR,
        }
        fields |= {vol.Required(key): _number_selector(key) for key in TIME_NUMBERS}
        fields |= {
            vol.Required(CONF_TAG_SIDE): TEXT_SELECTOR,
            vol.Required(CONF_TAG_SIDE_PREFIX): TEXT_SELECTOR,
            vol.Required(CONF_UPDATE_MINUTES): _number_selector(CONF_UPDATE_MINUTES),
        }
        fields |= {vol.Required(key): TimeSelector() for key in SCHEDULE_TIMES}
        # Ältere Einträge kennen neue Optionen noch nicht: dann die Vorgaben anzeigen.
        suggested = user_input or {**DEFAULT_OPTIONS, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), suggested),
            errors=errors,
        )
