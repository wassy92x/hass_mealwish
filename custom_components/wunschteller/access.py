"""Wer löst eine Änderung aus, und welche Regeln gelten dabei?"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ADULTS,
    CONF_BLOCK_DAYS,
    CONF_HISTORY_DAYS,
    CONF_KIDS,
    CONF_MAX_ELABORATE,
    CONF_MAX_QUICK,
    CONF_MAX_WISHES,
    CONF_WINDOW_DAYS,
    DEFAULT_BLOCK_DAYS,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_MAX_ELABORATE,
    DEFAULT_MAX_QUICK,
    DEFAULT_MAX_WISHES,
    DEFAULT_WINDOW_DAYS,
    DOMAIN,
)
from .data import WunschtellerConfigEntry
from .rules import Limits, RuleContext, RuleError


class Role(StrEnum):
    """Rolle des Auslösers."""

    ADULT = "adult"  # Erwachsener oder Automation ohne Benutzer
    KID = "kid"  # Kind mit eigenem Konto
    SHARED = "shared"  # Benutzer ohne Person, z. B. „Küche“ am Tablet


@dataclass(frozen=True, slots=True)
class Actor:
    """Auslöser einer Änderung."""

    role: Role
    person: str | None = None

    def may_act_for(self, kid: str) -> bool:
        """Ein Kind mit eigenem Konto handelt nur für sich selbst."""
        return self.role is not Role.KID or self.person == kid


def resolve_actor(hass: HomeAssistant, entry: WunschtellerConfigEntry, context: Context) -> Actor:
    """Rolle über die Verknüpfung Benutzer → Person bestimmen."""
    if context.user_id is None:
        return Actor(Role.ADULT)
    kids = set(entry.options.get(CONF_KIDS, []))
    adults = set(entry.options.get(CONF_ADULTS, []))
    for person in kids | adults:
        state = hass.states.get(person)
        if state is not None and state.attributes.get("user_id") == context.user_id:
            return Actor(Role.ADULT, person) if person in adults else Actor(Role.KID, person)
    return Actor(Role.SHARED)


def rule_context(entry: WunschtellerConfigEntry) -> RuleContext:
    """Katalog, Plan und Grenzen für die Regeln."""
    data = entry.runtime_data.coordinator.data
    if data is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_data")
    options = entry.options
    return RuleContext(
        catalog=data.catalog,
        plan=data.plan,
        today=dt_util.now().date(),
        limits=Limits(
            max_wishes=int(options.get(CONF_MAX_WISHES, DEFAULT_MAX_WISHES)),
            max_elaborate=int(options.get(CONF_MAX_ELABORATE, DEFAULT_MAX_ELABORATE)),
            max_quick=int(options.get(CONF_MAX_QUICK, DEFAULT_MAX_QUICK)),
            block_days=int(options.get(CONF_BLOCK_DAYS, DEFAULT_BLOCK_DAYS)),
            history_days=int(options.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS)),
            window_days=int(options.get(CONF_WINDOW_DAYS, DEFAULT_WINDOW_DAYS)),
        ),
    )


def as_service_error(err: RuleError) -> ServiceValidationError:
    """Verstoß in eine übersetzte Meldung für HA umwandeln."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=err.key,
        translation_placeholders=err.placeholders or None,
    )
