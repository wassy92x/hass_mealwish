"""Tests für Start, Neustart, Neu laden und Entfernen."""

from __future__ import annotations

from datetime import datetime

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.wunschteller.const import CONF_KIDS, DOMAIN
from custom_components.wunschteller.models import PlanningState, Wish
from custom_components.wunschteller.store import PlanningStore

from .conftest import KID_1, KID_2

pytestmark = pytest.mark.usefixtures("people")

NOW = datetime(2026, 12, 5, 12, 0).astimezone()


async def test_setup_and_unload(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Die Integration startet, legt ihr Gerät an und lässt sich entladen."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), config_entry.entry_id)
    assert len(devices) == 1
    assert devices[0].identifiers == {(DOMAIN, config_entry.entry_id)}
    assert devices[0].entry_type is dr.DeviceEntryType.SERVICE

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_retry_when_mealie_not_loaded(
    hass: HomeAssistant, config_entry: MockConfigEntry, mealie_entry: MockConfigEntry
) -> None:
    """Ist Mealie nicht geladen, versucht HA es später erneut statt mit Fehler abzubrechen."""
    mealie_entry.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_state_survives_restart(
    hass: HomeAssistant, config_entry: MockConfigEntry, hass_storage: dict
) -> None:
    """Gespeicherte Wünsche sind nach einem Neustart wieder da."""
    state = PlanningState(
        wishes=[Wish(uid="w1", person=KID_1, recipe_id="r1", side_id=None, created=NOW)]
    )
    hass_storage[DOMAIN] = {"version": 1, "key": DOMAIN, "data": state.to_dict()}

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    store: PlanningStore = config_entry.runtime_data.store
    assert [wish.uid for wish in store.state.wishes] == ["w1"]


async def test_removed_kid_is_forgotten(
    hass: HomeAssistant, config_entry: MockConfigEntry, hass_storage: dict
) -> None:
    """Wird ein Kind unter „Konfigurieren“ entfernt, verschwinden seine Daten."""
    state = PlanningState(
        wishes=[
            Wish(uid="w1", person=KID_1, recipe_id="r1", side_id=None, created=NOW),
            Wish(uid="w2", person=KID_2, recipe_id="r2", side_id=None, created=NOW),
        ],
        wait_start={KID_1: NOW, KID_2: NOW},
    )
    hass_storage[DOMAIN] = {"version": 1, "key": DOMAIN, "data": state.to_dict()}
    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, CONF_KIDS: [KID_1]}
    )

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    store: PlanningStore = config_entry.runtime_data.store
    assert [wish.person for wish in store.state.wishes] == [KID_1]
    assert set(store.state.wait_start) == {KID_1}


async def test_options_change_reloads(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Nach „Konfigurieren“ läuft die Integration mit den neuen Werten weiter."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    first_store = config_entry.runtime_data.store

    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, CONF_KIDS: [KID_1]}
    )
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    assert config_entry.runtime_data.store is not first_store


async def test_remove_deletes_storage(
    hass: HomeAssistant, config_entry: MockConfigEntry, hass_storage: dict
) -> None:
    """Beim Entfernen der Integration wird auch ihr Speicher gelöscht."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await config_entry.runtime_data.store.async_update(
        lambda draft: draft.wait_start.__setitem__(KID_1, NOW)
    )
    await hass.async_block_till_done()
    assert DOMAIN in hass_storage

    await hass.config_entries.async_remove(config_entry.entry_id)
    await hass.async_block_till_done()
    assert DOMAIN not in hass_storage
