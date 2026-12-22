# TODO

## Ziele

- Gewachsene Dashboards einfacher und sparsamer machen, ohne etwas unbemerkt zu verlieren
- Kartenfamilie wechseln können, auch wieder zurück
- Das Original bleibt immer unverändert

## Als Nächstes

- Test in einer echten Instanz: erst eine Prüfung, dann eine Umwandlung nach Mushroom, danach nach Bubble Card
- Nach dem Update auf Home Assistant 2027.1 die Regeln in `rules/native.json` anpassen: Kacheln bekommen `primary` und `secondary`, Badges `label` und `content`
- Auf GitHub unter **Settings > Actions > General** Pull Requests durch GitHub Actions erlauben, sonst kann der wöchentliche Abgleich keinen anlegen
- Nach dem Test: Version 0.1.0 mit Datum in beide Changelogs eintragen und als GitHub-Release veröffentlichen
- Auf GitHub Beschreibung und Topics setzen, damit die Marketplace-Prüfung besteht

## Ideen

- button-card mit Vorlagen und Zuständen besser lesen
- Mindestversionen der installierten Karten mit Home Assistant vergleichen
- Aufwendige Templates auf Wunsch direkt als Helfer anlegen
- Fußleiste von Bubble Card als Navigation zwischen den Ansichten vorschlagen
- Mehrere Dashboards gemeinsam prüfen

## Offene Fragen

- Soll das neue Dashboard das alte am Ende auf Wunsch ersetzen? Bisher bleiben beide nebeneinander.
- Sind 30 Sekunden Messung genug, oder sollte die Dauer wählbar sein?
