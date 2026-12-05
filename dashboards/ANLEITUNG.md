# Schritt 10: Dashboard „Essen“ und das Küchen-Tablet

Ein Dashboard mit zwei Ansichten:

| Ansicht | Adresse | Inhalt | Wer |
| --- | --- | --- | --- |
| Wünschen | `/essen/wuensche` | Speiseplan-Karte und Karte im Modus Kinder | Küchen-Tablet, Kinder mit eigenem Konto |
| Planen | `/essen/plan` | Speiseplan-Karte und Karte im Modus Erwachsene | ihr |

Fertig, wenn das Tablet direkt die Wunschseite zeigt und ihr am Handy die Planungsseite habt.

## 0. Voraussetzung: Integration installiert

Die Karten `wunschteller-card` und `wunschteller-speiseplan-card` kommen mit der Integration. Solange „Wunschteller“ nicht
eingerichtet ist, zeigt das Dashboard nur „Konfigurationsfehler: custom:wunschteller-card“.

1. Ordner `custom_components/wunschteller` nach `/config/custom_components/` kopieren.
2. Home Assistant neu starten.
3. Einstellungen → Geräte & Dienste → „Integration hinzufügen“ → „Wunschteller“:
   Mealie-Eintrag wählen, Kinder und Erwachsene auswählen.
4. Einmal die Seite neu laden (bei der Handy-App: App schließen und neu öffnen).

## 1. Dashboard anlegen

1. Einstellungen → Dashboards → „Dashboard hinzufügen“ → „Neues Dashboard von Grund auf“.
2. Titel `Essen`, Symbol `mdi:silverware-fork-knife`, Adresse `essen` (falls euer Dialog
   eine Adresse anbietet), „In der Seitenleiste anzeigen“ an, „Nur für Administratoren“ aus.
3. Dashboard öffnen → Stift → Menü ⋮ → „Raw-Konfigurationseditor“ → Inhalt von
   [essen.yaml](essen.yaml) einfügen → Speichern.

„Nur für Administratoren“ gilt immer für das ganze Dashboard, nicht für eine Ansicht.
Deshalb bleibt es aus, sonst käme das Tablet nicht an die Wunschseite.

## 2. Planungsseite nur für euch (optional)

Den Reiter „Planen“ könnt ihr für alle anderen ausblenden: In [essen.yaml](essen.yaml)
den Block `visible` bei der Ansicht „Planen“ einkommentieren und eure Benutzer-IDs
eintragen (Einstellungen → Personen → Benutzer → Benutzer öffnen).

Das blendet nur den Reiter aus; wer die Adresse `/essen/plan` kennt, sieht die Seite
trotzdem. Das ist unkritisch: Wer kein Erwachsener ist, bekommt dort nur die Übersicht,
und Festlegen, Kochen und Streichen lehnt die Integration ab.

## 3. Benutzer „Küche“

1. Einstellungen → Personen → Reiter „Benutzer“ → „Benutzer hinzufügen“
   (der Reiter erscheint im erweiterten Modus eures Profils).
   Name `Küche`, kein Administrator. Das Passwort legt ihr selbst fest.
2. Der Benutzer braucht keine Person. Legt Home Assistant trotzdem eine an, ist das
   egal, solange sie nicht unter „Konfigurieren“ des Wunschtellers als Kind oder
   Erwachsener eingetragen ist: Die Karte zeigt dann die Personenwahl, und Festlegen
   und Kochen bleiben gesperrt.
3. Auf dem Tablet mit „Küche“ anmelden, dann Profil (unten links) → Standard-Dashboard
   bzw. „Dashboard“ → „Essen“. Diese Einstellung gilt je Gerät. Das Dashboard öffnet
   immer mit seiner ersten Ansicht, also „Wünschen“.

## 4. Tablet als Kiosk mit Browser Mod

Browser Mod ist bei euch schon eingerichtet.

1. Auf dem Tablet mit „Küche“ angemeldet einmal die Seitenleiste → „Browser Mod“ öffnen
   und „Diesen Browser registrieren“ einschalten.
2. Am eigenen Rechner: Seitenleiste → „Browser Mod“ → „Frontend-Einstellungen“.
   Für den Benutzer „Küche“ (oder nur für den Tablet-Browser) setzen:
   - Kopfzeile ausblenden: Damit verschwinden auch die Reiter, das Tablet bleibt auf
     „Wünschen“.
   - Seitenleiste ausblenden
   - Standard-Dashboard: `essen`, falls eure Browser-Mod-Version das anbietet;
     sonst bleibt Schritt 3.3 zuständig.
3. Tablet neu laden. Es zeigt jetzt nur noch die Wunschseite.

Zum Zurückholen der Kopfzeile und Seitenleiste die Einstellung in Browser Mod wieder
entfernen.

## 5. Am Handy

„Essen“ in der Seitenleiste öffnen und zum Reiter „Planen“ wechseln. Im Browser führt
ein Lesezeichen auf `/essen/plan` direkt dorthin.

## 6. Prüfen

- Tablet: startet direkt in „Essen“ → „Wünschen“, ohne Kopfzeile und Seitenleiste.
  Kinder tippen ihr Bild an und wünschen.
- Handy (euer Konto): „Essen“ → „Planen“ zeigt Speiseplan mit geplanten Gerichten, offene Wünsche,
  Auswahl und Bildraster. Wer zusätzlich den Mealie-Plan als Kalender möchte, fügt die
  Standard-Karte „Kalender“ mit `calendar.mealie_mittagessen` hinzu.
- Ein Kind mit eigenem Konto sieht „Wünschen“ ohne Personenwahl.
