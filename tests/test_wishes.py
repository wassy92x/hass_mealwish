"""Tests für Wunschlisten, die Aktion wuenschen und wer was darf. Alle Daten sind erfunden."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.todo import TodoListEntityFeature
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mealwish.const import CONF_MAX_WISHES, DOMAIN
from custom_components.mealwish.manager import EVENT_TYPE
from custom_components.mealwish.models import PlannedMeal, PlanningState, Wish

from .conftest import KID_1, KID_2, NUDELN, POMMES, SCHNITZEL, SUPPE, FakeMealie, plan_item

LIST_1 = "todo.wishes_kind_eins"
LIST_2 = "todo.wishes_kind_zwei"


@pytest.fixture(autouse=True)
def plan_without_blocks(fake_mealie: FakeMealie) -> None:
    """Im Plan nur die Nudeln von vor 3 Tagen, damit Schnitzel und Suppe wünschbar sind."""
    fake_mealie.plan = fake_mealie.plan[:1]


async def _wish(hass: HomeAssistant, context: Context | None = None, **data: Any) -> str:
    await hass.services.async_call(DOMAIN, "wish", data, blocking=True, context=context)
    # Die Aktion antwortet nicht; der neue Wunsch steht als letzter im Speicher.
    (entry,) = hass.config_entries.async_loaded_entries(DOMAIN)
    return entry.runtime_data.store.state.wishes[-1].uid


async def _items(hass: HomeAssistant, entity_id: str) -> list[dict]:
    response = await hass.services.async_call(
        "todo", "get_items", {"entity_id": entity_id}, blocking=True, return_response=True
    )
    return response[entity_id]["items"]


async def _user_for(hass: HomeAssistant, person: str) -> Context:
    """Benutzer anlegen und mit der Person verknüpfen."""
    user = await hass.auth.async_create_user(person)
    state = hass.states.get(person)
    hass.states.async_set(person, state.state, {**state.attributes, "user_id": user.id})
    return Context(user_id=user.id)


async def test_lists_per_kid(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Je Kind eine Liste, die nur Löschen anbietet."""
    for entity_id in (LIST_1, LIST_2):
        state = hass.states.get(entity_id)
        assert state is not None
        assert state.state == "0"
        assert state.attributes["supported_features"] == TodoListEntityFeature.DELETE_TODO_ITEM


async def test_wish_appears_in_list(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Ein Wunsch erscheint als offener Eintrag mit Beilage in der Beschreibung."""
    uid = await _wish(hass, person=KID_1, recipe_id=SCHNITZEL, side_ids=POMMES)
    await hass.async_block_till_done()
    assert hass.states.get(LIST_1).state == "1"
    assert hass.states.get(LIST_2).state == "0"
    assert await _items(hass, LIST_1) == [
        {
            "uid": uid,
            "summary": "Schnitzel",
            "description": "mit Pommes",
            "status": "needs_action",
        }
    ]


async def test_rule_errors_are_translated(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Regelverstöße kommen als verständliche Meldung, nicht als Absturz."""
    with pytest.raises(ServiceValidationError) as err:
        await _wish(hass, person=KID_1, recipe_id=NUDELN)  # vor 3 Tagen gekocht
    assert err.value.translation_key == "recently_cooked"
    assert err.value.translation_placeholders["meal"] == "Nudeln mit Soße"

    with pytest.raises(ServiceValidationError) as err:
        await _wish(hass, person="person.erwachsener_eins", recipe_id=SCHNITZEL)
    assert err.value.translation_key == "unknown_kid"


async def test_withdraw_via_todo(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Löschen eines offenen Eintrags nimmt den Wunsch zurück."""
    uid = await _wish(hass, person=KID_1, recipe_id=SCHNITZEL)
    await hass.services.async_call(
        "todo", "remove_item", {"entity_id": LIST_1, "item": uid}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(LIST_1).state == "0"
    assert loaded_entry.runtime_data.store.state.wishes == []


async def test_deleted_recipe_stays_until_removed(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """In Mealie gelöscht: der Wunsch bleibt stehen, bis ihn jemand entfernt."""
    uid = await _wish(hass, person=KID_1, recipe_id=SCHNITZEL)
    fake_mealie.recipes = [r for r in fake_mealie.recipes if r["recipe_id"] != SCHNITZEL]
    await hass.services.async_call(DOMAIN, "refresh_catalog", blocking=True)
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(days=1, hours=1))
    await hass.async_block_till_done()

    (item,) = await _items(hass, LIST_1)
    assert (item["uid"], item["summary"], item["status"]) == (
        uid,
        "Nicht mehr in Mealie",
        "needs_action",
    )
    response = await hass.services.async_call(
        DOMAIN, "get_catalog", {}, blocking=True, return_response=True
    )
    (kid,) = [k for k in response["kids"] if k["person"] == KID_1]
    assert [w["meal"] for w in kid["wishes"]] == [SCHNITZEL]

    await hass.services.async_call(
        "todo", "remove_item", {"entity_id": LIST_1, "item": uid}, blocking=True
    )
    assert loaded_entry.runtime_data.store.state.wishes == []


@pytest.fixture
def stored_state(hass_storage: dict) -> PlanningState:
    """Ein offener, ein ohne Tag geplanter und ein gekochter Wunsch."""
    now = dt_util.now()
    state = PlanningState(
        wishes=[
            Wish("offen", KID_1, SUPPE, [], now - timedelta(days=2)),
            Wish("geplant", KID_1, NUDELN, [], now - timedelta(days=1)),
            Wish(
                "erfuellt",
                KID_1,
                SCHNITZEL,
                [POMMES],
                now - timedelta(days=20),
                fulfilled_on=(now - timedelta(days=10)).date(),
            ),
        ],
        planned=[PlannedMeal("p1", NUDELN, now)],
    )
    hass_storage[DOMAIN] = {"version": 1, "key": DOMAIN, "data": state.to_dict()}
    return state


@pytest.mark.usefixtures("stored_state")
async def test_open_wish_deletable_fulfilled_not(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Offene Wünsche lassen sich löschen, erfüllte (auch ohne Tag geplante) nicht."""
    items = await _items(hass, LIST_1)
    assert [(i["uid"], i["status"]) for i in items] == [
        ("offen", "needs_action"),
        ("geplant", "completed"),
        ("erfuellt", "completed"),
    ]
    assert items[2]["description"] == "mit Pommes"

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "todo", "remove_completed_items", {"entity_id": LIST_1}, blocking=True
        )
    assert err.value.translation_key == "wish_fulfilled"
    assert len(loaded_entry.runtime_data.store.state.wishes) == 3

    await hass.services.async_call(
        "todo", "remove_item", {"entity_id": LIST_1, "item": "offen"}, blocking=True
    )
    state = loaded_entry.runtime_data.store.state
    assert [w.uid for w in state.wishes] == ["geplant", "erfuellt"]


async def test_fulfilled_when_planned_in_mealie(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """In Mealie geplant: Wunsch erfüllt und gemeldet; dort gelöscht: wieder offen."""
    events = []
    hass.bus.async_listen(EVENT_TYPE, events.append)
    uid = await _wish(hass, person=KID_1, recipe_id=SUPPE)
    coordinator = loaded_entry.runtime_data.coordinator

    fake_mealie.plan.append(plan_item(700, today + timedelta(days=1), "lunch", SUPPE, "Suppe"))
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert [(i["uid"], i["status"]) for i in await _items(hass, LIST_1)] == [(uid, "completed")]
    assert [e.data["type"] for e in events] == ["wish_fulfilled"]
    assert events[0].data["person"] == KID_1
    # Der Wunsch ist erfüllt, das geplante Gericht zählt aber mit.
    assert hass.states.get("sensor.wishes_left_kind_eins").state == "6"
    assert hass.states.get("sensor.wishes_left_kind_zwei").state == "6"

    fake_mealie.plan.pop()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert [(i["uid"], i["status"]) for i in await _items(hass, LIST_1)] == [(uid, "needs_action")]
    assert hass.states.get("sensor.wishes_left_kind_eins").state == "6"
    assert loaded_entry.runtime_data.store.state.wishes[0].fulfilled_on is None


async def test_kid_account_only_for_self(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Ein Kind mit eigenem Konto wünscht und löscht nur für sich selbst."""
    kid = await _user_for(hass, KID_1)
    await _wish(hass, kid, person=KID_1, recipe_id=SCHNITZEL)

    with pytest.raises(ServiceValidationError) as err:
        await _wish(hass, kid, person=KID_2, recipe_id=SCHNITZEL)
    assert err.value.translation_key == "only_for_self"

    other = await _wish(hass, person=KID_2, recipe_id=SUPPE)
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "todo",
            "remove_item",
            {"entity_id": LIST_2, "item": other},
            blocking=True,
            context=kid,
        )
    assert err.value.translation_key == "not_own_wish"


async def test_shared_and_adult_users(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Der Küchen-Benutzer (ohne Person) und Erwachsene dürfen für jedes Kind wünschen."""
    kitchen = await hass.auth.async_create_user("Küche")
    adult = await _user_for(hass, "person.erwachsener_eins")
    await _wish(hass, Context(user_id=kitchen.id), person=KID_2, recipe_id=SCHNITZEL)
    await _wish(hass, adult, person=KID_2, recipe_id=SUPPE)
    assert len(loaded_entry.runtime_data.store.state.wishes) == 2


async def test_two_wishes_at_once(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Zwei gleichzeitige Wünsche überschreiben sich nicht und halten die Grenze ein."""
    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, CONF_MAX_WISHES: 1}
    )
    await hass.async_block_till_done()

    results = await asyncio.gather(
        _wish(hass, person=KID_1, recipe_id=SCHNITZEL),
        _wish(hass, person=KID_1, recipe_id=SUPPE),
        return_exceptions=True,
    )
    errors = [r for r in results if isinstance(r, ServiceValidationError)]
    assert len(errors) == 1
    assert errors[0].translation_key == "too_many_wishes"
    assert len(loaded_entry.runtime_data.store.state.wishes) == 1


async def test_nightly_clean_up(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Um 03:15 verschwinden erfüllte Wünsche, die älter als der Lernzeitraum sind."""
    old = dt_util.now() - timedelta(days=200)

    def add_old(draft: PlanningState) -> None:
        draft.wishes.append(Wish("alt", KID_1, SUPPE, [], old, fulfilled_on=old.date()))

    await loaded_entry.runtime_data.store.async_update(add_old)
    now = dt_util.now()
    target = now.replace(hour=3, minute=15, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    freezer.move_to(target + timedelta(seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert loaded_entry.runtime_data.store.state.wishes == []


async def test_wishes_left_sensor(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Je Kind ein Sensor mit freien Wünschen, davon einfach und aufwendig."""
    state = hass.states.get("sensor.wishes_left_kind_eins")
    assert state.state == "7"
    assert state.attributes["easy"] == 7
    assert state.attributes["elaborate"] == 2
    assert state.attributes["open"] == 0

    await _wish(hass, person=KID_1, recipe_id=SUPPE)
    state = hass.states.get("sensor.wishes_left_kind_eins")
    assert state.state == "6"
    assert state.attributes["elaborate"] == 1
    assert state.attributes["easy"] == 6
    assert hass.states.get("sensor.wishes_left_kind_zwei").state == "7"
    assert "fulfilled_recent" not in state.attributes


async def test_wishes_fulfilled_sensor(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Je Kind ein Messwert: erfüllt oder eingeplant im Zeitraum, von wie vielen."""
    state = hass.states.get("sensor.wishes_fulfilled_kind_eins")
    assert state.state == "0"
    assert state.attributes["state_class"] == "measurement"
    assert state.attributes["wished"] == 0
    assert state.attributes["days"] == 7

    await _wish(hass, person=KID_1, recipe_id=SUPPE)
    state = hass.states.get("sensor.wishes_fulfilled_kind_eins")
    assert (state.state, state.attributes["wished"]) == ("0", 1)

    # Erwachsene planen den Wunsch ohne Tag: beachtet.
    await hass.services.async_call(DOMAIN, "plan_meal", {"recipe_id": SUPPE}, blocking=True)
    await hass.async_block_till_done()
    state = hass.states.get("sensor.wishes_fulfilled_kind_eins")
    assert (state.state, state.attributes["wished"]) == ("1", 1)
    assert hass.states.get("sensor.wishes_fulfilled_kind_zwei").state == "0"
