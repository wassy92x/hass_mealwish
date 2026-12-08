"""Tests für Planen mit und ohne Tag, Heute kochen, Streichen und Verschieben.

Alle Daten sind erfunden.
"""

from __future__ import annotations

import pathlib
from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint.models import Blueprint
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_mock_service,
)

from custom_components.mealwish import device_trigger
from custom_components.mealwish.const import CONF_ABSENCE_FROM, CONF_ABSENCE_TO, DOMAIN
from custom_components.mealwish.manager import EVENT_TYPE
from custom_components.mealwish.models import Wish
from custom_components.mealwish.rules import is_open, scheduled_on

from .conftest import (
    ADULT_1,
    KID_1,
    KID_2,
    NUDELN,
    POMMES,
    REIS,
    SCHNITZEL,
    SUPPE,
    FakeMealie,
    plan_item,
)

PLANNED = "todo.planned_meals"
LIST_1 = "todo.wishes_kind_eins"
BLUEPRINTS = pathlib.Path(__file__).parent.parent / "blueprints" / "automation" / "mealwish"


@pytest.fixture(autouse=True)
def empty_plan(fake_mealie: FakeMealie) -> None:
    """Leerer Essensplan: heute frei, nichts gesperrt."""
    fake_mealie.plan = []


async def _call(
    hass: HomeAssistant, service: str, context: Context | None = None, **data: Any
) -> Any:
    domain, _, name = service.partition(".")
    return await hass.services.async_call(domain, name, data, blocking=True, context=context)


async def _wish(hass: HomeAssistant, person: str, recipe_id: str, side: str | None = None) -> str:
    data = {"person": person, "recipe_id": recipe_id}
    if side:
        data["side_ids"] = side
    await hass.services.async_call(DOMAIN, "wish", data, blocking=True)
    # Die Aktion antwortet nicht; der neue Wunsch steht als letzter im Speicher.
    (entry,) = hass.config_entries.async_loaded_entries(DOMAIN)
    return entry.runtime_data.store.state.wishes[-1].uid


async def _planned(hass: HomeAssistant) -> list[dict]:
    response = await hass.services.async_call(
        "todo", "get_items", {"entity_id": PLANNED}, blocking=True, return_response=True
    )
    return response[PLANNED]["items"]


def _open(entry: MockConfigEntry, uid: str) -> bool:
    state = entry.runtime_data.store.state
    wish = next(w for w in state.wishes if w.uid == uid)
    return is_open(wish, state, entry.runtime_data.coordinator.data.plan)


def _lunches(fake: FakeMealie) -> list[tuple[date, str, str | None]]:
    return [(i["mealplan_date"], i["entry_type"], i["recipe"]["recipe_id"]) for i in fake.plan]


async def _kitchen(hass: HomeAssistant) -> Context:
    user = await hass.auth.async_create_user("Küche")
    return Context(user_id=user.id)


async def test_wish_is_not_planned_automatically(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Ein Wunsch bleibt ein Wunsch; nichts wird automatisch geplant."""
    events = async_capture_events(hass, EVENT_TYPE)
    await _wish(hass, KID_1, SCHNITZEL, POMMES)
    await hass.async_block_till_done()
    assert hass.states.get(PLANNED).state == "0"
    assert events == []


async def test_plan_without_day(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Ohne Tag geplant: in der Liste, Wunsch erfüllt; gestrichen: Wunsch wieder offen."""
    uid = await _wish(hass, KID_2, SCHNITZEL, POMMES)
    events = async_capture_events(hass, EVENT_TYPE)
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SCHNITZEL, side_ids=POMMES)
    await hass.async_block_till_done()
    (item,) = await _planned(hass)
    assert (item["summary"], item["description"]) == ("Schnitzel", "mit Pommes")
    assert not _open(loaded_entry, uid)
    assert sorted(e.data["type"] for e in events) == ["meal_planned", "wish_fulfilled"]

    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SCHNITZEL)
    assert err.value.translation_key == "already_fixed"

    await _call(hass, "todo.remove_item", entity_id=PLANNED, item=item["uid"])
    assert await _planned(hass) == []
    assert _open(loaded_entry, uid)


async def test_cook_today(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Heute kochen trägt Hauptgericht und Beilage ein und erfüllt den Wunsch."""
    uid = await _wish(hass, KID_1, SCHNITZEL, POMMES)
    events = async_capture_events(hass, EVENT_TYPE)
    await _call(hass, f"{DOMAIN}.cook_today", recipe_id=SCHNITZEL, side_ids=POMMES)
    await hass.async_block_till_done()

    assert _lunches(fake_mealie) == [(today, "lunch", SCHNITZEL), (today, "side", POMMES)]
    assert not _open(loaded_entry, uid)
    assert sorted(e.data["type"] for e in events) == ["cooked_today", "wish_fulfilled"]
    sensor = hass.states.get("sensor.mealwish_meal_today")
    assert sensor.state == "Schnitzel mit Pommes"


async def test_check_off_planned(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Abhaken in der Liste heißt heute gekocht, mit den geplanten Beilagen."""
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SCHNITZEL, side_ids=POMMES)
    (item,) = await _planned(hass)
    await _call(hass, "todo.update_item", entity_id=PLANNED, item=item["uid"], status="completed")
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == [(today, "lunch", SCHNITZEL), (today, "side", POMMES)]
    assert await _planned(hass) == []
    assert loaded_entry.runtime_data.store.state.planned == []


async def test_rename_planned_rejected(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Geplante Gerichte lassen sich nicht umbenennen."""
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=NUDELN)
    (item,) = await _planned(hass)
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "todo.update_item", entity_id=PLANNED, item=item["uid"], rename="Pizza")
    assert err.value.translation_key == "window_readonly"


async def test_only_adults(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Küchen-Benutzer und Kinder dürfen weder planen noch abhaken noch streichen."""
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=NUDELN)
    (item,) = await _planned(hass)
    kitchen = await _kitchen(hass)
    calls = [
        (f"{DOMAIN}.plan_meal", {"recipe_id": SUPPE}),
        (f"{DOMAIN}.cook_today", {"recipe_id": SUPPE}),
        ("todo.update_item", {"entity_id": PLANNED, "item": item["uid"], "status": "completed"}),
        ("todo.remove_item", {"entity_id": PLANNED, "item": item["uid"]}),
        (f"{DOMAIN}.move_meal", {"date": "2026-12-06"}),
    ]
    for service, data in calls:
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, service, kitchen, **data)
        assert err.value.translation_key == "adults_only", service
    assert len(await _planned(hass)) == 1


async def test_today_taken(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Steht für heute schon etwas in Mealie, werden Kochen und Abhaken abgelehnt."""
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=NUDELN)
    (item,) = await _planned(hass)
    fake_mealie.plan.append(plan_item(1, today, "lunch", SUPPE, "Gemüsesuppe"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    for service, data in (
        (f"{DOMAIN}.cook_today", {"recipe_id": SCHNITZEL}),
        ("todo.update_item", {"entity_id": PLANNED, "item": item["uid"], "status": "completed"}),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, service, **data)
        assert err.value.translation_key == "today_taken"


async def test_mealie_unreachable_while_cooking(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Ist Mealie nicht erreichbar, bleibt in HA alles, wie es war."""
    uid = await _wish(hass, KID_1, NUDELN)
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SUPPE)
    planned = await _planned(hass)
    fake_mealie.error = "Zeitüberschreitung"
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, f"{DOMAIN}.cook_today", recipe_id=NUDELN)
    assert err.value.translation_key == "mealie_failed"
    assert _open(loaded_entry, uid)
    assert await _planned(hass) == planned


async def test_no_half_entry_in_mealie(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Scheitert die Beilage, wird das Hauptgericht in Mealie wieder entfernt."""
    fake_mealie.fail_entry_type = "side"
    with pytest.raises(ServiceValidationError):
        await _call(hass, f"{DOMAIN}.cook_today", recipe_id=SCHNITZEL, side_ids=POMMES)
    assert fake_mealie.plan == []
    assert [c for c, _ in fake_mealie.calls if c == "delete_mealplan"] == ["delete_mealplan"]


async def test_plan_with_day_and_strike(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Planen mit Tag erfüllt den Wunsch; Streichen macht ihn wieder offen."""
    uid = await _wish(hass, KID_1, SUPPE)
    day = today + timedelta(days=3)
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SUPPE, date=day.isoformat())
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == [(day, "lunch", SUPPE)]
    assert not _open(loaded_entry, uid)

    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=NUDELN, date=day.isoformat())
    assert err.value.translation_key == "day_taken"

    await _call(hass, f"{DOMAIN}.clear_day", date=day.isoformat())
    await hass.async_block_till_done()
    assert fake_mealie.plan == []
    assert _open(loaded_entry, uid)
    assert await _planned(hass) == []


async def test_move_to_other_day_and_back_to_list(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Verschieben nimmt die Beilage mit; ohne neuen Tag kommt das Gericht in die Liste."""
    uid = await _wish(hass, KID_1, SCHNITZEL, POMMES)
    day = today + timedelta(days=2)
    await _call(
        hass, f"{DOMAIN}.plan_meal", recipe_id=SCHNITZEL, side_ids=POMMES, date=day.isoformat()
    )
    await hass.async_block_till_done()

    target = today + timedelta(days=4)
    await _call(hass, f"{DOMAIN}.move_meal", date=day.isoformat(), new_date=target.isoformat())
    await hass.async_block_till_done()
    assert sorted(_lunches(fake_mealie)) == [(target, "lunch", SCHNITZEL), (target, "side", POMMES)]
    assert not _open(loaded_entry, uid)

    # Ziel belegt, leerer Tag
    fake_mealie.plan.append(plan_item(50, day, "lunch", SUPPE, "Gemüsesuppe"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    for data, key in (
        ({"date": target.isoformat(), "new_date": day.isoformat()}, "day_taken"),
        ({"date": (today + timedelta(days=5)).isoformat()}, "nothing_planned"),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, f"{DOMAIN}.move_meal", **data)
        assert err.value.translation_key == key

    # Ohne neuen Tag: zu den geplanten Gerichten; der Wunsch bleibt erfüllt.
    await _call(hass, f"{DOMAIN}.move_meal", date=target.isoformat())
    await hass.async_block_till_done()
    assert all(i[2] != SCHNITZEL for i in _lunches(fake_mealie))
    (meal,) = loaded_entry.runtime_data.store.state.planned
    assert (meal.recipe_id, meal.side_ids) == (SCHNITZEL, [POMMES])
    assert not _open(loaded_entry, uid)

    # Streichen aus der Liste macht den Wunsch wieder offen.
    await _call(hass, "todo.remove_item", entity_id=PLANNED, item=meal.uid)
    assert _open(loaded_entry, uid)


async def test_several_sides(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Beliebig viele Beilagen: im Wunsch, in Mealie je ein Eintrag, beim Verschieben alle."""
    uid = await _wish(hass, KID_1, SCHNITZEL)
    await hass.services.async_call(
        DOMAIN,
        "wish",
        {"person": KID_1, "recipe_id": SCHNITZEL, "side_ids": [POMMES, REIS], "replaces": uid},
        blocking=True,
    )
    (wish,) = [w for w in loaded_entry.runtime_data.store.state.wishes if w.person == KID_1]
    assert wish.side_ids == [POMMES, REIS]
    items = await hass.services.async_call(
        "todo", "get_items", {"entity_id": LIST_1}, blocking=True, return_response=True
    )
    assert items[LIST_1]["items"][0]["description"] == "mit Pommes und Reis"

    day = today + timedelta(days=2)
    await _call(
        hass,
        f"{DOMAIN}.plan_meal",
        recipe_id=SCHNITZEL,
        side_ids=[POMMES, REIS],
        date=day.isoformat(),
    )
    await hass.async_block_till_done()
    assert sorted(_lunches(fake_mealie)) == sorted(
        [(day, "lunch", SCHNITZEL), (day, "side", POMMES), (day, "side", REIS)]
    )

    target = today + timedelta(days=4)
    await _call(hass, f"{DOMAIN}.move_meal", date=day.isoformat(), new_date=target.isoformat())
    await hass.async_block_till_done()
    assert sorted(_lunches(fake_mealie)) == sorted(
        [(target, "lunch", SCHNITZEL), (target, "side", POMMES), (target, "side", REIS)]
    )


async def test_move_to_today_counts_as_cooked(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Auf heute verschoben zählt wie heute gekocht."""
    events = async_capture_events(hass, EVENT_TYPE)
    day = today + timedelta(days=1)
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SUPPE, date=day.isoformat())
    await _call(hass, f"{DOMAIN}.move_meal", date=day.isoformat(), new_date=today.isoformat())
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == [(today, "lunch", SUPPE)]
    assert [e.data["type"] for e in events if e.data["type"] == "cooked_today"] == ["cooked_today"]


async def test_move_from_past_day(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Ein Gericht von gestern lässt sich noch verschieben, auf einen Tag oder in die Liste."""
    yesterday = today - timedelta(days=1)
    fake_mealie.plan.append(plan_item(60, yesterday, "lunch", SUPPE, "Gemüsesuppe"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    target = today + timedelta(days=3)
    await _call(
        hass, f"{DOMAIN}.move_meal", date=yesterday.isoformat(), new_date=target.isoformat()
    )
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == [(target, "lunch", SUPPE)]

    fake_mealie.plan.append(plan_item(61, yesterday, "lunch", SCHNITZEL, "Schnitzel"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await _call(hass, f"{DOMAIN}.move_meal", date=yesterday.isoformat())
    await hass.async_block_till_done()
    assert all(i[2] != SCHNITZEL for i in _lunches(fake_mealie))
    assert [m.recipe_id for m in loaded_entry.runtime_data.store.state.planned] == [SCHNITZEL]


async def test_move_past_day_recomputes_cooked_day(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Verschiebt man einen vergangenen Tag, gilt der gemerkte Kochtag nicht mehr."""
    yesterday = today - timedelta(days=1)
    store = loaded_entry.runtime_data.store
    # Wunsch von vor fünf Tagen; das nächtliche Aufräumen hat gestern als Kochtag gemerkt.
    wish = Wish(
        "w-old",
        KID_1,
        SUPPE,
        [],
        dt_util.now() - timedelta(days=5),
        fulfilled_on=yesterday,
    )
    await store.async_update(lambda draft: draft.wishes.append(wish))
    fake_mealie.plan.append(plan_item(70, yesterday, "lunch", SUPPE, "Gemüsesuppe"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    # Erledigt in der To-do-Liste, mit dem Kochtag als Zeitpunkt.
    items = await _call_items(hass, LIST_1)
    assert items[0]["status"] == "completed"
    assert items[0]["completed"] == dt_util.start_of_local_day(yesterday).isoformat()

    target = today + timedelta(days=2)
    await _call(
        hass, f"{DOMAIN}.move_meal", date=yesterday.isoformat(), new_date=target.isoformat()
    )
    await hass.async_block_till_done()

    (stored,) = store.state.wishes
    assert stored.fulfilled_on is None
    plan = loaded_entry.runtime_data.coordinator.data.plan
    assert scheduled_on(stored, plan) == target
    # Weiter erledigt, weil eingeplant, aber noch nicht gekocht: kein Zeitpunkt.
    items = await _call_items(hass, LIST_1)
    assert items[0]["status"] == "completed"
    assert items[0].get("completed") is None


async def _call_items(hass: HomeAssistant, entity_id: str) -> list[dict]:
    response = await hass.services.async_call(
        "todo", "get_items", {"entity_id": entity_id}, blocking=True, return_response=True
    )
    return response[entity_id]["items"]


async def test_planned_gets_a_day(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Ein geplantes Gericht ohne Tag bekommt einen Tag; der Wunsch bleibt erfüllt."""
    uid = await _wish(hass, KID_1, SCHNITZEL, POMMES)
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SCHNITZEL, side_ids=POMMES)
    day = today + timedelta(days=2)
    await _call(
        hass, f"{DOMAIN}.plan_meal", recipe_id=SCHNITZEL, side_ids=POMMES, date=day.isoformat()
    )
    await hass.async_block_till_done()
    assert sorted(_lunches(fake_mealie)) == [(day, "lunch", SCHNITZEL), (day, "side", POMMES)]
    assert loaded_entry.runtime_data.store.state.planned == []
    assert not _open(loaded_entry, uid)


async def test_changed_directly_in_mealie(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Direkt in Mealie eingetragen: Wunsch erfüllt, Gericht ohne Tag erledigt; gelöscht: offen."""
    uid = await _wish(hass, KID_1, SUPPE)
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SCHNITZEL)
    fake_mealie.plan += [
        plan_item(500, today + timedelta(days=1), "lunch", SUPPE, "Suppe"),
        plan_item(501, today + timedelta(days=2), "lunch", SCHNITZEL, "Schnitzel"),
    ]
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    assert not _open(loaded_entry, uid)
    assert await _planned(hass) == []

    fake_mealie.plan.clear()
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _open(loaded_entry, uid)
    assert [i["summary"] for i in await _planned(hass)] == ["Schnitzel"]


async def test_absence(hass: HomeAssistant, loaded_entry: MockConfigEntry, today: date) -> None:
    """Tage im Abwesenheitszeitraum aus den Datums-Helfern werden erkannt."""
    hass.states.async_set("input_datetime.weg_von", (today + timedelta(days=1)).isoformat())
    hass.states.async_set("input_datetime.weg_bis", (today + timedelta(days=3)).isoformat())
    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            **loaded_entry.options,
            CONF_ABSENCE_FROM: "input_datetime.weg_von",
            CONF_ABSENCE_TO: "input_datetime.weg_bis",
        },
    )
    await hass.async_block_till_done()
    days = loaded_entry.runtime_data.manager.absent_days()
    assert days == {today + timedelta(days=i) for i in (1, 2, 3)}


async def test_device_trigger(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """„Heute gekocht“ steht als Auslöser des Geräts zur Wahl und löst aus."""
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), loaded_entry.entry_id)
    triggers = await device_trigger.async_get_triggers(hass, device.id)
    assert {t["type"] for t in triggers} == {"meal_planned", "wish_fulfilled", "cooked_today"}

    calls = async_mock_service(hass, "test", "automation")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "triggers": {
                    "trigger": "device",
                    "domain": DOMAIN,
                    "device_id": device.id,
                    "type": "cooked_today",
                },
                "actions": {"action": "test.automation"},
            }
        },
    )
    await _call(hass, f"{DOMAIN}.cook_today", recipe_id=NUDELN)
    await hass.async_block_till_done()
    assert len(calls) == 1


@pytest.mark.parametrize("name", ["meal_planned", "reminder", "announcement"])
def test_blueprints_are_valid(name: str) -> None:
    """Die mitgelieferten Blaupausen lassen sich laden."""
    blueprint = Blueprint(
        load_yaml(BLUEPRINTS / f"{name}.yaml"),
        expected_domain="automation",
        schema=AUTOMATION_BLUEPRINT_SCHEMA,
    )
    assert blueprint.name.startswith("MealWish")


async def test_kid_and_adult_names(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Ein Erwachsener mit Konto darf kochen."""
    user = await hass.auth.async_create_user("Erwachsener")
    state = hass.states.get(ADULT_1)
    hass.states.async_set(ADULT_1, state.state, {**state.attributes, "user_id": user.id})
    await _call(hass, f"{DOMAIN}.cook_today", Context(user_id=user.id), recipe_id=NUDELN)


async def test_day_set_in_mealie_then_struck_or_moved(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Ohne Tag geplant, Tag direkt in Mealie: Streichen entfernt es ganz, Verschieben geht."""
    day = today + timedelta(days=2)
    for strike in (True, False):
        await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SCHNITZEL, side_ids=POMMES)
        fake_mealie.plan = [plan_item(800, day, "lunch", SCHNITZEL, "Schnitzel")]
        await loaded_entry.runtime_data.coordinator.async_refresh()
        assert await _planned(hass) == []

        if strike:
            await _call(hass, f"{DOMAIN}.clear_day", date=day.isoformat())
            assert fake_mealie.plan == []
            assert await _planned(hass) == []
            assert loaded_entry.runtime_data.store.state.planned == []
        else:
            await _call(hass, f"{DOMAIN}.move_meal", date=day.isoformat())
            (item,) = await _planned(hass)
            assert item["summary"] == "Schnitzel"
            assert len(loaded_entry.runtime_data.store.state.planned) == 1


def _store(entry: MockConfigEntry):
    return entry.runtime_data.store.state


async def test_move_to_past_day_keeps_wish(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Vorgezogen und gestern gekocht: der Wunsch bleibt erfüllt, auch vor seinem eigenen Tag."""
    uid = await _wish(hass, KID_1, SCHNITZEL)
    later = today + timedelta(days=3)
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SCHNITZEL, date=later.isoformat())
    await hass.async_block_till_done()
    # Das Geplante zählt für alle Kinder.
    assert hass.states.get("sensor.wishes_left_kind_zwei").state == "6"

    yesterday = today - timedelta(days=1)
    await _call(hass, f"{DOMAIN}.move_meal", date=later.isoformat(), new_date=yesterday.isoformat())
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == [(yesterday, "lunch", SCHNITZEL)]
    (wish,) = _store(loaded_entry).wishes
    assert wish.uid == uid
    assert wish.fulfilled_on == yesterday
    assert not _open(loaded_entry, uid)
    # Gegessen: es zählt nicht mehr als geplant, aber als erfüllt.
    assert hass.states.get("sensor.wishes_left_kind_zwei").state == "7"
    assert hass.states.get("sensor.wishes_fulfilled_kind_eins").state == "1"

    # Ein belegter vergangener Tag wird abgelehnt.
    fake_mealie.plan.append(plan_item(80, today + timedelta(days=2), "lunch", SUPPE, "Gemüsesuppe"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    with pytest.raises(ServiceValidationError) as err:
        await _call(
            hass,
            f"{DOMAIN}.move_meal",
            date=(today + timedelta(days=2)).isoformat(),
            new_date=yesterday.isoformat(),
        )
    assert err.value.translation_key == "day_taken"


async def test_planned_meal_cooked_on_past_day(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Ein geplantes Gericht ohne Tag gab es vor zwei Tagen: nachtragen."""
    uid = await _wish(hass, KID_1, SUPPE)
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SUPPE)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.wishes_left_kind_zwei").state == "6"

    day = today - timedelta(days=2)
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SUPPE, date=day.isoformat())
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == [(day, "lunch", SUPPE)]
    assert _store(loaded_entry).planned == []
    assert await _planned(hass) == []
    (wish,) = _store(loaded_entry).wishes
    assert (wish.uid, wish.fulfilled_on) == (uid, day)
    assert hass.states.get("sensor.wishes_left_kind_zwei").state == "7"


async def test_mark_cooked_without_day(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """„Gab es schon“: Wünsche erfüllt, aus den geplanten Gerichten, nichts in Mealie."""
    one = await _wish(hass, KID_1, SUPPE)
    two = await _wish(hass, KID_2, SUPPE)
    other = await _wish(hass, KID_1, NUDELN)
    await _call(hass, f"{DOMAIN}.plan_meal", recipe_id=SUPPE)
    await hass.async_block_till_done()

    kitchen = await hass.auth.async_create_user("Küche")
    with pytest.raises(ServiceValidationError):
        await _call(hass, f"{DOMAIN}.mark_cooked", Context(user_id=kitchen.id), recipe_id=SUPPE)

    await _call(hass, f"{DOMAIN}.mark_cooked", recipe_id=SUPPE)
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == []
    assert _store(loaded_entry).planned == []
    fulfilled = {w.uid: w.fulfilled_on for w in _store(loaded_entry).wishes}
    assert fulfilled == {one: today, two: today, other: None}
    assert not _open(loaded_entry, one)
    assert _open(loaded_entry, other)
    # Nichts mehr geplant: die freien Wünsche zählen nur noch die eigenen offenen.
    assert hass.states.get("sensor.wishes_left_kind_zwei").state == "7"
    assert hass.states.get("sensor.wishes_fulfilled_kind_zwei").state == "1"
