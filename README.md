# Wunschteller – Essensplanung für Home Assistant

Kinder wünschen sich Gerichte aus Mealie, Erwachsene legen fest und kochen. Fair über
Wartezeiten, mit einem rollierenden Speiseplan für die nächsten Tage und Bildern aus Mealie.

## Was dabei ist

- **Integration** `custom_components/wunschteller`
  - To-do-Liste je Kind (`todo.wuensche_<vorname>`) und der Speiseplan (`todo.speiseplan`)
  - `sensor.wunschteller_essen_heute` mit Bild
  - Aktionen `wunschteller.wuenschen`, `festlegen`, `heute_kochen`, `streichen`, `katalog_abrufen`
  - Geräte-Auslöser „Gericht kommt in den Speiseplan“, „Wunsch erfüllt“, „Heute gekocht“
  - Bild-Durchleitung von Mealie über Home Assistant
- **Karte** `custom:wunschteller-card` mit den Modi `kinder` und `erwachsene`; die Integration
  meldet sie selbst im Frontend an
- **Blaupausen** in `blueprints/automation/wunschteller`: Push bei neuem Gericht im Speiseplan,
  Erinnerung, Ansage
- **Dashboard** `dashboards/essen.yaml` mit den Ansichten „Wünschen“ und „Planen“,
  Anleitung in [dashboards/ANLEITUNG.md](dashboards/ANLEITUNG.md)

## Voraussetzungen

- Home Assistant 2026.10 oder neuer (getestet mit 2026.10.4)
- Mealie mit der offiziellen Mealie-Integration in Home Assistant
- Personen für alle Kinder und Erwachsenen; Erwachsene mit Home-Assistant-Benutzer
- Für das Küchen-Tablet optional Browser Mod

## Installation

**HACS:** HACS → Menü ⋮ → „Benutzerdefinierte Repositories“ →
`https://github.com/wassy92x/hass_wunschteller`, Typ „Integration“. Danach „Wunschteller“
herunterladen und Home Assistant neu starten. Oder direkt:

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=wassy92x&repository=hass_wunschteller&category=integration)

**Von Hand:** Den Ordner `custom_components/wunschteller` nach
`/config/custom_components/wunschteller` kopieren und Home Assistant neu starten.

## Einrichtung

Einstellungen → Geräte & Dienste → „Integration hinzufügen“ → „Wunschteller“:

- Mealie-Integration
- Kinder und Erwachsene
- Mealie-Adresse für Bilder (so, wie Home Assistant Mealie erreicht)

Unter „Konfigurieren“ lassen sich Personen, Abwesenheits-Helfer, Tags und Grenzen ändern.

Danach das Dashboard nach [dashboards/ANLEITUNG.md](dashboards/ANLEITUNG.md) anlegen und
die Blaupausen importieren:

- [Push, wenn ein Gericht in den Speiseplan kommt](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_wunschteller%2Fmain%2Fblueprints%2Fautomation%2Fwunschteller%2Fgericht_im_speiseplan.yaml)
- [Erinnerung, wenn heute nichts eingetragen ist](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_wunschteller%2Fmain%2Fblueprints%2Fautomation%2Fwunschteller%2Ferinnerung.yaml)
- [Ansage „Heute gibt es …“](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_wunschteller%2Fmain%2Fblueprints%2Fautomation%2Fwunschteller%2Fansage.yaml)

## Entwicklung

Home Assistant läuft nur unter Linux. Unter Linux oder macOS:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
```

Unter Windows im Docker-Container:

```bash
docker run --rm -v "$PWD:/src:ro" python:3.14 bash -c \
  "cp -r /src/. /work && cd /work && pip install -q -r requirements_test.txt && pytest -p no:cacheprovider"
```

Die Tests nutzen nur frei erfundene Daten.

## Lizenz

[MIT](LICENSE)
