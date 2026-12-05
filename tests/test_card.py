"""Tests für die Karte: Anmeldung im Frontend und die Lage aus get_catalog.

Alle Daten sind frei erfunden.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL
from homeassistant.core import Context, HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.mealwish.const import CONF_MEALIE_EXTERNAL_URL, CONF_MEALIE_URL, DOMAIN
from custom_components.mealwish.frontend import CARD_URL

from .conftest import (
    KID_1,
    KID_2,
    MEALIE_HOST,
    MEALIE_TOKEN,
    NUDELN,
    POMMES,
    SCHNITZEL,
    SUPPE,
    FakeMealie,
    plan_item,
)


@pytest.fixture
def plan_soup(fake_mealie: FakeMealie, today: date) -> None:
    """Nur übermorgen steht etwas fest; sonst ist alles wählbar."""
    fake_mealie.plan = [plan_item(7, today + timedelta(days=2), "lunch", SUPPE, "Gemüsesuppe")]


async def _catalog(hass: HomeAssistant, context: Context | None = None) -> dict[str, Any]:
    return await hass.services.async_call(
        DOMAIN, "get_catalog", blocking=True, return_response=True, context=context
    )


def _module_urls(hass: HomeAssistant) -> list[str]:
    urls = hass.data[DATA_EXTRA_MODULE_URL]
    return list(getattr(urls, "urls", urls))


async def test_card_is_registered(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_client: ClientSessionGenerator
) -> None:
    """Die Karte wird ausgeliefert und als Modul angemeldet, mit Prüfwert in der Adresse."""
    urls = [url for url in _module_urls(hass) if url.startswith(CARD_URL)]
    assert len(urls) == 1
    assert "?v=" in urls[0]

    client = await hass_client()
    response = await client.get(urls[0])
    assert response.status == 200
    body = await response.text()
    assert 'customElements.define("mealwish-card"' in body
    assert "mealwish-card-editor" in body


async def test_situation_for_the_card(
    hass: HomeAssistant, plan_soup: None, loaded_entry: MockConfigEntry, today: date
) -> None:
    """Kinder, Wünsche, Fenster und Tage stehen in der Antwort."""
    for person, recipe_id, side in ((KID_1, NUDELN, None), (KID_1, SCHNITZEL, POMMES)):
        data = {"person": person, "recipe_id": recipe_id}
        if side:
            data["side_ids"] = side
        await hass.services.async_call(DOMAIN, "wish", data, blocking=True)
    await hass.async_block_till_done()

    response = await _catalog(hass)
    assert response["ich"] == {"rolle": "adult", "person": None}
    assert response["grenzen"] == {
        "wuensche": 7,
        "einfach": 7,
        "aufwendig": 2,
        "sperrtage": 14,
        "tage": 7,
    }

    kids = {kid["person"]: kid for kid in response["kinder"]}
    assert set(kids) == {KID_1, KID_2}
    one = kids[KID_1]
    assert one["name"] == "Mia"  # nur der Vorname
    assert one["liste"] == "todo.wishes_kind_eins"
    assert [w["gericht"] for w in one["wuensche"]] == [NUDELN, SCHNITZEL]
    # Wünsche im Fenster sind nur Vorschläge und bleiben zurücknehmbar.
    assert all("gesperrt" not in w for w in one["wuensche"])
    assert one["frei"] == 5
    assert one["aufwendig_frei"] == 1
    assert one["beliebt"] == {NUDELN: 1, SCHNITZEL: 1}
    assert one["beilage_vorauswahl"] == {SCHNITZEL: [POMMES]}
    assert one["wartet_tage"] == 0
    assert kids[KID_2]["wuensche"] == []
    assert kids[KID_2]["wartet_tage"] is None
    assert response["familie_beliebt"] == {NUDELN: 1, SCHNITZEL: 1}

    window = {entry["gericht"]: entry for entry in response["fenster"]}
    assert set(window) >= {NUDELN, SCHNITZEL}
    assert window[SCHNITZEL]["herkunft"] == "wish"
    assert window[SCHNITZEL]["beilagen"] == [{"person": KID_1, "beilagen": [POMMES]}]
    assert window[SCHNITZEL]["beschreibung"].startswith("Wunsch: Mia")

    days = response["tage"]
    # Mehr Tage als der Speiseplan, damit die Speiseplan-Karte weiter vorausschauen kann.
    assert len(days) == 14
    assert days[0]["datum"] == today.isoformat()
    assert days[0]["name"] is None
    assert days[2]["gericht"] == SUPPE
    assert days[2]["name"] == "Gemüsesuppe"
    # „Früher“ zeigt ebenso viele Tage bis gestern.
    past = response["vergangen"]
    assert len(past) == len(days)
    assert past[0]["datum"] == (today - timedelta(days=14)).isoformat()
    assert past[-1]["datum"] == (today - timedelta(days=1)).isoformat()

    assert response["fenster_liste"] == "todo.planned_dishes"
    # Der Sensor heißt im Test-HA englisch; die Karte nimmt die Adresse aus der Antwort.
    sensors = [e for e in response["entitaeten"] if e.startswith("sensor.mealwish_")]
    assert len(sensors) == 1
    assert set(response["entitaeten"]) - set(sensors) == {
        "todo.planned_dishes",
        "todo.wishes_kind_eins",
        "todo.wishes_kind_zwei",
    }


async def test_role_of_the_caller(hass: HomeAssistant, loaded_entry: MockConfigEntry) -> None:
    """Die Karte erfährt, wer sie bedient, und blendet danach Personenwahl und Knöpfe aus."""
    kitchen = await hass.auth.async_create_user("Küche")
    response = await _catalog(hass, Context(user_id=kitchen.id))
    assert response["ich"] == {"rolle": "shared", "person": None}

    kid_user = await hass.auth.async_create_user("Kind Eins")
    state = hass.states.get(KID_1)
    hass.states.async_set(KID_1, state.state, {**state.attributes, "user_id": kid_user.id})
    response = await _catalog(hass, Context(user_id=kid_user.id))
    assert response["ich"] == {"rolle": "kid", "person": KID_1}


async def test_wish_day_is_a_hint(
    hass: HomeAssistant, plan_soup: None, loaded_entry: MockConfigEntry, today: date
) -> None:
    """Der Wunschtag steht in der To-do-Liste, im Fenster und in der Karte, plant aber nichts."""
    day = today + timedelta(days=4)
    for person in (KID_1, KID_2):
        await hass.services.async_call(
            DOMAIN,
            "wish",
            {"person": person, "recipe_id": NUDELN, "wish_day": day.isoformat()},
            blocking=True,
        )
    await hass.async_block_till_done()

    items = await hass.services.async_call(
        "todo",
        "get_items",
        {"entity_id": "todo.wishes_kind_eins"},
        blocking=True,
        return_response=True,
    )
    assert items["todo.wishes_kind_eins"]["items"][0]["due"] == day.isoformat()

    response = await _catalog(hass)
    one = next(k for k in response["kinder"] if k["person"] == KID_1)
    assert one["wuensche"][0]["wunschtag"] == day.isoformat()
    hint_day = next(d for d in response["tage"] if d["datum"] == day.isoformat())
    assert hint_day["wunschtage"] == [
        {"person": KID_1, "gericht": NUDELN},
        {"person": KID_2, "gericht": NUDELN},
    ]
    # Mealie bekommt nichts: Der Tag ist nur ein Hinweis.
    assert hint_day["name"] is None
    entry = next(e for e in response["fenster"] if e["gericht"] == NUDELN)
    assert "wünscht sich" in entry["beschreibung"]


async def test_link_to_mealie(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Jedes Gericht hat einen Link auf seine Seite in Mealie; die Gruppe wird nur einmal geholt."""
    aioclient_mock.get(f"{MEALIE_HOST}/api/groups/self", json={"slug": "familie"})
    for _ in range(2):
        response = await _catalog(hass)
    dish = next(d for d in response["gerichte"] if d["id"] == SCHNITZEL)
    assert dish["mealie"] == f"{MEALIE_HOST}/g/familie/r/schnitzel"
    assert aioclient_mock.call_count == 1
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == f"Bearer {MEALIE_TOKEN}"


async def test_link_external_address(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Der Link nimmt die externe Adresse; die Gruppe holt Home Assistant über die interne."""
    hass.config_entries.async_update_entry(
        loaded_entry,
        options={
            **loaded_entry.options,
            CONF_MEALIE_URL: "http://mealie:9000",
            CONF_MEALIE_EXTERNAL_URL: "https://mealie.example.test",
        },
    )
    await hass.async_block_till_done()
    aioclient_mock.get("http://mealie:9000/api/groups/self", json={"slug": "familie"})
    response = await _catalog(hass)
    dish = next(d for d in response["gerichte"] if d["id"] == SCHNITZEL)
    assert dish["mealie"] == "https://mealie.example.test/g/familie/r/schnitzel"


async def test_link_ignores_internal_address(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Ohne externe Adresse gilt die der Mealie-Integration, nie die interne für Bilder."""
    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, CONF_MEALIE_URL: "http://mealie:9000"}
    )
    await hass.async_block_till_done()
    aioclient_mock.get("http://mealie:9000/api/groups/self", json={"slug": "familie"})
    response = await _catalog(hass)
    dish = next(d for d in response["gerichte"] if d["id"] == SCHNITZEL)
    assert dish["mealie"] == f"{MEALIE_HOST}/g/familie/r/schnitzel"


async def test_link_without_group(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Antwortet Mealie nicht, gilt die Standardgruppe; beim nächsten Abruf wird neu gefragt."""
    aioclient_mock.get(f"{MEALIE_HOST}/api/groups/self", status=500)
    for _ in range(2):
        response = await _catalog(hass)
    dish = next(d for d in response["gerichte"] if d["id"] == SCHNITZEL)
    assert dish["mealie"] == f"{MEALIE_HOST}/g/home/r/schnitzel"
    assert aioclient_mock.call_count == 2
