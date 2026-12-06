"""Tests für Datenmodell und die eine Stelle für Änderungen."""

from __future__ import annotations

import asyncio
from datetime import date, datetime

import pytest
from homeassistant.core import HomeAssistant

from custom_components.mealwish.const import DOMAIN
from custom_components.mealwish.models import PlannedMeal, PlanningState, Wish
from custom_components.mealwish.store import PlanningStore

NOW = datetime(2026, 12, 5, 12, 0).astimezone()


def _full_state() -> PlanningState:
    return PlanningState(
        wishes=[
            Wish(uid="w1", person="person.a", recipe_id="r1", side_ids=["s1"], created=NOW),
            Wish(
                uid="w2",
                person="person.b",
                recipe_id="r1",
                side_ids=[],
                created=NOW,
                day=date(2026, 12, 7),
                fulfilled_on=date(2026, 12, 6),
            ),
        ],
        planned=[PlannedMeal(uid="p1", recipe_id="r3", created=NOW, side_ids=["s2"])],
    )


def _wish(uid: str) -> Wish:
    return Wish(uid=uid, person="person.a", recipe_id=uid, side_ids=[], created=NOW)


def test_roundtrip() -> None:
    """Speichern und Laden ergibt denselben Zustand."""
    state = _full_state()
    assert PlanningState.from_dict(state.to_dict()) == state
    assert PlanningState.from_dict(None) == PlanningState()


def test_remove_person() -> None:
    """Ein entferntes Kind verschwindet mit seinen Wünschen; Geplantes bleibt."""
    state = _full_state()
    state.remove_person("person.b")
    assert [wish.uid for wish in state.wishes] == ["w1"]
    assert [meal.uid for meal in state.planned] == ["p1"]


def test_older_store() -> None:
    """Ältere Stände: erfüllte Wünsche behalten ihren Tag, vom Fenster bleibt nur Festgelegtes."""
    data = {
        "wishes": [
            {
                "uid": "w1",
                "person": "person.a",
                "recipe_id": "r1",
                "side_id": "s1",
                "created": NOW.isoformat(),
                "status": "open",
            },
            {
                "uid": "w2",
                "person": "person.a",
                "recipe_id": "r2",
                "side_ids": [],
                "created": NOW.isoformat(),
                "status": "fulfilled",
                "fulfilled_at": datetime(2026, 12, 6, 9, 0).astimezone().isoformat(),
            },
        ],
        "wait_start": {"person.a": NOW.isoformat()},
        "window": [
            {
                "uid": "e1",
                "recipe_id": "r3",
                "origin": "fixed",
                "slot_type": "weekend",
                "created": NOW.isoformat(),
                "fixed_side_id": "s2",
            },
            {
                "uid": "e2",
                "recipe_id": "r4",
                "origin": "idea",
                "slot_type": "weekday",
                "created": NOW.isoformat(),
            },
        ],
        "suppressions": [],
        "plan_links": [],
    }
    state = PlanningState.from_dict(data)
    assert state.wishes[0].side_ids == ["s1"]
    assert state.wishes[0].fulfilled_on is None
    assert state.wishes[1].fulfilled_on == date(2026, 12, 6)
    assert state.planned == [PlannedMeal("e1", "r3", NOW, ["s2"])]
    assert set(state.to_dict()) == {"wishes", "planned"}


async def test_failed_change_keeps_state(hass: HomeAssistant, hass_storage: dict) -> None:
    """Wirft eine Änderung, bleibt alles wie vorher – im Speicher und auf der Platte."""
    store = PlanningStore(hass)
    await store.async_load()
    await store.async_update(lambda draft: draft.wishes.append(_wish("w1")))
    saved = dict(hass_storage[DOMAIN]["data"])

    def broken(draft: PlanningState) -> None:
        draft.wishes.clear()
        raise ValueError("Regel verletzt")

    with pytest.raises(ValueError):
        await store.async_update(broken)
    assert [wish.uid for wish in store.state.wishes] == ["w1"]
    assert hass_storage[DOMAIN]["data"] == saved


async def test_changes_run_one_after_another(hass: HomeAssistant) -> None:
    """Gleichzeitige Änderungen überschreiben sich nicht."""
    store = PlanningStore(hass)
    await store.async_load()

    async def add(uid: str) -> None:
        async def mutation(draft: PlanningState) -> None:
            await asyncio.sleep(0)  # z. B. ein Mealie-Aufruf
            draft.wishes.append(_wish(uid))

        await store.async_update(mutation)

    await asyncio.gather(*(add(f"w{i}") for i in range(10)))
    assert sorted(wish.uid for wish in store.state.wishes) == sorted(f"w{i}" for i in range(10))


async def test_listeners(hass: HomeAssistant) -> None:
    """Zuhörer werden nach jeder Änderung gerufen; ein fehlerhafter hält die anderen nicht auf."""
    store = PlanningStore(hass)
    await store.async_load()
    calls: list[str] = []

    def broken() -> None:
        raise RuntimeError("kaputt")

    store.async_add_listener(broken)
    remove = store.async_add_listener(lambda: calls.append("ok"))

    await store.async_update(lambda draft: draft.wishes.append(_wish("a")))
    assert calls == ["ok"]

    # Ohne Änderung wird weder geschrieben noch benachrichtigt.
    await store.async_update(lambda draft: None)
    assert calls == ["ok"]

    remove()
    await store.async_update(lambda draft: draft.wishes.append(_wish("b")))
    assert calls == ["ok"]
