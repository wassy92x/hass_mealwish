"""Tests für Datenmodell und die eine Stelle für Änderungen."""

from __future__ import annotations

import asyncio
from datetime import date, datetime

import pytest
from homeassistant.core import HomeAssistant

from custom_components.wunschteller.const import DOMAIN
from custom_components.wunschteller.models import (
    Origin,
    PlanLink,
    PlanningState,
    SideChoice,
    SlotType,
    Suppression,
    WindowEntry,
    Wish,
    WishStatus,
)
from custom_components.wunschteller.store import PlanningStore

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
                status=WishStatus.FULFILLED,
                fulfilled_at=NOW,
                previous_wait_start=NOW,
                fulfilled_by="e1",
            ),
        ],
        wait_start={"person.a": NOW},
        window=[
            WindowEntry(
                uid="e1",
                recipe_id="r1",
                origin=Origin.WISH,
                slot_type=SlotType.WEEKDAY,
                created=NOW,
                wish_uids=["w1", "w2"],
                sides=[SideChoice("person.a", ["s1"]), SideChoice("person.b", [])],
            )
        ],
        suppressions=[Suppression(recipe_id="r9", person=None, until=date(2026, 12, 12))],
        plan_links=[
            PlanLink(mealplan_id=42, day=date(2026, 12, 6), recipe_id="r3", wish_uids=["w2"])
        ],
    )


def test_roundtrip() -> None:
    """Speichern und Laden ergibt denselben Zustand."""
    state = _full_state()
    assert PlanningState.from_dict(state.to_dict()) == state
    assert PlanningState.from_dict(None) == PlanningState()


def test_remove_person_keeps_shared_entries() -> None:
    """Ein entferntes Kind verschwindet; geteilte Fenster-Einträge bleiben für die anderen."""
    state = _full_state()
    state.remove_person("person.b")
    assert [wish.uid for wish in state.wishes] == ["w1"]
    assert state.window[0].wish_uids == ["w1"]
    assert [side.person for side in state.window[0].sides] == ["person.a"]
    assert state.plan_links[0].wish_uids == []


def test_remove_last_person_drops_wish_entry() -> None:
    """Ein Wunsch-Eintrag ohne verbleibende Wünsche verlässt das Fenster."""
    state = _full_state()
    state.remove_person("person.a")
    state.remove_person("person.b")
    assert state.window == []


async def test_failed_change_keeps_state(hass: HomeAssistant, hass_storage: dict) -> None:
    """Wirft eine Änderung, bleibt alles wie vorher – im Speicher und auf der Platte."""
    store = PlanningStore(hass)
    await store.async_load()
    await store.async_update(lambda draft: draft.wait_start.update({"person.a": NOW}))
    saved = dict(hass_storage[DOMAIN]["data"])

    def broken(draft: PlanningState) -> None:
        draft.wait_start.clear()
        raise ValueError("Regel verletzt")

    with pytest.raises(ValueError):
        await store.async_update(broken)
    assert store.state.wait_start == {"person.a": NOW}
    assert hass_storage[DOMAIN]["data"] == saved


async def test_changes_run_one_after_another(hass: HomeAssistant) -> None:
    """Gleichzeitige Änderungen überschreiben sich nicht."""
    store = PlanningStore(hass)
    await store.async_load()

    async def add(uid: str) -> None:
        async def mutation(draft: PlanningState) -> None:
            await asyncio.sleep(0)  # z. B. ein Mealie-Aufruf
            draft.wishes.append(
                Wish(uid=uid, person="person.a", recipe_id=uid, side_ids=[], created=NOW)
            )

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

    def change(person: str):
        return lambda draft: draft.wait_start.__setitem__(person, NOW)

    await store.async_update(change("person.a"))
    assert calls == ["ok"]

    # Ohne Änderung wird weder geschrieben noch benachrichtigt.
    await store.async_update(lambda draft: None)
    assert calls == ["ok"]

    remove()
    await store.async_update(change("person.b"))
    assert calls == ["ok"]


def test_single_side_from_older_store() -> None:
    """Ältere Stände hatten eine einzelne Beilage; sie wird zur Liste."""
    data = _full_state().to_dict()
    data["wishes"][0].pop("side_ids")
    data["wishes"][0]["side_id"] = "s1"
    data["window"][0]["sides"] = [{"person": "person.a", "side_id": "s1"}]
    data["window"][0].pop("fixed_side_ids")
    data["window"][0]["fixed_side_id"] = "s2"
    state = PlanningState.from_dict(data)
    assert state.wishes[0].side_ids == ["s1"]
    assert state.window[0].sides[0].side_ids == ["s1"]
    assert state.window[0].fixed_side_ids == ["s2"]
