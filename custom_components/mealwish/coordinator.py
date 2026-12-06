"""Abruf von Katalog, Plan und Verlauf über die Aktionen der Mealie-Integration."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .catalog import Catalog, PlanEntry, parse_catalog, parse_mealplan
from .const import (
    CONF_CATALOG_TIME,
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
    """Holt den Plan in einstellbarem Abstand und den Katalog täglich zur eingestellten Uhrzeit.

    Ein Neuladen der Integration und die Aktion „refresh_catalog“ holen beides sofort.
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

    @callback
    def async_start_catalog_schedule(self) -> None:
        """Täglichen Katalog-Abruf einplanen; wird beim Entladen beendet."""

        @callback
        def _due(_now: Any) -> None:
            self._catalog_due = True
            self.hass.async_create_task(self.async_request_refresh())

        at = schedule_time(self.config_entry.options, CONF_CATALOG_TIME)
        self.config_entry.async_on_unload(
            async_track_time_change(self.hass, _due, hour=at.hour, minute=at.minute, second=0)
        )

    async def async_refresh_catalog(self) -> None:
        """Katalog und Plan sofort neu aus Mealie holen, unabhängig vom Zeitplan."""
        self._catalog_due = True
        await self.async_refresh()
        if not self.last_update_success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="mealie_unavailable",
                translation_placeholders={"error": str(self.last_exception or "")},
            )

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
        try:
            if self._catalog is None or self._catalog_due:
                response = await self._call("get_recipes", {"result_limit": RECIPE_LIMIT})
                self._catalog = parse_catalog(
                    response,
                    tag_quick=options.get(CONF_TAG_QUICK, DEFAULT_TAG_QUICK),
                    tag_side=options.get(CONF_TAG_SIDE, DEFAULT_TAG_SIDE),
                    tag_side_prefix=options.get(CONF_TAG_SIDE_PREFIX, DEFAULT_TAG_SIDE_PREFIX),
                    limit=RECIPE_LIMIT,
                    quick_criteria=options.get(CONF_QUICK_CRITERIA, DEFAULT_QUICK_CRITERIA),
                    quick_minutes=int(options.get(CONF_QUICK_MINUTES, DEFAULT_QUICK_MINUTES)),
                )
                self._catalog_due = False
                self._update_catalog_issues(self._catalog)
            response = await self._call(
                "get_mealplan",
                {
                    "start_date": today - timedelta(days=history_days),
                    "end_date": today + timedelta(days=PLAN_DAYS_AHEAD),
                },
            )
            plan = parse_mealplan(response)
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
