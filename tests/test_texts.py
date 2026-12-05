"""Tests für die Sprache der selbst gebauten Texte und die englischen Entitäts-IDs.

Alle Daten sind frei erfunden.
"""

from __future__ import annotations

from datetime import date

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wunschteller.const import DOMAIN
from custom_components.wunschteller.texts import join_names, language, short_day

from .conftest import KID_1, POMMES, REIS, SCHNITZEL, FakeMealie

LIST_1 = "todo.wuensche_kind_eins"


@pytest.fixture(autouse=True)
def german(hass: HomeAssistant) -> None:
    """Eine Sprache ohne eigene Texte: Es gilt Englisch."""
    hass.config.language = "fr"


@pytest.mark.parametrize(
    ("lang", "expected"),
    [("de", "de"), ("de-AT", "de"), ("en-GB", "en"), ("fr", "en"), (None, "en")],
)
def test_language_with_fallback(hass: HomeAssistant, lang: str | None, expected: str) -> None:
    """Regionale Varianten zählen zur Sprache; Unbekanntes fällt auf Englisch zurück."""
    hass.config.language = lang
    assert language(hass) == expected


def test_join_and_day(hass: HomeAssistant) -> None:
    """Aufzählung und kurzes Datum in beiden Sprachen."""
    day = date(2026, 12, 9)  # ein Mittwoch
    assert join_names(hass, ["A", "B", "C"]) == "A, B and C"
    assert short_day(hass, day) == "Wed 12/9"
    hass.config.language = "de"
    assert join_names(hass, ["A", None, "B"]) == "A und B"
    assert short_day(hass, day) == "Mi 9.12."


async def test_english_sensor_and_ids(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Der Sensor spricht Englisch; IDs sind englisch; alle Entitäten haben Gabel und Becher."""
    sensor = hass.states.get("sensor.wunschteller_meal_today")
    assert sensor is not None
    assert sensor.state == "Schnitzel with Pommes"
    assert hass.states.get("sensor.wishes_left_kind_eins") is not None
    for entity_id in (
        "sensor.wunschteller_meal_today",
        "sensor.wishes_left_kind_eins",
        LIST_1,
        "todo.geplante_gerichte",
    ):
        assert hass.states.get(entity_id).attributes["icon"] == "mdi:food-fork-drink"


@pytest.fixture
def empty_plan(fake_mealie: FakeMealie) -> None:
    """Leerer Essensplan: nichts gesperrt."""
    fake_mealie.plan = []


async def test_english_wish_text(
    hass: HomeAssistant, empty_plan: None, loaded_entry: MockConfigEntry
) -> None:
    """Die Beschreibung in der To-do-Liste ist englisch."""
    await hass.services.async_call(
        DOMAIN,
        "wuenschen",
        {"person": KID_1, "rezept_id": SCHNITZEL, "beilage_id": [POMMES, REIS]},
        blocking=True,
    )
    await hass.async_block_till_done()
    items = await hass.services.async_call(
        "todo", "get_items", {"entity_id": LIST_1}, blocking=True, return_response=True
    )
    assert items[LIST_1]["items"][0]["description"] == "with Pommes and Reis"
