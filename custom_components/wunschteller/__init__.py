"""Die Integration Wunschteller."""

from __future__ import annotations

import logging
from datetime import datetime

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .const import (
    CLEANUP_HOUR,
    CLEANUP_MINUTE,
    CONF_HISTORY_DAYS,
    CONF_KIDS,
    CONF_MEALIE_ENTRY_ID,
    DEFAULT_HISTORY_DAYS,
    DOMAIN,
    ISSUE_MEALIE_UNAVAILABLE,
    ISSUE_RECIPE_LIMIT,
    ISSUE_UNKNOWN_SIDE_TAGS,
    NAME,
    REPLAN_HOUR,
    REPLAN_MINUTE,
)
from .coordinator import MealieCoordinator
from .data import WunschtellerConfigEntry, WunschtellerData
from .frontend import async_register_card
from .image_proxy import RecipeImageView
from .manager import PlanningManager
from .models import PlanningState
from .recipe_view import RecipePdfView
from .rules import clean_up
from .services import async_setup_services
from .store import PlanningStore

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.TODO]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
ISSUES = (ISSUE_MEALIE_UNAVAILABLE, ISSUE_UNKNOWN_SIDE_TAGS, ISSUE_RECIPE_LIMIT)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Aktionen, Bild- und PDF-Durchleitung einmalig anmelden."""
    async_setup_services(hass)
    hass.http.register_view(RecipeImageView(hass))
    hass.http.register_view(RecipePdfView(hass))
    await async_register_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: WunschtellerConfigEntry) -> bool:
    """Integration starten."""
    mealie_entry_id: str = entry.data[CONF_MEALIE_ENTRY_ID]
    mealie_entry = hass.config_entries.async_get_entry(mealie_entry_id)
    if mealie_entry is None or mealie_entry.state is not ConfigEntryState.LOADED:
        # HA versucht es später von selbst erneut, z. B. wenn Mealie gerade startet.
        raise ConfigEntryNotReady(translation_domain=DOMAIN, translation_key="mealie_not_ready")

    store = PlanningStore(hass)
    await store.async_load()
    await _async_forget_removed_kids(store, entry.options.get(CONF_KIDS, []))

    coordinator = MealieCoordinator(hass, entry, mealie_entry_id)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = WunschtellerData(
        store=store, mealie_entry_id=mealie_entry_id, coordinator=coordinator
    )
    manager = PlanningManager(hass, entry)
    entry.runtime_data.manager = manager
    coordinator.async_start_catalog_schedule()

    @callback
    def _after_fetch() -> None:
        # Abgleich mit Mealie und Neuplanung nach jedem Abruf.
        if coordinator.last_update_success:
            entry.async_create_task(hass, manager.async_sync(), "wunschteller_sync")

    entry.async_on_unload(coordinator.async_add_listener(_after_fetch))

    async def _replan(_now: datetime) -> None:
        await manager.async_sync()

    entry.async_on_unload(
        async_track_time_change(hass, _replan, hour=REPLAN_HOUR, minute=REPLAN_MINUTE, second=0)
    )

    async def _nightly(_now: datetime) -> None:
        await async_clean_up(entry)

    entry.async_on_unload(
        async_track_time_change(
            hass,
            _nightly,
            hour=CLEANUP_HOUR,
            minute=CLEANUP_MINUTE,
            second=0,
        )
    )

    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=NAME,
        entry_type=dr.DeviceEntryType.SERVICE,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    # Nach einem Neustart sofort nachholen, was nachts versäumt wurde, und abgleichen.
    await async_clean_up(entry)
    await manager.async_sync()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WunschtellerConfigEntry) -> bool:
    """Integration anhalten."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: WunschtellerConfigEntry) -> None:
    """Beim Entfernen der Integration auch Speicher und Reparatur-Hinweise löschen."""
    await PlanningStore(hass).async_remove()
    for issue_id in ISSUES:
        ir.async_delete_issue(hass, DOMAIN, issue_id)


async def _async_options_updated(hass: HomeAssistant, entry: WunschtellerConfigEntry) -> None:
    """Nach „Konfigurieren“ neu laden, damit alles mit den neuen Werten läuft."""
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_forget_removed_kids(store: PlanningStore, kids: list[str]) -> None:
    """Daten von Kindern löschen, die unter „Konfigurieren“ entfernt wurden."""
    current = set(kids)
    state = store.state
    known = {wish.person for wish in state.wishes} | set(state.wait_start)
    removed = known - current
    if not removed:
        return

    def forget(draft: PlanningState) -> None:
        for person in removed:
            draft.remove_person(person)

    _LOGGER.info("Entferne Daten von nicht mehr eingerichteten Kindern: %s", sorted(removed))
    await store.async_update(forget)


async def async_clean_up(entry: WunschtellerConfigEntry) -> None:
    """Nachts: erfüllte Wünsche nach dem Lernzeitraum und abgelaufene Streichungen löschen."""
    store = entry.runtime_data.store
    history_days = int(entry.options.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS))
    now = dt_util.now()
    # Erst ohne Speichern prüfen, damit nicht jede Nacht unnötig geschrieben wird.
    if clean_up(store.state.copy(), now, history_days):
        await store.async_update(lambda draft: clean_up(draft, now, history_days))
