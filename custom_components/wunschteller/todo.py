"""Wunschlisten der Kinder und das Fenster als To-do-Listen.

Die Listen sind aus dem Speicher abgeleitet und werden nach jeder Änderung neu geschrieben.

* Wunschlisten: HA bietet nur das Löschen an. Gelöscht werden dürfen nur offene Wünsche,
  die noch nicht im Fenster stehen.
* Fenster: Abhaken heißt heute gekocht, Löschen heißt streichen; beides nur für Erwachsene.
  Umbenennen wird abgelehnt.
"""

from __future__ import annotations

import dataclasses
from typing import Any

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .access import as_service_error, resolve_actor
from .const import CONF_KIDS, DOMAIN, WINDOW_ENTITY_ID
from .coordinator import MealieCoordinator
from .data import WunschtellerConfigEntry
from .models import Origin, PlanningState, WishStatus
from .rules import RuleError, remove_wishes
from .texts import join_names, text

PARALLEL_UPDATES = 0
_HAS_COMPLETED = "completed" in {f.name for f in dataclasses.fields(TodoItem)}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WunschtellerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Eine Wunschliste je Kind und das Fenster anlegen."""
    entities: list[TodoListEntity] = [
        WishListEntity(hass, entry, kid) for kid in entry.options.get(CONF_KIDS, [])
    ]
    entities.append(WindowListEntity(entry))
    async_add_entities(entities)


def _item(**fields: Any) -> TodoItem:
    if not _HAS_COMPLETED:
        fields.pop("completed", None)
    return TodoItem(**fields)


class WishListEntity(CoordinatorEntity[MealieCoordinator], TodoListEntity):
    """Offene und erfüllte Wünsche eines Kindes."""

    _attr_has_entity_name = True
    _attr_translation_key = "wuensche"
    _attr_icon = "mdi:food-fork-drink"
    _attr_supported_features = TodoListEntityFeature.DELETE_TODO_ITEM

    def __init__(self, hass: HomeAssistant, entry: WunschtellerConfigEntry, kid: str) -> None:
        """Liste für ein Kind anlegen."""
        super().__init__(entry.runtime_data.coordinator)
        self._entry = entry
        self._kid = kid
        object_id = kid.split(".", 1)[-1]
        state = hass.states.get(kid)
        name = state.attributes.get("friendly_name") if state else None
        self._attr_translation_placeholders = {"name": str(name or object_id)}
        self._attr_unique_id = f"{entry.entry_id}_wuensche_{kid}"
        # Feste, sprechende Adresse wie im Konzept: todo.wuensche_<vorname>
        self.entity_id = f"todo.wuensche_{object_id}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        """Nach jeder Änderung im Speicher neu schreiben."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._entry.runtime_data.store.async_add_listener(self.async_write_ha_state)
        )

    @property
    def available(self) -> bool:
        """Die Wünsche stehen im eigenen Speicher und sind auch ohne Mealie da."""
        return True

    @property
    def todo_items(self) -> list[TodoItem]:
        """Offene Wünsche zuerst (älteste oben), dann erfüllte (neueste oben)."""
        state: PlanningState = self._entry.runtime_data.store.state
        data = self.coordinator.data
        catalog = data.catalog if data else None

        def name(recipe_id: str | None) -> str | None:
            if recipe_id is None:
                return None
            return (catalog.name_of(recipe_id) if catalog else None) or recipe_id

        own = [wish for wish in state.wishes if wish.person == self._kid]
        open_ = sorted((w for w in own if w.status is WishStatus.OPEN), key=lambda w: w.created)
        done = sorted(
            (w for w in own if w.status is WishStatus.FULFILLED),
            key=lambda w: w.fulfilled_at or w.created,
            reverse=True,
        )
        return [
            _item(
                uid=wish.uid,
                summary=name(wish.recipe_id),
                description=text(self.hass, "with", sides=sides)
                if (sides := join_names(self.hass, (name(s) for s in wish.side_ids)))
                else None,
                status=TodoItemStatus.NEEDS_ACTION
                if wish.status is WishStatus.OPEN
                else TodoItemStatus.COMPLETED,
                completed=wish.fulfilled_at,
                # Der Wunschtag erscheint in HA als Fälligkeit; nur ein Hinweis.
                due=wish.day if wish.status is WishStatus.OPEN else None,
            )
            for wish in (*open_, *done)
        ]

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Wünsche zurücknehmen, mit denselben Regeln wie in der Karte."""
        actor = resolve_actor(self.hass, self._entry, self._context or Context())
        if not actor.may_act_for(self._kid):
            raise as_service_error(RuleError("not_own_wish"))

        def mutate(draft: PlanningState) -> None:
            remove_wishes(draft, uids, person=self._kid)

        try:
            await self._entry.runtime_data.store.async_update(mutate)
        except RuleError as err:
            raise as_service_error(err) from err
        await self._entry.runtime_data.manager.async_replan()


class WindowListEntity(CoordinatorEntity[MealieCoordinator], TodoListEntity):
    """Inhalt des Fensters mit Herkunft; der Zustand ist die Belegung."""

    _attr_has_entity_name = True
    _attr_translation_key = "fenster"
    _attr_icon = "mdi:food-fork-drink"
    _attr_supported_features = (
        TodoListEntityFeature.DELETE_TODO_ITEM | TodoListEntityFeature.UPDATE_TODO_ITEM
    )

    def __init__(self, entry: WunschtellerConfigEntry) -> None:
        """Fenster-Liste anlegen."""
        super().__init__(entry.runtime_data.coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_fenster"
        self.entity_id = WINDOW_ENTITY_ID
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        """Nach jeder Änderung im Speicher neu schreiben."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._entry.runtime_data.store.async_add_listener(self.async_write_ha_state)
        )

    @property
    def available(self) -> bool:
        """Das Fenster steht im eigenen Speicher."""
        return self.coordinator.data is not None

    @property
    def todo_items(self) -> list[TodoItem]:
        """Feste Gerichte zuerst, dann in der Reihenfolge, in der sie hineinkamen."""
        runtime = self._entry.runtime_data
        catalog = self.coordinator.data.catalog
        entries = sorted(
            runtime.store.state.window,
            key=lambda e: (e.origin is not Origin.FIXED, e.created),
        )
        return [
            _item(
                uid=entry.uid,
                summary=catalog.name_of(entry.recipe_id) or entry.recipe_id,
                description=runtime.manager.describe(entry),
                status=TodoItemStatus.NEEDS_ACTION,
            )
            for entry in entries
        ]

    def _actor(self):
        return resolve_actor(self.hass, self._entry, self._context or Context())

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Abhaken heißt heute gekocht; alles andere wird abgelehnt."""
        current = next((i for i in self.todo_items if i.uid == item.uid), None)
        if current is None:
            raise as_service_error(RuleError("entry_not_found"))
        if item.summary not in (None, current.summary) or item.description not in (
            None,
            current.description,
        ):
            raise as_service_error(RuleError("window_readonly"))
        if item.status == TodoItemStatus.COMPLETED:
            await self._entry.runtime_data.manager.async_cook_entry(self._actor(), item.uid)

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Löschen heißt streichen."""
        await self._entry.runtime_data.manager.async_remove_entries(self._actor(), uids)
