# Dashboard-Werkzeuge für Home Assistant

[English](README.md) · **Deutsch**

Die Dashboard-Werkzeuge prüfen Dashboards auf Fehler, Last und veraltete Einstellungen und wandeln sie zwischen nativen Karten, Mushroom und Bubble Card um. Das Original ändert sich nur, wenn ein Vorschlag dort ausdrücklich angewendet wird. Das Ergebnis ist ein neues Dashboard, in dem sich die Möglichkeiten vor der Entscheidung mit den eigenen Entitäten vergleichen lassen.

![Derselbe Abschnitt mit nativen Karten, Mushroom und Bubble Card](docs/images/cards.de.png)

## Funktionen

- **Prüfen:** findet Filter ohne Treffer, fehlende Entitäten, wirkungslose Einstellungen, abgekündigte Schlüssel, aufwendige Templates, ungenutzte Ressourcen und vieles mehr. Jeder Befund nennt Fundstelle, Grund, Vorschlag und was sich dadurch ändert.
- **Umwandeln:** zwischen nativen Karten, Mushroom und Bubble Card in jede Richtung. Entitäten, Namen, Bedienelemente, Aktionen, Sichtbarkeit und Layout bleiben gleich.
- **Entscheiden mit echten Karten:** Gibt es kein genaues Gegenstück, stehen die Möglichkeiten A, B und C mit den eigenen Entitäten nebeneinander. Das neue Dashboard folgt der Auswahl sofort.
- **Pop-ups:** Mit Bubble Card kann sich die Ansicht eines Raums als Pop-up öffnen.
- **Nichts verschwindet stillschweigend:** Der Bericht nennt alles, was fehlt, anders aussieht oder unbekannt ist. Zu jeder entfallenen Funktion stehen die betroffenen Karten und eine Alternative.
- **Raummeldungen bleiben:** Offene Fenster und Bewegung einer Bereichskarte stehen auch bei Mushroom und Bubble Card in der Raumkarte, auf Wunsch gesammelt oben oder in einer eigenen Ansicht.
- **Befunde abarbeiten:** Jeder Befund im Bericht lässt sich mit einem Knopf bearbeiten, akzeptieren oder 30 Tage zurückstellen. Viele Vorschläge lassen sich direkt im Original anwenden und wieder zurücknehmen.
- **Einzeln lösen:** Zu jedem Befund zeigt der Assistent die Lösung und das passende YAML zum Ersetzen, oder er wendet sie nach Bestätigung direkt an. Dafür braucht es kein neues Dashboard.
- **Links** führen in das neue Dashboard statt in das alte.
- Entscheidungen und Bericht bestehen nur aus nativen Karten, die Einrichtung läuft vollständig über die Oberfläche. Deutsch und Englisch.

![Auswahl, Ergebnis und Einzelheiten einer Prüfung](docs/images/check.de.png)

## Voraussetzungen

- Home Assistant 2026.12 oder neuer
- Ein neues Dashboard für das Ergebnis, weil eine Integration keines anlegen kann
- Zum Umwandeln: [Mushroom](https://github.com/piitaya/lovelace-mushroom) 5 oder [Bubble Card](https://github.com/Clooos/Bubble-Card) 3.2 oder neuer. Fehlen die Karten, zeigt der Assistent den Link zum Marketplace.

<!-- ha-marketplace:exclude-start -->
## Installation

[![Home Assistant öffnen und das Repository im Marketplace anzeigen.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=butchooka&repository=ha-dashboard-tools&category=integration)

1. Den Knopf oben anklicken. Oder **Marketplace** > **Über Link hinzufügen** öffnen und `https://github.com/butchooka/ha-dashboard-tools` eingeben.
2. **Installieren** wählen.

**Manuell:** Den Ordner `custom_components/dashboard_tools` in den Ordner `custom_components` der eigenen Konfiguration kopieren und Home Assistant neu starten.
<!-- ha-marketplace:exclude-end -->

## Konfiguration

[![Home Assistant öffnen und die Einrichtung starten.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=dashboard_tools)

1. **Einstellungen** > **Dashboards** > **Dashboard hinzufügen** öffnen und ein **Neues Dashboard von Grund auf** anlegen. Keine Karten hinzufügen, die Überschrift von Home Assistant stört nicht.
2. **Einstellungen** > **Geräte & Dienste** > **Integration hinzufügen** öffnen und **Dashboard-Werkzeuge** wählen. Das erste Projekt beginnt direkt danach. Für alle weiteren die Integration öffnen und **Dashboard prüfen oder umwandeln** wählen.
3. Dashboard und Ziel wählen. Eine Prüfung zählt zusätzlich 30 Sekunden lang Zustandsänderungen, um die Last zu messen.
4. Das Ergebnis ansehen und **Neues Dashboard erstellen** wählen. Mit **Befunde akzeptieren** geht eine Prüfung auch ganz ohne neues Dashboard.
5. Das neue Dashboard hat am Ende zwei zusätzliche Ansichten: **Entscheidungen** und **Bericht**. Die Fragen beantworten, alles andere im Dashboard ändert sich sofort mit.
6. **Abschließen** wählen. Das entfernt beide Ansichten und das Projekt, das neue Dashboard bleibt.

![Entscheidungen mit echten Karten](docs/images/decisions.de.png)

Die Karten unter **Entscheidungen** sind echt, Bedienen schaltet also die eigenen Geräte.

Wird das neue Dashboard vor dem Abschluss von Hand geändert, überschreibt es die Integration nicht mehr. Mit dem aktuellen Stand des Originals neu beginnen: beim Projekt das Zahnrad und dann **Neu berechnen** wählen.

### Befunde abarbeiten

![Bericht mit Knöpfen an jedem Befund](docs/images/report.de.png)

- **Bearbeiten** öffnet die Ansicht des Originals direkt im Bearbeitungsmodus. Der Bericht nennt Abschnitt und Karte, Überschriften zählen mit. Wenige Sekunden nach dem Speichern prüft sich der Bericht von selbst neu, erledigte Befunde verschwinden.
- **Im Original anwenden** setzt den Vorschlag nach einer Rückfrage sofort im Original um. Den Knopf gibt es nur, wenn die Integration die Änderung selbst vornehmen kann. **Letzte Änderung zurücknehmen** stellt den vorherigen Stand wieder her, solange dieselbe Ansicht danach nicht geändert wurde.
- **Akzeptieren** lässt alles, wie es ist, auch im neuen Dashboard. **Wieder anzeigen** macht das rückgängig. Kommt eine weitere Karte mit demselben Problem dazu, erscheint der Befund wieder.
- **30 Tage zurückstellen** blendet den Befund aus, danach erscheint er von selbst wieder.
- **Notiz** führt zur Integration. Dort beim Projekt das Zahnrad und **Befunde und Notizen** wählen. Hier lassen sich auch andere Zeiträume eintragen.
- **Neu prüfen** liest das Original sofort erneut, zum Beispiel nach Änderungen an Entitäten. Die Last wird dabei nicht neu gemessen, das macht **Neu berechnen** beim Projekt.

Diese Knöpfe funktionieren nur für Administratoren. Akzeptierte und zurückgestellte Befunde gelten je Dashboard und bleiben auch nach **Abschließen** gespeichert, bis die Integration entfernt wird. Dashboards aus YAML-Dateien lassen sich nur von Hand ändern.

### Befunde einzeln lösen

Beim Ergebnis einer Prüfung **Befunde einzeln lösen** und dann einen Befund wählen. Danach stehen dort Lösung, Fundstelle und das YAML der fertigen Karte:

- **Von Hand:** das YAML kopieren, die genannte Karte bearbeiten, **Code-Editor anzeigen** wählen und alles ersetzen. Bei mehreren Karten führt **Nächsten Schritt zeigen** weiter.
- **Jetzt im Original anwenden** ändert das Dashboard sofort. **Letzte Änderung zurücknehmen** steht danach beim Ergebnis.
- **So lassen und akzeptieren** blendet den Befund auch künftig aus.

Bei vielen Filterkarten steht zu jeder Karte, ob sie ersetzbar ist und warum andere bleiben sollten. Für aufwendige Templates gibt es einen fertigen Template-Sensor für die `configuration.yaml` und die passende Karte dazu. Diese beiden Schritte gehen nur von Hand.

Kurzes YAML steht zusätzlich ausklappbar im Bericht.

### YAML zum Kopieren

Statt **Neues Dashboard erstellen** lässt sich beim Ergebnis auch **YAML zum Kopieren anzeigen** wählen:

1. Die Adresse des neuen Dashboards eingeben, zum Beispiel `mein-dashboard`. Links zwischen den Ansichten enthalten sie.
2. Den angezeigten Text kopieren und im neuen Dashboard unter **Bearbeiten** > **Raw-Konfigurationseditor** einfügen.

Das YAML enthält alle Empfehlungen, aber keine Entscheidungen und keinen Bericht. Die Integration schreibt dabei nichts und legt kein Projekt an.

### Was geprüft wird

| Gruppe | Beispiele |
| --- | --- |
| Fehler | Filter ohne Treffer, übersetzte Wörter statt Zustände, fehlende Entitäten, unbekannte Schlüssel, zwei gleiche Karten gleichzeitig sichtbar, „nicht verfügbar“ sieht aus wie ein anderer Zustand |
| Zukunft | Abgekündigte Schlüssel mit Quelle, Projekte mit Nachfolger oder ohne Updates, Ansichten ohne Abschnitte |
| Last | Templates mit vielen Entitäten, lange Verlaufsdiagramme, viele Filterkarten, doppelte, ungenutzte und große Ressourcen |
| Vereinfachung | Filter für kurze Listen, mehrere Filter für dieselben Entitäten, zusätzliche Karten mit nur einer Verwendung, feste Farben, Standardwerte, doppelte Karten |

Kleine Korrekturen sind zusammen eine Frage. Alles andere lässt sich einzeln entscheiden.

Bei Filtern gilt:

- Kurze Listen werden zu Karten mit festen Entitäten. Filter nach Bereich, Etage, Label oder Gruppe bleiben, weil sie neue Geräte von selbst finden.
- Regeln, die gerade nichts treffen, stehen nur im Bericht. Vielleicht sind sie für später gedacht.

### Wie Karten umgewandelt werden

| Nativ | Mushroom | Bubble Card |
| --- | --- | --- |
| Kachel, Knopf und ähnliche Karten | Die Karte für die Domain, zum Beispiel Licht oder Rollladen | Knopf, Schieberegler, Rollladen, Klima, Mediaplayer oder Auswahl |
| Überschrift | Titel | Trennlinie |
| Badges | Template-Badge oder Chips | Leiste mit kleinen Knöpfen, in Ansichten ohne Abschnitte bleiben sie |
| Bereich | Template-Karte | Knopf, mit Pop-up |
| Entitäten, Glance | Bleibt oder wird zu einzelnen Karten | Bleibt oder wird zu einzelnen Karten |
| Diagramme, Wetter, Landkarte, Spezialkarten | Bleiben unverändert | Bleiben unverändert |

Auch Karten in Stapeln, bedingten Karten und Filterkarten werden umgewandelt.

### Entscheidungen

| Fall | Möglichkeiten |
| --- | --- |
| Ein Bedienelement oder eine Aktion hat kein Gegenstück | Ohne diese Funktion, mit Zusatzkarte oder die Originalkarte |
| Ein Template berechnet den Inhalt | Die Originalkarte, die ähnlichste Karte oder weglassen |
| Bereichskarte | Eine Karte, ein Pop-up oder die Originalkarte, eine Unteransicht |
| Meldungen einer Bereichskarte, zum Beispiel offene Fenster | In der Raumkarte, als Übersicht über den Räumen oder in einer eigenen Ansicht |

Gleiche Fälle werden gemeinsam entschieden, zum Beispiel für alle Räume.

## Bekannte Einschränkungen

- Automatisch erzeugte Dashboards lassen sich nicht prüfen oder umwandeln. Dashboards aus YAML-Dateien können nur das Original sein.
- Bei Mushroom zeigt die Raumkarte immer nur die erste Meldung, wie die kompakte Bereichskarte. Bubble Card zeigt alle.
- Neue Sensoren eines Raums erscheinen erst nach **Neu prüfen**, die Bereichskarte findet sie von selbst.
- Karten anderer Projekte bleiben, wie sie sind. Von [button-card](https://github.com/custom-cards/button-card) werden nur einfache Karten ohne Templates umgewandelt.
- Eigene Stile, zum Beispiel mit `card_mod`, werden nicht übernommen. Der Bericht nennt sie.
- Die Last ist eine Stichprobe von 30 Sekunden und zu anderen Tageszeiten anders.
- Die Regeln gelten für bestimmte Versionen der Karten. Ist eine neuere installiert, erscheint ein Hinweis unter **Einstellungen** > **System** > **Reparaturen**.

## Lizenz

[MIT](LICENSE)
