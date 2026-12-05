"""Tests für Einrichtungsdialog, Neu-Konfiguration und „Konfigurieren“."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mealwish.config_flow import validate_mealie_entry
from custom_components.mealwish.const import (
    CONF_ABSENCE_FROM,
    CONF_ABSENCE_TO,
    CONF_ADULTS,
    CONF_KIDS,
    CONF_MAX_ELABORATE,
    CONF_MAX_QUICK,
    CONF_MAX_WISHES,
    CONF_MEALIE_ENTRY_ID,
    CONF_MEALIE_EXTERNAL_URL,
    CONF_MEALIE_URL,
    CONF_QUICK_CRITERIA,
    CONF_QUICK_MINUTES,
    CONF_TAG_QUICK,
    DEFAULT_OPTIONS,
    DOMAIN,
    MEALIE_DOMAIN,
)

from .conftest import ADULT_1, ADULT_NO_USER, KID_1, KID_2

pytestmark = pytest.mark.usefixtures("people", "mock_setup_entry")


def _user_input(mealie_entry: MockConfigEntry, **overrides) -> dict:
    return {
        CONF_MEALIE_ENTRY_ID: mealie_entry.entry_id,
        CONF_KIDS: [KID_1, KID_2],
        CONF_ADULTS: [ADULT_1],
    } | overrides


async def test_abort_without_mealie(hass: HomeAssistant) -> None:
    """Ohne Mealie-Integration gibt es nichts einzurichten."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_mealie"


async def test_create_entry(
    hass: HomeAssistant, mealie_entry: MockConfigEntry, mock_setup_entry: AsyncMock
) -> None:
    """Gültige Eingaben legen den Eintrag mit Standardwerten an."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _user_input(mealie_entry)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_MEALIE_ENTRY_ID: mealie_entry.entry_id}
    options = result["options"]
    assert options[CONF_KIDS] == [KID_1, KID_2]
    assert options[CONF_ADULTS] == [ADULT_1]
    assert CONF_MEALIE_URL not in options
    for key, value in DEFAULT_OPTIONS.items():
        assert options[key] == value
    assert len(mock_setup_entry.mock_calls) == 1


@pytest.mark.parametrize(
    ("overrides", "field", "error"),
    [
        ({CONF_KIDS: []}, CONF_KIDS, "no_kids"),
        ({CONF_ADULTS: []}, CONF_ADULTS, "no_adults"),
        ({CONF_ADULTS: [KID_1]}, CONF_ADULTS, "kid_and_adult"),
        ({CONF_ADULTS: [ADULT_NO_USER]}, CONF_ADULTS, "adult_without_user"),
    ],
)
async def test_user_errors(
    hass: HomeAssistant,
    mealie_entry: MockConfigEntry,
    overrides: dict,
    field: str,
    error: str,
) -> None:
    """Ungültige Eingaben zeigen den Fehler am richtigen Feld und lassen sich korrigieren."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _user_input(mealie_entry, **overrides)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: error}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], _user_input(mealie_entry)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_validate_unknown_mealie_entry(hass: HomeAssistant) -> None:
    """Eine gelöschte Mealie-Integration wird erkannt (die Auswahl selbst lässt sie nicht zu)."""
    assert validate_mealie_entry(hass, "gibt-es-nicht") == "mealie_not_found"


@pytest.mark.usefixtures("mealie_entry")
async def test_mealie_not_loaded(hass: HomeAssistant) -> None:
    """Eine nicht geladene Mealie-Integration wird abgelehnt."""
    entry = MockConfigEntry(
        domain=MEALIE_DOMAIN, title="Mealie", state=ConfigEntryState.SETUP_RETRY
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], _user_input(entry))
    assert result["errors"] == {CONF_MEALIE_ENTRY_ID: "mealie_not_loaded"}


async def test_single_instance(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Es gibt nur ein MealWish."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_reconfigure(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Eine andere Mealie-Integration lässt sich wählen."""
    other = MockConfigEntry(domain=MEALIE_DOMAIN, title="Mealie 2", state=ConfigEntryState.LOADED)
    other.add_to_hass(hass)

    result = await config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_MEALIE_ENTRY_ID: other.entry_id}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_MEALIE_ENTRY_ID] == other.entry_id


def _options_input(**overrides) -> dict:
    return {
        CONF_KIDS: [KID_1],
        CONF_ADULTS: [ADULT_1],
        **DEFAULT_OPTIONS,
    } | overrides


async def test_options(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """„Konfigurieren“ speichert alle Werte als Ganzzahlen."""
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _options_input(
            **{
                CONF_MAX_WISHES: 5.0,
                CONF_MAX_QUICK: 4,
                CONF_TAG_QUICK: " Schnell ",
                CONF_QUICK_CRITERIA: ["tag", "duration"],
                CONF_QUICK_MINUTES: 25.0,
            }
        ),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options[CONF_KIDS] == [KID_1]
    assert config_entry.options[CONF_MAX_WISHES] == 5
    assert isinstance(config_entry.options[CONF_MAX_WISHES], int)
    assert config_entry.options[CONF_TAG_QUICK] == "Schnell"
    assert config_entry.options[CONF_QUICK_CRITERIA] == ["duration", "tag"]
    assert config_entry.options[CONF_QUICK_MINUTES] == 25
    assert config_entry.options[CONF_MAX_QUICK] == 4
    assert CONF_ABSENCE_FROM not in config_entry.options


@pytest.mark.parametrize(
    ("overrides", "field", "error"),
    [
        (
            {CONF_ABSENCE_FROM: "input_datetime.abwesenheit_von"},
            CONF_ABSENCE_TO,
            "absence_incomplete",
        ),
        ({CONF_TAG_QUICK: "  ", CONF_QUICK_CRITERIA: ["tag"]}, CONF_TAG_QUICK, "empty_tag"),
        ({CONF_QUICK_CRITERIA: []}, CONF_QUICK_CRITERIA, "no_quick_criteria"),
        ({CONF_MAX_WISHES: 3}, CONF_MAX_QUICK, "quick_above_max"),
        ({CONF_MEALIE_URL: "mealie:9000"}, CONF_MEALIE_URL, "invalid_url"),
        (
            {CONF_MEALIE_EXTERNAL_URL: "mealie.example.test"},
            CONF_MEALIE_EXTERNAL_URL,
            "invalid_url",
        ),
        (
            {CONF_MAX_WISHES: 2, CONF_MAX_QUICK: 2, CONF_MAX_ELABORATE: 3},
            CONF_MAX_ELABORATE,
            "elaborate_above_max",
        ),
    ],
)
async def test_options_errors(
    hass: HomeAssistant, config_entry: MockConfigEntry, overrides: dict, field: str, error: str
) -> None:
    """Widersprüchliche Einstellungen werden abgelehnt."""
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _options_input(**overrides)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: error}


async def test_options_tag_not_needed_for_duration(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Wird nur nach Dauer erkannt, darf der Tag leer bleiben."""
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _options_input(**{CONF_TAG_QUICK: "", CONF_QUICK_CRITERIA: ["duration"]})
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options[CONF_QUICK_CRITERIA] == ["duration"]


async def test_options_absence(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Beide Abwesenheits-Helfer werden übernommen."""
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _options_input(
            **{
                CONF_ABSENCE_FROM: "input_datetime.abwesenheit_von",
                CONF_ABSENCE_TO: "input_datetime.abwesenheit_bis",
            }
        ),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options[CONF_ABSENCE_TO] == "input_datetime.abwesenheit_bis"


async def test_options_mealie_url(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Die interne Mealie-Adresse wird ohne Schrägstrich am Ende gespeichert."""
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], _options_input(**{CONF_MEALIE_URL: "http://mealie.example.test:9000/"})
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options[CONF_MEALIE_URL] == "http://mealie.example.test:9000"


async def test_options_external_url(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Die externe Mealie-Adresse ist optional und wird ohne Schrägstrich gespeichert."""
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        _options_input(**{CONF_MEALIE_EXTERNAL_URL: "https://mealie.example.test/"}),
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options[CONF_MEALIE_EXTERNAL_URL] == "https://mealie.example.test"

    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], _options_input())
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_MEALIE_EXTERNAL_URL not in config_entry.options
