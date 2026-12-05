"""Tests für Fenster, Festlegen, Heute kochen, Streichen und Abgleich. Alle Daten sind erfunden."""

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
from homeassistant.util.yaml import load_yaml
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_mock_service,
)

from custom_components.wunschteller import device_trigger
from custom_components.wunschteller.const import (
    CONF_ABSENCE_FROM,
    CONF_ABSENCE_TO,
    DOMAIN,
)
from custom_components.wunschteller.manager import EVENT_TYPE
from custom_components.wunschteller.models import Origin, WishStatus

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

WINDOW = "todo.geplante_gerichte"
LIST_1 = "todo.wuensche_kind_eins"
BLUEPRINTS = pathlib.Path(__file__).parent.parent / "blueprints" / "automation" / "wunschteller"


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
    data = {"person": person, "rezept_id": recipe_id}
    if side:
        data["beilage_id"] = side
    response = await hass.services.async_call(
        DOMAIN, "wuenschen", data, blocking=True, return_response=True
    )
    return response["wunsch"]


async def _window(hass: HomeAssistant) -> list[dict]:
    response = await hass.services.async_call(
        "todo", "get_items", {"entity_id": WINDOW}, blocking=True, return_response=True
    )
    return response[WINDOW]["items"]


def _wish_state(entry: MockConfigEntry, uid: str) -> WishStatus:
    return next(w.status for w in entry.runtime_data.store.state.wishes if w.uid == uid)


def _lunches(fake: FakeMealie) -> list[tuple[date, str, str | None]]:
    return [(i["mealplan_date"], i["entry_type"], i["recipe"]["recipe_id"]) for i in fake.plan]


async def _kitchen(hass: HomeAssistant) -> Context:
    user = await hass.auth.async_create_user("Küche")
    return Context(user_id=user.id)


async def test_wish_enters_window(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Ein Wunsch rückt bei freiem Platz sofort ins Fenster, mit Herkunft und Ereignis."""
    events = async_capture_events(hass, EVENT_TYPE)
    await _wish(hass, KID_1, SCHNITZEL, POMMES)
    await hass.async_block_till_done()

    assert hass.states.get(WINDOW).state == "1"
    (item,) = await _window(hass)
    assert item["summary"] == "Schnitzel"
    assert item["description"] == "Wunsch: Mia (wartete 0 Tage); Beilage: Pommes (Mia)"
    assert [e.data["typ"] for e in events] == ["ins_fenster"]
    assert events[0].data["gericht"] == "Schnitzel"


async def test_cook_today(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Heute kochen trägt Hauptgericht und Beilage ein und erfüllt den Wunsch."""
    uid = await _wish(hass, KID_1, SCHNITZEL, POMMES)
    events = async_capture_events(hass, EVENT_TYPE)
    await _call(hass, f"{DOMAIN}.heute_kochen", rezept_id=SCHNITZEL, beilage_id=POMMES)
    await hass.async_block_till_done()

    assert _lunches(fake_mealie) == [(today, "lunch", SCHNITZEL), (today, "side", POMMES)]
    assert _wish_state(loaded_entry, uid) is WishStatus.FULFILLED
    assert await _window(hass) == []
    assert {"heute_gekocht", "wunsch_erfuellt"} <= {e.data["typ"] for e in events}
    sensor = next(
        s for s in hass.states.async_all("sensor") if s.entity_id.startswith("sensor.wunschteller")
    )
    assert sensor.state == "Schnitzel mit Pommes"


async def test_check_off_in_window(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Abhaken im Fenster heißt heute gekocht, mit der gewünschten Beilage."""
    await _wish(hass, KID_1, SCHNITZEL, POMMES)
    (item,) = await _window(hass)
    await _call(hass, "todo.update_item", entity_id=WINDOW, item=item["uid"], status="completed")
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == [(today, "lunch", SCHNITZEL), (today, "side", POMMES)]
    assert await _window(hass) == []


async def test_rename_in_window_rejected(
    hass: HomeAssistant, loaded_entry: MockConfigEntry
) -> None:
    """Gericht und Herkunft im Fenster lassen sich nicht umbenennen."""
    await _wish(hass, KID_1, NUDELN)
    (item,) = await _window(hass)
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "todo.update_item", entity_id=WINDOW, item=item["uid"], rename="Pizza")
    assert err.value.translation_key == "window_readonly"


async def test_only_adults(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Küchen-Benutzer und Kinder dürfen weder festlegen noch abhaken noch streichen."""
    await _wish(hass, KID_1, NUDELN)
    (item,) = await _window(hass)
    kitchen = await _kitchen(hass)
    calls = [
        (f"{DOMAIN}.festlegen", {"rezept_id": SUPPE}),
        (f"{DOMAIN}.heute_kochen", {"rezept_id": SUPPE}),
        ("todo.update_item", {"entity_id": WINDOW, "item": item["uid"], "status": "completed"}),
        ("todo.remove_item", {"entity_id": WINDOW, "item": item["uid"]}),
        (f"{DOMAIN}.verschieben", {"datum": "2026-12-06"}),
    ]
    for service, data in calls:
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, service, kitchen, **data)
        assert err.value.translation_key == "adults_only", service
    assert len(await _window(hass)) == 1


async def test_today_taken(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Steht für heute schon etwas in Mealie, werden Kochen und Abhaken abgelehnt."""
    await _wish(hass, KID_1, NUDELN)
    (item,) = await _window(hass)
    fake_mealie.plan.append(plan_item(1, today, "lunch", SUPPE, "Gemüsesuppe"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    for service, data in (
        (f"{DOMAIN}.heute_kochen", {"rezept_id": SCHNITZEL}),
        ("todo.update_item", {"entity_id": WINDOW, "item": item["uid"], "status": "completed"}),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, service, **data)
        assert err.value.translation_key == "today_taken"


async def test_mealie_unreachable_while_cooking(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Ist Mealie nicht erreichbar, bleibt in HA alles, wie es war."""
    uid = await _wish(hass, KID_1, NUDELN)
    window = await _window(hass)
    fake_mealie.error = "Zeitüberschreitung"
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, f"{DOMAIN}.heute_kochen", rezept_id=NUDELN)
    assert err.value.translation_key == "mealie_failed"
    assert _wish_state(loaded_entry, uid) is WishStatus.OPEN
    assert await _window(hass) == window


async def test_no_half_entry_in_mealie(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Scheitert die Beilage, wird das Hauptgericht in Mealie wieder entfernt."""
    fake_mealie.fail_entry_type = "side"
    with pytest.raises(ServiceValidationError):
        await _call(hass, f"{DOMAIN}.heute_kochen", rezept_id=SCHNITZEL, beilage_id=POMMES)
    assert fake_mealie.plan == []
    assert [c for c, _ in fake_mealie.calls if c == "delete_mealplan"] == ["delete_mealplan"]


async def test_fix_with_day_and_strike(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Festlegen mit Tag erfüllt den Wunsch; Streichen gibt ihn zurück."""
    uid = await _wish(hass, KID_1, SUPPE)
    day = today + timedelta(days=3)
    await _call(hass, f"{DOMAIN}.festlegen", rezept_id=SUPPE, datum=day.isoformat())
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == [(day, "lunch", SUPPE)]
    assert _wish_state(loaded_entry, uid) is WishStatus.FULFILLED
    assert all(i["summary"] != "Gemüsesuppe" for i in await _window(hass))

    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, f"{DOMAIN}.festlegen", rezept_id=NUDELN, datum=day.isoformat())
    assert err.value.translation_key == "day_taken"

    await _call(hass, f"{DOMAIN}.streichen", datum=day.isoformat())
    await hass.async_block_till_done()
    assert fake_mealie.plan == []
    assert _wish_state(loaded_entry, uid) is WishStatus.OPEN
    assert [i["summary"] for i in await _window(hass)] == ["Gemüsesuppe"]


async def test_move_to_other_day_and_back_to_list(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Verschieben nimmt Beilage und erfüllte Wünsche mit; ohne neuen Tag in die Liste."""
    uid = await _wish(hass, KID_1, SCHNITZEL, POMMES)
    day = today + timedelta(days=2)
    await _call(
        hass, f"{DOMAIN}.festlegen", rezept_id=SCHNITZEL, beilage_id=POMMES, datum=day.isoformat()
    )
    await hass.async_block_till_done()

    target = today + timedelta(days=4)
    await _call(hass, f"{DOMAIN}.verschieben", datum=day.isoformat(), nach=target.isoformat())
    await hass.async_block_till_done()
    assert sorted(_lunches(fake_mealie)) == [(target, "lunch", SCHNITZEL), (target, "side", POMMES)]
    assert _wish_state(loaded_entry, uid) is WishStatus.FULFILLED
    state = loaded_entry.runtime_data.store.state
    (link,) = state.plan_links
    assert link.day == target and uid in link.wish_uids

    # Ziel belegt, leerer Tag, Vergangenheit
    fake_mealie.plan.append(plan_item(50, day, "lunch", SUPPE, "Gemüsesuppe"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    for data, key in (
        ({"datum": target.isoformat(), "nach": day.isoformat()}, "day_taken"),
        ({"datum": (today + timedelta(days=5)).isoformat()}, "nothing_planned"),
        (
            {"datum": target.isoformat(), "nach": (today - timedelta(days=1)).isoformat()},
            "past_day",
        ),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, f"{DOMAIN}.verschieben", **data)
        assert err.value.translation_key == key

    # Ohne neuen Tag: zu den geplanten Gerichten; der Wunsch bleibt erfüllt.
    await _call(hass, f"{DOMAIN}.verschieben", datum=target.isoformat())
    await hass.async_block_till_done()
    assert all(i[2] != SCHNITZEL for i in _lunches(fake_mealie))
    state = loaded_entry.runtime_data.store.state
    entry = next(e for e in state.window if e.recipe_id == SCHNITZEL)
    assert entry.origin is Origin.FIXED
    assert entry.fixed_side_ids == [POMMES]
    assert uid in entry.wish_uids
    assert _wish_state(loaded_entry, uid) is WishStatus.FULFILLED
    assert not [link for link in state.plan_links if link.recipe_id == SCHNITZEL]

    # Löschen aus den geplanten Gerichten gibt den Wunsch zurück wie beim festen Gericht ohne Tag.
    await _call(hass, "todo.remove_item", entity_id=WINDOW, item=entry.uid)
    assert _wish_state(loaded_entry, uid) is WishStatus.OPEN


async def test_several_sides(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Beliebig viele Beilagen: im Wunsch, in Mealie je ein Eintrag, beim Verschieben alle."""
    uid = await _wish(hass, KID_1, SCHNITZEL)
    await hass.services.async_call(
        DOMAIN,
        "wuenschen",
        {"person": KID_1, "rezept_id": SCHNITZEL, "beilage_id": [POMMES, REIS], "ersetzt": uid},
        blocking=True,
        return_response=True,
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
        f"{DOMAIN}.festlegen",
        rezept_id=SCHNITZEL,
        beilage_id=[POMMES, REIS],
        datum=day.isoformat(),
    )
    await hass.async_block_till_done()
    assert sorted(_lunches(fake_mealie)) == sorted(
        [(day, "lunch", SCHNITZEL), (day, "side", POMMES), (day, "side", REIS)]
    )

    target = today + timedelta(days=4)
    await _call(hass, f"{DOMAIN}.verschieben", datum=day.isoformat(), nach=target.isoformat())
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
    await _call(hass, f"{DOMAIN}.festlegen", rezept_id=SUPPE, datum=day.isoformat())
    await _call(hass, f"{DOMAIN}.verschieben", datum=day.isoformat(), nach=today.isoformat())
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == [(today, "lunch", SUPPE)]
    assert [e.data["typ"] for e in events if e.data["typ"] == "heute_gekocht"] == ["heute_gekocht"]


async def test_move_from_past_day(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Ein Gericht von gestern lässt sich noch verschieben, auf einen Tag oder in die Liste."""
    yesterday = today - timedelta(days=1)
    fake_mealie.plan.append(plan_item(60, yesterday, "lunch", SUPPE, "Gemüsesuppe"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    target = today + timedelta(days=3)
    await _call(hass, f"{DOMAIN}.verschieben", datum=yesterday.isoformat(), nach=target.isoformat())
    await hass.async_block_till_done()
    assert _lunches(fake_mealie) == [(target, "lunch", SUPPE)]

    fake_mealie.plan.append(plan_item(61, yesterday, "lunch", SCHNITZEL, "Schnitzel"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await _call(hass, f"{DOMAIN}.verschieben", datum=yesterday.isoformat())
    await hass.async_block_till_done()
    assert all(i[2] != SCHNITZEL for i in _lunches(fake_mealie))
    entry = next(
        e for e in loaded_entry.runtime_data.store.state.window if e.recipe_id == SCHNITZEL
    )
    assert entry.origin is Origin.FIXED


async def test_fix_without_day(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Fest ohne Tag steht im Fenster; Löschen dort gibt den Wunsch zurück."""
    uid = await _wish(hass, KID_2, SUPPE)
    await _call(hass, f"{DOMAIN}.festlegen", rezept_id=SUPPE)
    (item,) = await _window(hass)
    assert item["description"] == "Fest (Erwachsene)"
    assert _wish_state(loaded_entry, uid) is WishStatus.FULFILLED

    await _call(hass, "todo.remove_item", entity_id=WINDOW, item=item["uid"])
    assert _wish_state(loaded_entry, uid) is WishStatus.OPEN
    # Der Wunsch ist wieder offen und rückt als Wunsch ins Fenster nach.
    (entry,) = loaded_entry.runtime_data.store.state.window
    assert entry.origin is Origin.WISH


async def test_fixed_without_day_gets_a_day(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Ein geplantes Gericht ohne Tag bekommt einen Tag; Beilage und Wunsch ziehen mit."""
    uid = await _wish(hass, KID_1, SCHNITZEL, POMMES)
    await _call(hass, f"{DOMAIN}.festlegen", rezept_id=SCHNITZEL, beilage_id=POMMES)
    day = today + timedelta(days=2)
    await _call(
        hass, f"{DOMAIN}.festlegen", rezept_id=SCHNITZEL, beilage_id=POMMES, datum=day.isoformat()
    )
    await hass.async_block_till_done()
    assert sorted(_lunches(fake_mealie)) == [(day, "lunch", SCHNITZEL), (day, "side", POMMES)]
    state = loaded_entry.runtime_data.store.state
    assert not [e for e in state.window if e.recipe_id == SCHNITZEL]
    assert _wish_state(loaded_entry, uid) is WishStatus.FULFILLED
    (link,) = state.plan_links
    assert uid in link.wish_uids


async def test_strike_wish_in_window(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Ein gestrichener Kinderwunsch bleibt offen, kommt aber nicht gleich wieder hinein."""
    uid = await _wish(hass, KID_1, NUDELN)
    (item,) = await _window(hass)
    await _call(hass, "todo.remove_item", entity_id=WINDOW, item=item["uid"])
    assert await _window(hass) == []
    assert _wish_state(loaded_entry, uid) is WishStatus.OPEN


async def test_deleted_directly_in_mealie(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Löscht jemand das Gericht direkt in Mealie, kommt der Wunsch zurück."""
    uid = await _wish(hass, KID_1, SUPPE)
    await _call(
        hass, f"{DOMAIN}.festlegen", rezept_id=SUPPE, datum=(today + timedelta(days=2)).isoformat()
    )
    fake_mealie.plan.clear()
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _wish_state(loaded_entry, uid) is WishStatus.OPEN


async def test_entered_directly_in_mealie(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie, today: date
) -> None:
    """Trägt jemand ein Gericht direkt in Mealie ein, zählt es wie Festlegen mit Tag."""
    uid = await _wish(hass, KID_1, SUPPE)
    fake_mealie.plan.append(plan_item(500, today + timedelta(days=1), "lunch", SUPPE, "Suppe"))
    await loaded_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _wish_state(loaded_entry, uid) is WishStatus.FULFILLED
    assert await _window(hass) == []


async def test_dish_deleted_in_mealie(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Wird ein fest geplantes Gericht in Mealie gelöscht, verschwindet es aus dem Fenster."""
    uid = await _wish(hass, KID_1, SUPPE)
    await _call(hass, f"{DOMAIN}.festlegen", rezept_id=SUPPE)
    fake_mealie.recipes = [r for r in fake_mealie.recipes if r["recipe_id"] != SUPPE]
    assert await hass.config_entries.async_reload(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert await _window(hass) == []
    assert _wish_state(loaded_entry, uid) is WishStatus.OPEN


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
    assert {t["type"] for t in triggers} == {"ins_fenster", "wunsch_erfuellt", "heute_gekocht"}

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
                    "type": "heute_gekocht",
                },
                "actions": {"action": "test.automation"},
            }
        },
    )
    await _call(hass, f"{DOMAIN}.heute_kochen", rezept_id=NUDELN)
    await hass.async_block_till_done()
    assert len(calls) == 1


@pytest.mark.parametrize("name", ["gericht_geplant", "erinnerung", "ansage"])
def test_blueprints_are_valid(name: str) -> None:
    """Die mitgelieferten Blaupausen lassen sich laden."""
    blueprint = Blueprint(
        load_yaml(BLUEPRINTS / f"{name}.yaml"),
        expected_domain="automation",
        schema=AUTOMATION_BLUEPRINT_SCHEMA,
    )
    assert blueprint.name.startswith("Wunschteller")


async def test_kid_and_adult_names(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Ein Erwachsener mit Konto darf kochen."""
    user = await hass.auth.async_create_user("Erwachsener")
    state = hass.states.get(ADULT_1)
    hass.states.async_set(ADULT_1, state.state, {**state.attributes, "user_id": user.id})
    await _call(hass, f"{DOMAIN}.heute_kochen", Context(user_id=user.id), rezept_id=NUDELN)
