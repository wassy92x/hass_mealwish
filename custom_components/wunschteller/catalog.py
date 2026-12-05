"""Katalog und Essensplan aus den Antworten der Mealie-Aktionen.

Reine Funktionen ohne Bezug zu Home Assistant. Sie nehmen die Antworten von
`mealie.get_recipes` und `mealie.get_mealplan` so, wie die Mealie-Integration
sie liefert (Python-Objekte aus `dataclasses.asdict`), und vertragen auch die
JSON-Form (Daten als Zeichenketten), falls eine Antwort über die Websocket-
Schnittstelle kam.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

ENTRY_LUNCH = "lunch"
ENTRY_SIDE = "side"


@dataclass(frozen=True, slots=True)
class Side:
    """Eine Beilage (Rezept mit dem Tag „Beilage“)."""

    recipe_id: str
    name: str
    image: str | None
    slug: str | None = None


@dataclass(frozen=True, slots=True)
class Dish:
    """Ein Hauptgericht."""

    recipe_id: str
    name: str
    image: str | None
    # Einfach (schnell) nach den Kriterien aus „Konfigurieren“
    quick: bool
    categories: tuple[str, ...]
    side_ids: tuple[str, ...]
    slug: str | None = None
    # Gesamtdauer in Minuten, None wenn in Mealie nichts Lesbares steht
    minutes: int | None = None
    description: str | None = None


@dataclass(frozen=True, slots=True)
class Catalog:
    """Alle Gerichte und Beilagen."""

    dishes: dict[str, Dish] = field(default_factory=dict)
    sides: dict[str, Side] = field(default_factory=dict)
    # Tags „Beilage: X“, zu denen es kein Beilagen-Rezept gibt: Tag -> Gerichte
    unknown_side_tags: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # True, wenn die Antwort genau das Limit erreicht hat: dann fehlen vermutlich Rezepte.
    maybe_truncated: bool = False

    def image_of(self, recipe_id: str) -> str | None:
        """Bildschlüssel eines Gerichts oder einer Beilage."""
        if dish := self.dishes.get(recipe_id):
            return dish.image
        if side := self.sides.get(recipe_id):
            return side.image
        return None

    def knows(self, recipe_id: str) -> bool:
        """Gibt es dieses Rezept im Katalog?"""
        return recipe_id in self.dishes or recipe_id in self.sides

    def slug_of(self, recipe_id: str) -> str | None:
        """Mealie-Slug eines Gerichts oder einer Beilage."""
        if dish := self.dishes.get(recipe_id):
            return dish.slug
        if side := self.sides.get(recipe_id):
            return side.slug
        return None

    def name_of(self, recipe_id: str) -> str | None:
        """Name eines Gerichts oder einer Beilage."""
        if dish := self.dishes.get(recipe_id):
            return dish.name
        if side := self.sides.get(recipe_id):
            return side.name
        return None


@dataclass(frozen=True, slots=True)
class PlanEntry:
    """Ein Eintrag im Mealie-Essensplan."""

    mealplan_id: int
    day: date
    entry_type: str
    recipe_id: str | None
    title: str | None


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _names(items: Iterable[Mapping[str, Any]] | None) -> list[str]:
    return [str(item["name"]) for item in items or () if item.get("name")]


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value)).lower()


def _as_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


_ISO_DURATION = re.compile(
    r"^P(?:(?P<d>\d+(?:[.,]\d+)?)D)?"
    r"(?:T(?:(?P<h>\d+(?:[.,]\d+)?)H)?(?:(?P<m>\d+(?:[.,]\d+)?)M)?(?:(?P<s>\d+(?:[.,]\d+)?)S)?)?$",
    re.IGNORECASE,
)
_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")
_PART = re.compile(r"(\d+(?:[.,]\d+)?)\s*([a-zäöü]*)", re.IGNORECASE)
_UNITS = {
    "d": 1440, "tag": 1440, "tage": 1440, "day": 1440, "days": 1440,
    "h": 60, "std": 60, "stunde": 60, "stunden": 60, "hour": 60, "hours": 60, "hr": 60, "hrs": 60,
    "m": 1, "min": 1, "mins": 1, "minute": 1, "minuten": 1, "minutes": 1,
    "s": 1 / 60, "sek": 1 / 60, "sekunden": 1 / 60, "sec": 1 / 60, "seconds": 1 / 60,
}  # fmt: skip


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def parse_minutes(value: Any) -> int | None:
    """Freitext-Dauer aus Mealie in Minuten, z. B. „1 Stunde 30 Minuten“, „PT45M“, „1:15“, „20“.

    Gibt None zurück, wenn sich nichts sicher lesen lässt.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return round(value) if value > 0 else None
    text = str(value).strip().lower()
    if not text:
        return None
    if match := _ISO_DURATION.match(text):
        if not any(match.groupdict().values()):
            return None
        days, hours, mins, secs = (_number(match[g] or "0") for g in "dhms")
        total = days * 1440 + hours * 60 + mins + secs / 60
        return round(total) or None
    if match := _CLOCK.match(text):
        total = int(match[1]) * 60 + int(match[2])
        return total or None
    parts = _PART.findall(text)
    if not parts:
        return None
    if len(parts) == 1 and not parts[0][1]:
        # Nur eine Zahl: Minuten
        total = _number(parts[0][0])
        return round(total) or None
    total = 0.0
    for number, unit in parts:
        factor = _UNITS.get(unit.rstrip("."))
        if factor is None:
            return None
        total += _number(number) * factor
    return round(total) or None


def recipe_minutes(item: Mapping[str, Any]) -> int | None:
    """Gesamtdauer eines Rezepts: erst die Sekundenfelder, dann der Freitext."""
    seconds = item.get("total_time_seconds")
    if isinstance(seconds, int | float) and not isinstance(seconds, bool) and seconds > 0:
        return round(seconds / 60) or None
    parts = [item.get("prep_time_seconds"), item.get("perform_time_seconds")]
    if any(isinstance(s, int | float) and s for s in parts):
        total = sum(s for s in parts if isinstance(s, int | float) and not isinstance(s, bool))
        if total > 0:
            return round(total / 60) or None
    if minutes := parse_minutes(item.get("total_time")):
        return minutes
    prep = parse_minutes(item.get("prep_time"))
    perform = parse_minutes(item.get("perform_time"))
    if prep or perform:
        return (prep or 0) + (perform or 0)
    return None


def parse_catalog(
    response: Mapping[str, Any],
    *,
    tag_quick: str,
    tag_side: str,
    tag_side_prefix: str,
    limit: int,
    quick_criteria: Iterable[str] = ("tag",),
    quick_minutes: int = 30,
) -> Catalog:
    """Antwort von mealie.get_recipes in Gerichte und Beilagen aufteilen.

    Ein Gericht ist einfach, wenn alle gewählten Kriterien passen: „dauer“ (höchstens
    `quick_minutes` Minuten; unbekannte Dauer zählt als aufwendig) und/oder „tag“.
    """
    items: list[Mapping[str, Any]] = list(response.get("recipes", {}).get("items", []))
    quick = _norm(tag_quick)
    criteria = set(quick_criteria)
    side_tag = _norm(tag_side)
    prefix = _norm(tag_side_prefix)

    sides: dict[str, Side] = {}
    mains: list[tuple[Mapping[str, Any], list[str]]] = []
    for item in items:
        recipe_id = item.get("recipe_id")
        name = item.get("name")
        if not recipe_id or not name:
            continue
        tags = _names(item.get("tags"))
        if side_tag in {_norm(tag) for tag in tags}:
            sides[str(recipe_id)] = Side(
                str(recipe_id), str(name), item.get("image") or None, item.get("slug") or None
            )
        else:
            mains.append((item, tags))

    side_by_name = {_norm(side.name): side.recipe_id for side in sides.values()}
    dishes: dict[str, Dish] = {}
    unknown: dict[str, list[str]] = {}
    for item, tags in mains:
        side_ids: list[str] = []
        is_quick = False
        for tag in tags:
            norm = _norm(tag)
            if norm == quick:
                is_quick = True
            elif prefix and norm.startswith(prefix):
                side_name = norm.removeprefix(prefix).strip()
                if side_id := side_by_name.get(side_name):
                    if side_id not in side_ids:
                        side_ids.append(side_id)
                else:
                    unknown.setdefault(tag.strip(), []).append(str(item["name"]))
        recipe_id = str(item["recipe_id"])
        minutes = recipe_minutes(item)
        checks: list[bool] = []
        if "tag" in criteria:
            checks.append(is_quick)
        if "dauer" in criteria:
            checks.append(minutes is not None and minutes <= quick_minutes)
        description = str(item.get("description") or "").strip()
        dishes[recipe_id] = Dish(
            recipe_id=recipe_id,
            name=str(item["name"]),
            image=item.get("image") or None,
            quick=bool(checks) and all(checks),
            categories=tuple(_names(item.get("categories"))),
            side_ids=tuple(side_ids),
            slug=item.get("slug") or None,
            minutes=minutes,
            description=description or None,
        )

    return Catalog(
        dishes=dishes,
        sides=sides,
        unknown_side_tags={tag: tuple(names) for tag, names in sorted(unknown.items())},
        maybe_truncated=len(items) >= limit,
    )


def parse_mealplan(response: Mapping[str, Any]) -> list[PlanEntry]:
    """Antwort von mealie.get_mealplan in Einträge umwandeln, nach Datum sortiert."""
    entries: list[PlanEntry] = []
    for item in response.get("mealplan", []):
        recipe = item.get("recipe") or {}
        entries.append(
            PlanEntry(
                mealplan_id=int(item["mealplan_id"]),
                day=_as_date(item["mealplan_date"]),
                entry_type=_enum_value(item.get("entry_type", "")),
                recipe_id=str(recipe["recipe_id"]) if recipe.get("recipe_id") else None,
                title=item.get("title") or recipe.get("name") or None,
            )
        )
    entries.sort(key=lambda entry: (entry.day, entry.mealplan_id))
    return entries


@dataclass(frozen=True, slots=True)
class DayMeal:
    """Mittagessen eines Tages mit seinen Beilagen."""

    day: date
    recipe_id: str | None
    title: str
    side_ids: tuple[str, ...] = ()
    side_titles: tuple[str, ...] = ()

    @property
    def side_text(self) -> str | None:
        """Beilagen als Text, z. B. „Pommes und Salat“."""
        return join_names(self.side_titles) or None


def lunch_on(entries: Iterable[PlanEntry], day: date) -> DayMeal | None:
    """Mittagessen und Beilagen eines Tages; None, wenn nichts eingetragen ist."""
    lunch: PlanEntry | None = None
    sides: list[PlanEntry] = []
    for entry in entries:
        if entry.day != day:
            continue
        if entry.entry_type == ENTRY_LUNCH and lunch is None:
            lunch = entry
        elif entry.entry_type == ENTRY_SIDE:
            sides.append(entry)
    if lunch is None:
        return None
    return DayMeal(
        day=day,
        recipe_id=lunch.recipe_id,
        title=lunch.title or "",
        side_ids=tuple(s.recipe_id for s in sides if s.recipe_id),
        side_titles=tuple(s.title for s in sides if s.title),
    )


def join_names(names: Iterable[str | None]) -> str:
    """„A“, „A und B“, „A, B und C“."""
    items = [name for name in names if name]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " und " + items[-1]


def last_cooked(entries: Iterable[PlanEntry], today: date) -> dict[str, date]:
    """Letztes Datum bis einschließlich heute, an dem es ein Gericht mittags gab."""
    result: dict[str, date] = {}
    for entry in entries:
        if entry.entry_type != ENTRY_LUNCH or not entry.recipe_id or entry.day > today:
            continue
        if entry.day > result.get(entry.recipe_id, date.min):
            result[entry.recipe_id] = entry.day
    return result


def planned_after(entries: Iterable[PlanEntry], today: date) -> dict[str, date]:
    """Nächstes Datum nach heute, an dem ein Gericht mittags fest geplant ist."""
    result: dict[str, date] = {}
    for entry in entries:
        if entry.entry_type != ENTRY_LUNCH or not entry.recipe_id or entry.day <= today:
            continue
        if entry.day < result.get(entry.recipe_id, date.max):
            result[entry.recipe_id] = entry.day
    return result
