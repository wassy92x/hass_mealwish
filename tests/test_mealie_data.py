"""Tests für Abruf aus Mealie, Reparatur-Hinweise, Sensor und Aktion."""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mealwish.const import (
    CONF_CATALOG_TIME,
    CONF_UPDATE_MINUTES,
    DOMAIN,
    ISSUE_MEALIE_UNAVAILABLE,
    ISSUE_RECIPE_LIMIT,
    ISSUE_UNKNOWN_SIDE_TAGS,
)

from .conftest import NUDELN, POMMES, REIS, SCHNITZEL, SUPPE, FakeMealie, default_recipes


def _sensor_id(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_meal_today"
    )
    assert entity_id
    return entity_id


async def test_sensor_today(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Der Sensor zeigt das heutige Mittagessen mit Beilage und Bild."""
    state = hass.states.get(_sensor_id(hass, loaded_entry))
    assert state.state == "Schnitzel mit Pommes"
    assert state.attributes["planned"] is True
    assert state.attributes["meal"] == "Schnitzel"
    assert state.attributes["recipe_id"] == SCHNITZEL
    assert state.attributes["sides"] == "Pommes"
    assert state.attributes["side_recipe_ids"] == [POMMES]
    token = loaded_entry.runtime_data.image_tokens.current
    assert state.attributes["entity_picture"] == (
        f"/api/mealwish/image/{SCHNITZEL}/large?v=img2222&token={token}"
    )


async def test_sensor_nothing_planned(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_mealie: FakeMealie, people: None
) -> None:
    """Ohne Mittagessen heute ist der Zustand unbekannt."""
    fake_mealie.plan = []
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(_sensor_id(hass, config_entry))
    assert state.state == STATE_UNKNOWN
    assert state.attributes["planned"] is False
    assert "entity_picture" not in state.attributes


async def test_token_rotates(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Der Zugriffsschlüssel im Bild wechselt; der vorige bleibt noch eine Runde gültig."""
    entity_id = _sensor_id(hass, loaded_entry)
    tokens = loaded_entry.runtime_data.image_tokens
    old = tokens.current
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert tokens.current != old
    assert tokens.is_valid(old)
    assert tokens.current in hass.states.get(entity_id).attributes["entity_picture"]


async def test_mealie_calls(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Katalog mit Limit und Plan für Verlauf und kommende Tage über die Mealie-Integration."""
    calls = dict(fake_mealie.calls)
    mealie_id = loaded_entry.data["mealie_entry_id"]
    assert calls["get_recipes"] == {"config_entry_id": mealie_id, "result_limit": 500}
    assert calls["get_mealplan"]["config_entry_id"] == mealie_id
    assert calls["get_mealplan"]["start_date"] == today - timedelta(days=180)
    assert calls["get_mealplan"]["end_date"] == today + timedelta(days=30)


async def test_mealie_unavailable_issue(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Fällt Mealie aus, gibt es einen Reparatur-Hinweis, der danach von selbst verschwindet."""
    issues = ir.async_get(hass)
    coordinator = loaded_entry.runtime_data.coordinator
    entity_id = _sensor_id(hass, loaded_entry)

    fake_mealie.error = "Verbindung abgelehnt"
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    issue = issues.async_get_issue(DOMAIN, ISSUE_MEALIE_UNAVAILABLE)
    assert issue is not None
    assert issue.translation_placeholders == {"error": "Verbindung abgelehnt"}
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE

    fake_mealie.error = None
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, ISSUE_MEALIE_UNAVAILABLE) is None
    assert hass.states.get(entity_id).state == "Schnitzel mit Pommes"


async def test_setup_retries_when_mealie_fails(
    hass: HomeAssistant, config_entry: MockConfigEntry, fake_mealie: FakeMealie, people: None
) -> None:
    """Antwortet Mealie beim Start nicht, versucht HA es später erneut."""
    fake_mealie.error = "Zeitüberschreitung"
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_MEALIE_UNAVAILABLE) is not None


async def test_catalog_issues(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Beilagen-Tags ohne Rezept werden gemeldet, das Limit hier nicht."""
    issues = ir.async_get(hass)
    issue = issues.async_get_issue(DOMAIN, ISSUE_UNKNOWN_SIDE_TAGS)
    assert issue is not None
    assert "Kartoffelsalat" in issue.translation_placeholders["tags"]
    assert issues.async_get_issue(DOMAIN, ISSUE_RECIPE_LIMIT) is None


async def test_recipe_limit_issue(
    hass: HomeAssistant, config_entry: MockConfigEntry, people: None
) -> None:
    """Liefert Mealie genau so viele Rezepte wie angefragt, gibt es einen Hinweis."""
    with patch("custom_components.mealwish.coordinator.RECIPE_LIMIT", 5):
        assert await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_RECIPE_LIMIT) is not None


async def test_remove_deletes_issues(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Beim Entfernen der Integration verschwinden auch ihre Hinweise."""
    await hass.config_entries.async_remove(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_UNKNOWN_SIDE_TAGS) is None


async def test_catalog_fetched_daily(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    fake_mealie: FakeMealie,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Der Plan kommt alle 15 Minuten, der Katalog einmal täglich um 03:00."""

    def count(name: str) -> int:
        return sum(1 for call, _ in fake_mealie.calls if call == name)

    recipes, plans = count("get_recipes"), count("get_mealplan")
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert count("get_recipes") == recipes
    assert count("get_mealplan") > plans

    now = dt_util.now()
    three = now.replace(hour=3, minute=0, second=0, microsecond=0)
    if three <= now:
        three += timedelta(days=1)
    freezer.move_to(three)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert count("get_recipes") == recipes + 1


async def test_refresh_catalog(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Die Aktion holt Katalog und Plan sofort; ein neues Rezept steht danach im Katalog."""
    fake_mealie.recipes = [r for r in fake_mealie.recipes if r["recipe_id"] != NUDELN]
    await hass.services.async_call(DOMAIN, "refresh_catalog", blocking=True)
    before = {
        m.recipe_id for m in loaded_entry.runtime_data.coordinator.data.catalog.meals.values()
    }
    fake_mealie.recipes = default_recipes()
    calls = len(fake_mealie.calls)

    await hass.services.async_call(DOMAIN, "refresh_catalog", blocking=True)
    await hass.async_block_till_done()

    assert [name for name, _ in fake_mealie.calls[calls:]][:2] == ["get_recipes", "get_mealplan"]
    after = {m.recipe_id for m in loaded_entry.runtime_data.coordinator.data.catalog.meals.values()}
    assert after > before
    assert NUDELN in after - before


async def test_refresh_catalog_fails(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Ist Mealie nicht erreichbar, meldet die Aktion einen Fehler."""
    fake_mealie.error = "boom"
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(DOMAIN, "refresh_catalog", blocking=True)


async def test_custom_schedule(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    fake_mealie: FakeMealie,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Abstand des Abgleichs und Uhrzeit des Katalogs kommen aus den Optionen."""
    hass.config_entries.async_update_entry(
        loaded_entry,
        options={**loaded_entry.options, CONF_UPDATE_MINUTES: 60, CONF_CATALOG_TIME: "01:30:00"},
    )
    await hass.async_block_till_done()

    def count(name: str) -> int:
        return sum(1 for call, _ in fake_mealie.calls if call == name)

    recipes, plans = count("get_recipes"), count("get_mealplan")
    freezer.tick(timedelta(minutes=16))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert count("get_mealplan") == plans
    freezer.tick(timedelta(minutes=45))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert count("get_mealplan") > plans

    now = dt_util.now()
    at = now.replace(hour=1, minute=30, second=0, microsecond=0)
    if at <= now:
        at += timedelta(days=1)
    freezer.move_to(at)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert count("get_recipes") == recipes + 1


async def test_get_catalog(hass: HomeAssistant, loaded_entry: MockConfigEntry, today: date) -> None:
    """Die Aktion liefert Gerichte mit Sperren, Planung, Bildern und Beilagen."""
    response = await hass.services.async_call(
        DOMAIN, "get_catalog", blocking=True, return_response=True
    )
    assert response["today"] == today.isoformat()
    assert response["categories"] == ["Fleisch", "Pasta", "Suppe", "Vegetarisch"]
    meals = {meal["id"]: meal for meal in response["meals"]}
    assert [meal["name"] for meal in response["meals"]] == [
        "Gemüsesuppe",
        "Nudeln mit Soße",
        "Schnitzel",
    ]

    nudeln = meals[NUDELN]
    assert nudeln["quick"] is True
    assert nudeln["last_cooked"] == (today - timedelta(days=3)).isoformat()
    assert nudeln["blocked_until"] == (today + timedelta(days=11)).isoformat()
    assert nudeln["planned_on"] is None
    assert nudeln["image"] == f"/api/mealwish/image/{NUDELN}/small?v=img1111"
    assert nudeln["image_large"] == f"/api/mealwish/image/{NUDELN}/large?v=img1111"

    assert meals[SCHNITZEL]["sides"] == [POMMES, REIS]
    assert meals[SCHNITZEL]["blocked_until"] == (today + timedelta(days=14)).isoformat()
    # Abendessen zählt nicht als gekocht; das Mittagessen in zwei Tagen ist geplant.
    assert meals[SUPPE]["last_cooked"] is None
    assert meals[SUPPE]["planned_on"] == (today + timedelta(days=2)).isoformat()

    assert [side["name"] for side in response["sides"]] == ["Pommes", "Reis"]


async def test_get_catalog_not_loaded(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Ist die Integration entladen, gibt es eine verständliche Fehlermeldung."""
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "get_catalog", blocking=True, return_response=True)
    assert err.value.translation_key == "not_loaded"
