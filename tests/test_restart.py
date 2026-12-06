"""Neustart nach Tagen ohne Home Assistant: Alles muss danach wieder zu Mealie passen.

Alle Daten sind frei erfunden.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mealwish.const import STORAGE_KEY, STORAGE_VERSION
from custom_components.mealwish.models import PlannedMeal, PlanningState, Wish
from custom_components.mealwish.rules import is_open

from .conftest import KID_1, NUDELN, FakeMealie, plan_item

LIST_1 = "todo.wishes_kind_eins"


def _at(day: date) -> datetime:
    return datetime.combine(day, time(12), dt_util.get_default_time_zone())


def _saved(hass_storage: dict, state: PlanningState) -> None:
    """Stand, wie ihn Home Assistant vor dem Ausschalten gespeichert hat."""
    hass_storage[STORAGE_KEY] = {
        "version": STORAGE_VERSION,
        "minor_version": 1,
        "key": STORAGE_KEY,
        "data": state.to_dict(),
    }


async def _start(hass: HomeAssistant, entry: MockConfigEntry) -> PlanningState:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data.store.state


def _wish(today: date, **extra: object) -> Wish:
    return Wish(
        uid="w1",
        person=KID_1,
        recipe_id=NUDELN,
        side_ids=[],
        created=_at(today - timedelta(days=10)),
        **extra,
    )


async def test_cooked_while_offline(
    hass: HomeAssistant,
    hass_storage: dict,
    fake_mealie: FakeMealie,
    config_entry: MockConfigEntry,
    people: None,
    today: date,
) -> None:
    """Während der Pause in Mealie eingetragen und gekocht: Der Wunsch gilt als erfüllt."""
    _saved(hass_storage, PlanningState(wishes=[_wish(today)]))
    fake_mealie.plan = [plan_item(50, today - timedelta(days=2), "lunch", NUDELN, "Nudeln")]

    state = await _start(hass, config_entry)

    (wish,) = state.wishes
    assert wish.fulfilled_on == today - timedelta(days=2)


async def test_old_plan_does_not_fulfil_newer_wish(
    hass: HomeAssistant,
    hass_storage: dict,
    fake_mealie: FakeMealie,
    config_entry: MockConfigEntry,
    people: None,
    today: date,
) -> None:
    """Ein Eintrag vor dem Wunsch erfüllt ihn nicht."""
    _saved(hass_storage, PlanningState(wishes=[_wish(today)]))
    fake_mealie.plan = [plan_item(50, today - timedelta(days=12), "lunch", NUDELN, "Nudeln")]

    state = await _start(hass, config_entry)

    assert state.wishes[0].fulfilled_on is None
    plan = config_entry.runtime_data.coordinator.data.plan
    assert is_open(state.wishes[0], state, plan)


async def test_past_wish_day_cleared_on_start(
    hass: HomeAssistant,
    hass_storage: dict,
    fake_mealie: FakeMealie,
    config_entry: MockConfigEntry,
    people: None,
    today: date,
) -> None:
    """Ein Wunschtag, der in der Pause vorbei ging, verschwindet gleich beim Start."""
    _saved(hass_storage, PlanningState(wishes=[_wish(today, day=today - timedelta(days=2))]))
    fake_mealie.plan = []

    state = await _start(hass, config_entry)

    assert state.wishes[0].day is None
    items = await hass.services.async_call(
        "todo", "get_items", {"entity_id": LIST_1}, blocking=True, return_response=True
    )
    assert "due" not in items[LIST_1]["items"][0]


async def test_planned_meal_cooked_while_offline(
    hass: HomeAssistant,
    hass_storage: dict,
    fake_mealie: FakeMealie,
    config_entry: MockConfigEntry,
    people: None,
    today: date,
) -> None:
    """Ein Gericht ohne Tag, das in der Pause gekocht wurde, ist erledigt."""
    meal = PlannedMeal("p1", NUDELN, _at(today - timedelta(days=5)), [])
    _saved(hass_storage, PlanningState(planned=[meal]))
    fake_mealie.plan = [plan_item(50, today - timedelta(days=1), "lunch", NUDELN, "Nudeln")]

    state = await _start(hass, config_entry)

    assert state.planned == []
