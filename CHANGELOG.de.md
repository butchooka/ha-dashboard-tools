# Changelog

[English](CHANGELOG.md) · **Deutsch**

Das Format folgt [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), die Versionen folgen [Semantic Versioning](https://semver.org/lang/de/).

## [Unreleased]

Erste Version zum Testen, geplant als 0.1.0.

### Added

- Prüfung von Dashboards auf Fehler und abgekündigte Einstellungen
- Umwandlung zwischen nativen Karten, Mushroom und Bubble Card in jede Richtung
- Neues Dashboard mit den Vorschlägen, das Original wird nur gelesen
- Auf Wunsch stattdessen YAML zum Kopieren in ein eigenes Dashboard
- Entscheidungen mit den Möglichkeiten A, B und C als echte Karten und ein Bericht mit allen Unterschieden
- Meldungen der Räume, zum Beispiel offene Fenster und Bewegung, in den Karten von Mushroom und Bubble Card, als Übersicht oder in einer eigenen Ansicht
- Alle entfallenen Funktionen mit betroffenen Karten und einer Alternative, schon bevor das neue Dashboard entsteht
- Knöpfe im Bericht, um einen Befund im Original zu bearbeiten, zu akzeptieren, 30 Tage zurückzustellen und neu zu prüfen
- Akzeptierte Befunde bleiben bei späteren Prüfungen akzeptiert, auf Wunsch mit Notiz
- Jetzt und neu im Vergleich bei jedem Befund mit fertigem Vorschlag, im Bericht und im Assistenten
- **Befunde einzeln ansehen:** im Assistenten zu jedem Befund der Vergleich und das YAML zum Ersetzen der Karte, auch ohne neues Dashboard
- YAML zum Ersetzen auch ausklappbar im Bericht
- Bei übersetzten Wörtern in Filtern steht dabei, wie viele Entitäten die Karte jetzt und danach zeigt, und welche gerade falsch angezeigt oder ausgeblendet werden
- Neue Namen für abgekündigte Schlüssel werden nur vorgeschlagen, wenn die installierte Karte sie schon kennt. Der Grundriss versteht `data` statt `service_data` zum Beispiel erst ab ha-floorplan 1.1.6
- Änderungen einer künftigen Home-Assistant-Version erscheinen erst, wenn sie installiert ist. Was Home Assistant selbst umwandelt, wird nicht gemeldet
- Automatische neue Prüfung, sobald das Original gespeichert wird
- Pop-ups für Räume mit Bubble Card und Unteransichten aus Pop-ups auf dem Rückweg
- Regeln für die Karten in eigenen Dateien, mit den passenden Versionen und einem Hinweis, wenn eine installierte Karte neuer ist
- Deutsch und Englisch

### Removed

- Gegenüber den bisherigen Testständen: die Gruppen Last und Vereinfachung samt Messung, der Hinweis auf Ansichten ohne Abschnitte und das direkte Anwenden im Original mit den Aktionen `apply_finding` und `undo`. Diese Vorschläge hingen vom Zweck der Karte ab, den die Prüfung nicht kennt.
