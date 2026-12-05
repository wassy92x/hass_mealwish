"""Sensor „Essen heute“."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change, async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .catalog import DayMeal, lunch_on
from .const import DOMAIN, IMAGE_TOKEN_INTERVAL
from .coordinator import MealieCoordinator
from .data import WunschtellerConfigEntry
from .image_proxy import image_path

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WunschtellerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensor anlegen."""
    async_add_entities([TodayMealSensor(entry)])


class TodayMealSensor(CoordinatorEntity[MealieCoordinator], SensorEntity):
    """Gericht mit Beilage für heute; unbekannt, solange nichts eingetragen ist."""

    _attr_has_entity_name = True
    _attr_translation_key = "essen_heute"
    # Der Zugriffsschlüssel im Bild wechselt alle paar Minuten; das gehört nicht in die Historie.
    _unrecorded_attributes = frozenset({"entity_picture"})

    def __init__(self, entry: WunschtellerConfigEntry) -> None:
        """Sensor für den Eintrag anlegen."""
        super().__init__(entry.runtime_data.coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_essen_heute"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        """Zugriffsschlüssel regelmäßig wechseln, solange der Sensor besteht."""
        await super().async_added_to_hass()

        @callback
        def _rotate(_now: Any) -> None:
            self._entry.runtime_data.image_tokens.rotate()
            self.async_write_ha_state()

        @callback
        def _new_day(_now: Any) -> None:
            self.async_write_ha_state()

        self.async_on_remove(async_track_time_interval(self.hass, _rotate, IMAGE_TOKEN_INTERVAL))
        # Um Mitternacht sofort auf den neuen Tag wechseln, nicht erst beim nächsten Abruf.
        self.async_on_remove(
            async_track_time_change(self.hass, _new_day, hour=0, minute=0, second=1)
        )

    def _meal(self) -> DayMeal | None:
        data = self.coordinator.data
        return lunch_on(data.plan, dt_util.now().date()) if data else None

    @property
    def native_value(self) -> str | None:
        """Name des Gerichts, mit Beilage, z. B. „Schnitzel mit Pommes“."""
        if (meal := self._meal()) is None:
            return None
        if meal.side_title:
            return f"{meal.title} mit {meal.side_title}"
        return meal.title

    @property
    def entity_picture(self) -> str | None:
        """Bild des Gerichts über die Bild-Durchleitung."""
        meal = self._meal()
        if meal is None or meal.recipe_id is None:
            return None
        catalog = self.coordinator.data.catalog
        if not catalog.knows(meal.recipe_id):
            return None
        path = image_path(meal.recipe_id, "gross", catalog.image_of(meal.recipe_id))
        separator = "&" if "?" in path else "?"
        return f"{path}{separator}token={self._entry.runtime_data.image_tokens.current}"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Einzelteile für Automationen und Karten."""
        meal = self._meal()
        if meal is None:
            return {"geplant": False}
        return {
            "geplant": True,
            "gericht": meal.title,
            "rezept_id": meal.recipe_id,
            "beilage": meal.side_title,
            "beilage_rezept_id": meal.side_id,
        }
