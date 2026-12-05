"""Sensoren „Essen heute“ und „Wünsche übrig“ je Kind."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change, async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .access import rule_context
from .catalog import DayMeal, lunch_on
from .const import CONF_KIDS, DOMAIN, IMAGE_TOKEN_INTERVAL
from .coordinator import MealieCoordinator
from .data import WunschtellerConfigEntry
from .image_proxy import image_path
from .rules import wish_budget
from .texts import join_names, text

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WunschtellerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensoren anlegen."""
    entities: list[SensorEntity] = [TodayMealSensor(entry)]
    entities += [WishesLeftSensor(hass, entry, kid) for kid in entry.options.get(CONF_KIDS, [])]
    async_add_entities(entities)


class TodayMealSensor(CoordinatorEntity[MealieCoordinator], SensorEntity):
    """Gericht mit Beilage für heute; unbekannt, solange nichts eingetragen ist."""

    _attr_has_entity_name = True
    _attr_translation_key = "essen_heute"
    _attr_icon = "mdi:food-fork-drink"
    # Der Zugriffsschlüssel im Bild wechselt alle paar Minuten; das gehört nicht in die Historie.
    _unrecorded_attributes = frozenset({"entity_picture"})

    def __init__(self, entry: WunschtellerConfigEntry) -> None:
        """Sensor für den Eintrag anlegen."""
        super().__init__(entry.runtime_data.coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_essen_heute"
        self.entity_id = "sensor.wunschteller_meal_today"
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
        if sides := join_names(self.hass, meal.side_titles):
            return text(self.hass, "dish_with", dish=meal.title, sides=sides)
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
            "beilage": join_names(self.hass, meal.side_titles) or None,
            "beilage_rezept_ids": list(meal.side_ids),
        }


class WishesLeftSensor(CoordinatorEntity[MealieCoordinator], SensorEntity):
    """Wie viele Wünsche ein Kind noch frei hat, mit einfach/aufwendig als Attribute."""

    _attr_has_entity_name = True
    _attr_translation_key = "wuensche_uebrig"
    _attr_icon = "mdi:food-fork-drink"

    def __init__(self, hass: HomeAssistant, entry: WunschtellerConfigEntry, kid: str) -> None:
        """Sensor für ein Kind anlegen."""
        super().__init__(entry.runtime_data.coordinator)
        self._entry = entry
        self._kid = kid
        object_id = kid.split(".", 1)[-1]
        state = hass.states.get(kid)
        name = state.attributes.get("friendly_name") if state else None
        self._attr_translation_placeholders = {"name": str(name or object_id)}
        self._attr_unique_id = f"{entry.entry_id}_wuensche_uebrig_{kid}"
        self.entity_id = f"sensor.wishes_left_{object_id}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        """Nach jeder Änderung im Speicher neu schreiben."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._entry.runtime_data.store.async_add_listener(self.async_write_ha_state)
        )

    @property
    def available(self) -> bool:
        """Ohne Katalog lässt sich nicht sagen, was einfach ist."""
        return self.coordinator.data is not None

    def _budget(self) -> Any:
        if self.coordinator.data is None:
            return None
        ctx = rule_context(self._entry)
        return wish_budget(self._entry.runtime_data.store.state, ctx.catalog, ctx.limits, self._kid)

    @property
    def native_value(self) -> int | None:
        """Freie Wünsche insgesamt."""
        budget = self._budget()
        return budget.free if budget else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Freie einfache und aufwendige Wünsche."""
        budget = self._budget()
        if budget is None:
            return {}
        limits = rule_context(self._entry).limits
        return {
            "einfach": budget.quick_free,
            "aufwendig": budget.elaborate_free,
            "offen": budget.open,
            "maximal": limits.max_wishes,
        }
