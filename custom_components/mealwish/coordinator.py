"""Abruf von Katalog, Plan und Verlauf über die Aktionen der Mealie-Integration."""

from __future__ import annotations

import asyncio
import logging
import time as monotonic_time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, time, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .catalog import Catalog, PlanEntry, parse_catalog, parse_mealplan
from .const import (
    CATALOG_LIVE_SECONDS,
    CONF_HISTORY_DAYS,
    CONF_QUICK_CRITERIA,
    CONF_QUICK_MINUTES,
    CONF_TAG_QUICK,
    CONF_TAG_SIDE,
    CONF_TAG_SIDE_PREFIX,
    CONF_UPDATE_MINUTES,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_OPTIONS,
    DEFAULT_QUICK_CRITERIA,
    DEFAULT_QUICK_MINUTES,
    DEFAULT_TAG_QUICK,
    DEFAULT_TAG_SIDE,
    DEFAULT_TAG_SIDE_PREFIX,
    DOMAIN,
    ISSUE_MEALIE_UNAVAILABLE,
    ISSUE_RECIPE_LIMIT,
    ISSUE_UNKNOWN_SIDE_TAGS,
    MEALIE_DOMAIN,
    PLAN_DAYS_AHEAD,
    PLAN_LIVE_SECONDS,
    RECIPE_LIMIT,
)

_LOGGER = logging.getLogger(__name__)


def schedule_time(options: Mapping[str, Any], key: str) -> time:
    """Uhrzeit aus den Optionen („HH:MM[:SS]“); ungültig oder fehlend: die Vorgabe."""
    for value in (options.get(key), DEFAULT_OPTIONS[key]):
        try:
            return time.fromisoformat(str(value))
        except ValueError:
            continue
    raise ValueError(key)


@dataclass(frozen=True, slots=True)
class MealieData:
    """Was die Integration zuletzt aus Mealie gelesen hat."""

    catalog: Catalog
    plan: list[PlanEntry] = field(default_factory=list)
    today: date = field(default_factory=date.today)


class MealieCoordinator(DataUpdateCoordinator[MealieData]):
    """Liest Mealie möglichst live statt regelmäßig.

    Der Speiseplan kommt live vor jeder Aktion und beim Öffnen einer Karte (höchstens alle
    10 Sekunden). Live-Abrufe lesen nur; sie ändern keine gespeicherten Daten und lösen keine
    Ereignisse aus. Regelmäßig abgefragt wird nur der Speiseplan, im eingestellten Abstand,
    damit To-do-Listen, Sensoren und „Wunsch erfüllt“ Änderungen direkt in Mealie bemerken.

    Der Katalog wird nie regelmäßig abgefragt. Er kommt aus Mealie
    - beim Laden der Integration und mit der Aktion „refresh_catalog“,
    - live, wenn jemand eine Karte öffnet („get_catalog“, höchstens einmal pro Minute).
    Steht im Plan oder in einer Aktion ein Rezept, das der Katalog noch nicht kennt, kommt
    nur dieses eine Rezept live aus Mealie (mealie.get_recipe).
    """

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, mealie_entry_id: str) -> None:
        """Koordinator anlegen."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                minutes=int(
                    entry.options.get(CONF_UPDATE_MINUTES, DEFAULT_OPTIONS[CONF_UPDATE_MINUTES])
                )
            ),
        )
        self._mealie_entry_id = mealie_entry_id
        self._catalog: Catalog | None = None
        self._catalog_due = True
        self._catalog_at: float | None = None
        self._plan_at: float | None = None
        # Gesetzt während eines Live-Abrufs (Karte öffnen, vor Aktionen): der liest nur und
        # löst nichts aus.
        self.live_read = False
        self._live_lock = asyncio.Lock()
        # Rezepte aus Mealie, wie get_recipes und get_recipe sie liefern; daraus der Katalog.
        self._items: dict[str, Mapping[str, Any]] = {}
        # Rezepte, die Mealie nicht (mehr) kennt: nach ihnen wird nicht immer wieder gefragt.
        self._searched: set[str] = set()

    async def async_refresh_catalog(self) -> None:
        """Katalog und Plan sofort neu aus Mealie holen."""
        self._catalog_due = True
        await self.async_refresh()
        if not self.last_update_success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="mealie_unavailable",
                translation_placeholders={"error": str(self.last_exception or "")},
            )

    async def async_refresh_live(self, *, catalog: bool = False) -> None:
        """Plan (und mit catalog=True auch den Katalog) live holen, wenn nicht gerade geschehen.

        Antwortet Mealie nicht, bleibt der zuletzt gelesene Stand. Auch ein fehlgeschlagener
        Versuch zählt, sonst wartet jede Karte und jede Aktion erneut auf Mealie.
        """
        async with self._live_lock:
            now = monotonic_time.monotonic()
            if catalog and (
                self._catalog_at is None or now - self._catalog_at >= CATALOG_LIVE_SECONDS
            ):
                self._catalog_at = now
                self._catalog_due = True
            elif self._plan_at is not None and now - self._plan_at < PLAN_LIVE_SECONDS:
                return
            self.live_read = True
            try:
                await self.async_refresh()
            finally:
                self.live_read = False

    async def async_ensure_known(self, recipe_ids: Iterable[str | None]) -> None:
        """Rezepte, die der Katalog noch nicht kennt, einzeln live aus Mealie holen.

        So lassen sich Rezepte wünschen und planen, die erst nach dem letzten Abruf in Mealie
        angelegt wurden. Antwortet Mealie nicht, prüft die Aktion gegen den letzten Stand.
        Nur lesen: es wird nichts abgeglichen.
        """
        changed = False
        for recipe_id in self._unknown(recipe_ids):
            try:
                changed |= await self._async_fetch_recipe(recipe_id) is not None
            except HomeAssistantError as err:
                _LOGGER.debug("Could not fetch recipe %s: %s", recipe_id, err)
        if changed:
            self._publish_catalog()

    async def async_get_recipe(self, recipe_id: str) -> Mapping[str, Any] | None:
        """Ein Rezept mit Zutaten und Zubereitung live aus Mealie (mealie.get_recipe).

        None, wenn Mealie das Rezept nicht kennt; HomeAssistantError, wenn Mealie nicht
        antwortet. Der Katalog übernimmt den frischen Stand des Rezepts.
        """
        raw = await self._async_fetch_recipe(recipe_id)
        if raw is not None:
            self._publish_catalog()
        return raw

    def _publish_catalog(self) -> None:
        """Neuen Katalog bereitstellen, ohne Abgleich und ohne die Listener zu wecken."""
        if self.data is not None and self._catalog is not None:
            self.data = replace(self.data, catalog=self._catalog)

    async def _async_fetch_recipe(self, recipe_id: str) -> Mapping[str, Any] | None:
        try:
            response = await self._call("get_recipe", {"recipe_id": recipe_id})
        except ServiceValidationError:
            # Mealie kennt das Rezept nicht (gelöscht oder nie da gewesen).
            self._searched.add(recipe_id)
            return None
        raw = response.get("recipe")
        if not isinstance(raw, Mapping) or not raw.get("recipe_id"):
            self._searched.add(recipe_id)
            return None
        self._items[str(raw["recipe_id"])] = raw
        self._parse_catalog()
        return raw

    def _unknown(self, recipe_ids: Iterable[str | None]) -> set[str]:
        """Rezepte, die der Katalog nicht kennt und die Mealie nicht schon als fehlend meldete."""
        catalog = self._catalog
        return {
            recipe_id
            for recipe_id in recipe_ids
            if recipe_id and not (catalog and catalog.knows(recipe_id))
        } - self._searched

    async def _call(self, service: str, data: dict[str, Any]) -> dict[str, Any]:
        response = await self.hass.services.async_call(
            MEALIE_DOMAIN,
            service,
            {"config_entry_id": self._mealie_entry_id, **data},
            blocking=True,
            return_response=True,
        )
        return dict(response or {})

    async def _async_update_data(self) -> MealieData:
        options = self.config_entry.options
        today = dt_util.now().date()
        history_days = int(options.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS))
        self._plan_at = monotonic_time.monotonic()
        try:
            response = await self._call(
                "get_mealplan",
                {
                    "start_date": today - timedelta(days=history_days),
                    "end_date": today + timedelta(days=PLAN_DAYS_AHEAD),
                },
            )
            plan = parse_mealplan(response)
            if self._catalog is None or self._catalog_due:
                await self._async_fetch_catalog()
            # Steht im Plan ein Rezept, das der Katalog nicht kennt, ist es neu in Mealie:
            # nur dieses eine Rezept holen, nicht den ganzen Katalog.
            for recipe_id in self._unknown(entry.recipe_id for entry in plan):
                await self._async_fetch_recipe(recipe_id)
        except HomeAssistantError as err:
            # Dazu gehört auch: Mealie-Integration entladen, gelöscht oder Mealie nicht erreichbar.
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_MEALIE_UNAVAILABLE,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key=ISSUE_MEALIE_UNAVAILABLE,
                translation_placeholders={"error": str(err) or type(err).__name__},
            )
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="mealie_unavailable",
                translation_placeholders={"error": str(err) or type(err).__name__},
            ) from err
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_MEALIE_UNAVAILABLE)
        return MealieData(catalog=self._catalog, plan=plan, today=today)

    async def _async_fetch_catalog(self) -> None:
        response = await self._call("get_recipes", {"result_limit": RECIPE_LIMIT})
        items = response.get("recipes", {}).get("items", [])
        self._items = {
            str(item["recipe_id"]): item
            for item in items
            if isinstance(item, Mapping) and item.get("recipe_id")
        }
        self._parse_catalog(truncated=len(items) >= RECIPE_LIMIT)
        self._catalog_due = False
        self._catalog_at = monotonic_time.monotonic()
        self._searched = set()
        assert self._catalog is not None
        self._update_catalog_issues(self._catalog)

    def _parse_catalog(self, *, truncated: bool | None = None) -> None:
        options = self.config_entry.options
        catalog = parse_catalog(
            {"recipes": {"items": list(self._items.values())}},
            tag_quick=options.get(CONF_TAG_QUICK, DEFAULT_TAG_QUICK),
            tag_side=options.get(CONF_TAG_SIDE, DEFAULT_TAG_SIDE),
            tag_side_prefix=options.get(CONF_TAG_SIDE_PREFIX, DEFAULT_TAG_SIDE_PREFIX),
            limit=RECIPE_LIMIT,
            quick_criteria=options.get(CONF_QUICK_CRITERIA, DEFAULT_QUICK_CRITERIA),
            quick_minutes=int(options.get(CONF_QUICK_MINUTES, DEFAULT_QUICK_MINUTES)),
        )
        if truncated is None:
            truncated = bool(self._catalog and self._catalog.maybe_truncated)
        self._catalog = replace(catalog, maybe_truncated=truncated)

    @callback
    def _update_catalog_issues(self, catalog: Catalog) -> None:
        if catalog.unknown_side_tags:
            listing = ", ".join(
                f"„{tag}“ ({', '.join(meals)})" for tag, meals in catalog.unknown_side_tags.items()
            )
            _LOGGER.warning("Side dish tags without a matching side dish recipe: %s", listing)
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_UNKNOWN_SIDE_TAGS,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_UNKNOWN_SIDE_TAGS,
                translation_placeholders={"tags": listing},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_UNKNOWN_SIDE_TAGS)

        if catalog.maybe_truncated:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_RECIPE_LIMIT,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_RECIPE_LIMIT,
                translation_placeholders={"limit": str(RECIPE_LIMIT)},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_RECIPE_LIMIT)
