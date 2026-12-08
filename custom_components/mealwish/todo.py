"""Wunschlisten der Kinder und die geplanten Gerichte ohne Tag als To-do-Listen.

Die Listen sind aus Speicher und Speiseplan abgeleitet und werden nach jeder Änderung und
jedem Lesen des Speiseplans neu geschrieben.

* Wunschlisten: offen, solange das Gericht weder in Mealie noch ohne Tag geplant ist;
  sonst erledigt. HA bietet nur das Löschen an; gelöscht werden dürfen nur offene Wünsche.
* Geplante Gerichte ohne Tag: Abhaken heißt heute gekocht, Löschen heißt streichen;
  beides nur für Erwachsene. Umbenennen wird abgelehnt.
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
from homeassistant.util import dt as dt_util

from .access import as_service_error, resolve_actor, rule_context
from .const import CONF_KIDS, DOMAIN, WINDOW_ENTITY_ID
from .coordinator import MealieCoordinator
from .data import MealWishConfigEntry
from .models import PlanningState
from .rules import RuleError, planned_meals, remove_wishes, scheduled_on
from .texts import join_names, text

PARALLEL_UPDATES = 0
_HAS_COMPLETED = "completed" in {f.name for f in dataclasses.fields(TodoItem)}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MealWishConfigEntry,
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
    _attr_translation_key = "wishes"
    _attr_icon = "mdi:food-fork-drink"
    _attr_supported_features = TodoListEntityFeature.DELETE_TODO_ITEM

    def __init__(self, hass: HomeAssistant, entry: MealWishConfigEntry, kid: str) -> None:
        """Liste für ein Kind anlegen."""
        super().__init__(entry.runtime_data.coordinator)
        self._entry = entry
        self._kid = kid
        object_id = kid.split(".", 1)[-1]
        state = hass.states.get(kid)
        name = state.attributes.get("friendly_name") if state else None
        self._attr_translation_placeholders = {"name": str(name or object_id)}
        self._attr_unique_id = f"{entry.entry_id}_wishes_{kid}"
        # Feste, englische Adresse: todo.wishes_<vorname>
        self.entity_id = f"todo.wishes_{object_id}"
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
            if catalog is None:
                return recipe_id
            # In Mealie gelöscht: der Wunsch bleibt, bis ihn jemand entfernt.
            return catalog.name_of(recipe_id) or text(self.hass, "lost_meal")

        plan = data.plan if data else []
        today = dt_util.now().date()
        waiting = {meal.recipe_id for meal in planned_meals(state, plan)}
        own = [wish for wish in state.wishes if wish.person == self._kid]
        day_of = {wish.uid: scheduled_on(wish, plan) for wish in own}
        done = {w.uid for w in own if day_of[w.uid] is not None or w.recipe_id in waiting}
        open_ = sorted((w for w in own if w.uid not in done), key=lambda w: w.created)
        closed = sorted(
            (w for w in own if w.uid in done),
            key=lambda w: (day_of[w.uid] or w.created.date(), w.created),
            reverse=True,
        )
        return [
            _item(
                uid=wish.uid,
                summary=name(wish.recipe_id),
                description=text(self.hass, "with", sides=sides)
                if (sides := join_names(self.hass, (name(s) for s in wish.side_ids)))
                else None,
                status=TodoItemStatus.COMPLETED
                if wish.uid in done
                else TodoItemStatus.NEEDS_ACTION,
                # Der Wunschtag erscheint in HA als Fälligkeit; nur ein Hinweis.
                due=wish.day if wish.uid not in done else None,
                # Erledigt am Kochtag; erst eingeplant (später oder ohne Tag) heißt noch nicht.
                completed=dt_util.start_of_local_day(day)
                if (day := day_of[wish.uid]) is not None and day <= today
                else None,
            )
            for wish in (*open_, *closed)
        ]

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Wünsche zurücknehmen, mit denselben Regeln wie in der Karte."""
        actor = resolve_actor(self.hass, self._entry, self._context or Context())
        if not actor.may_act_for(self._kid):
            raise as_service_error(RuleError("not_own_wish"))

        try:
            ctx = rule_context(self._entry)

            def mutate(draft: PlanningState) -> None:
                remove_wishes(draft, ctx, uids, person=self._kid)

            await self._entry.runtime_data.store.async_update(mutate)
        except RuleError as err:
            raise as_service_error(err) from err


class WindowListEntity(CoordinatorEntity[MealieCoordinator], TodoListEntity):
    """Gerichte, die Erwachsene ohne Tag geplant haben."""

    _attr_has_entity_name = True
    _attr_translation_key = "planned_meals"
    _attr_icon = "mdi:food-fork-drink"
    _attr_supported_features = (
        TodoListEntityFeature.DELETE_TODO_ITEM | TodoListEntityFeature.UPDATE_TODO_ITEM
    )

    def __init__(self, entry: MealWishConfigEntry) -> None:
        """Liste anlegen."""
        super().__init__(entry.runtime_data.coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_planned_meals"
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
        """Ob ein Gericht schon einen Tag hat, steht im Speiseplan."""
        return self.coordinator.data is not None

    @property
    def todo_items(self) -> list[TodoItem]:
        """In der Reihenfolge, in der sie geplant wurden."""
        runtime = self._entry.runtime_data
        catalog = self.coordinator.data.catalog
        entries = sorted(
            planned_meals(runtime.store.state, self.coordinator.data.plan),
            key=lambda e: e.created,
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
