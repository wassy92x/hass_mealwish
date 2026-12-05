"""Einrichtungsdialog und „Konfigurieren“ des Wunschtellers."""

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
)

from .const import (
    CONF_ABSENCE_FROM,
    CONF_ABSENCE_TO,
    CONF_ADULTS,
    CONF_KIDS,
    CONF_MAX_ELABORATE,
    CONF_MAX_WISHES,
    CONF_MEALIE_ENTRY_ID,
    CONF_MEALIE_URL,
    CONF_TAG_QUICK,
    CONF_TAG_SIDE,
    CONF_TAG_SIDE_PREFIX,
    DEFAULT_OPTIONS,
    DOMAIN,
    INPUT_DATETIME_DOMAIN,
    LIMITS,
    MEALIE_DOMAIN,
    NAME,
    PERSON_DOMAIN,
)

PERSON_SELECTOR = EntitySelector(EntitySelectorConfig(domain=PERSON_DOMAIN, multiple=True))
ABSENCE_SELECTOR = EntitySelector(EntitySelectorConfig(domain=INPUT_DATETIME_DOMAIN))
URL_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.URL))
TEXT_SELECTOR = TextSelector()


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


class WunschtellerConfigFlow(ConfigFlow, domain=DOMAIN):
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
        return WunschtellerOptionsFlow()


class WunschtellerOptionsFlow(OptionsFlow):
    """Alles, was sich im Lauf der Zeit ändern kann."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ein Formular mit Personen, Abwesenheit, Tags und Grenzen."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = validate_people(self.hass, user_input)
            mealie_url = _normalize_url(user_input.get(CONF_MEALIE_URL) or "")
            if mealie_url and not mealie_url.startswith(("http://", "https://")):
                errors[CONF_MEALIE_URL] = "invalid_url"
            if bool(user_input.get(CONF_ABSENCE_FROM)) != bool(user_input.get(CONF_ABSENCE_TO)):
                errors[CONF_ABSENCE_TO] = "absence_incomplete"
            for key in (CONF_TAG_QUICK, CONF_TAG_SIDE):
                if not str(user_input.get(key, "")).strip():
                    errors[key] = "empty_tag"
            numbers = {key: int(user_input[key]) for key in LIMITS}
            if numbers[CONF_MAX_ELABORATE] > numbers[CONF_MAX_WISHES]:
                errors[CONF_MAX_ELABORATE] = "elaborate_above_max"
            if not errors:
                options: dict[str, Any] = {
                    CONF_KIDS: user_input[CONF_KIDS],
                    CONF_ADULTS: user_input[CONF_ADULTS],
                    CONF_TAG_QUICK: user_input[CONF_TAG_QUICK].strip(),
                    CONF_TAG_SIDE: user_input[CONF_TAG_SIDE].strip(),
                    # Präfix bewusst nicht kürzen: das Leerzeichen nach dem Doppelpunkt gehört dazu.
                    CONF_TAG_SIDE_PREFIX: user_input[CONF_TAG_SIDE_PREFIX],
                    **numbers,
                }
                if mealie_url:
                    options[CONF_MEALIE_URL] = mealie_url
                if user_input.get(CONF_ABSENCE_FROM):
                    options[CONF_ABSENCE_FROM] = user_input[CONF_ABSENCE_FROM]
                    options[CONF_ABSENCE_TO] = user_input[CONF_ABSENCE_TO]
                return self.async_create_entry(data=options)

        fields: dict[Any, Any] = {
            vol.Required(CONF_KIDS): PERSON_SELECTOR,
            vol.Required(CONF_ADULTS): PERSON_SELECTOR,
            vol.Optional(CONF_MEALIE_URL): URL_SELECTOR,
            vol.Optional(CONF_ABSENCE_FROM): ABSENCE_SELECTOR,
            vol.Optional(CONF_ABSENCE_TO): ABSENCE_SELECTOR,
            vol.Required(CONF_TAG_QUICK): TEXT_SELECTOR,
            vol.Required(CONF_TAG_SIDE): TEXT_SELECTOR,
            vol.Required(CONF_TAG_SIDE_PREFIX): TEXT_SELECTOR,
        }
        fields |= {vol.Required(key): _number_selector(key) for key in LIMITS}
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), user_input or dict(self.config_entry.options)
            ),
            errors=errors,
        )
