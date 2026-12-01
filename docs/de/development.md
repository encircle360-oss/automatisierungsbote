<!-- translated from docs/en/development.md sha256 6dff525e076a870574211d702358a99b993f06a5e210257446184a9c2fc321c6 -->
# Entwicklung

[English](../en/development.md)

## Einrichtung

Die App braucht Python 3.14. Die Tests ohne Bench, die Linter und die Sicherheitswerkzeuge kommen aus `requirements-dev.txt`:

```sh
python3.14 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pre-commit install
```

## Tests

- **Ohne Bench:** `pytest --cov` führt die Tests der Module ohne Frappe aus (Kern, Pakete und der Kasten „Über Automatisierungsbote“) und die Tests, die die Dateien der App, das Menü, die Übersetzungen und die Dokumentation lesen. Zeilen und Zweige der Module ohne Frappe sind zu 100 % abgedeckt, und darunter schlägt der Lauf fehl. Ohne Bench laufen nur die Testdateien, die unter `testpaths` in `pyproject.toml` stehen; eine neue Testdatei eines Moduls ohne Frappe wird deshalb dort eingetragen.
- **Mit Bench:** `bench --site <site> run-tests --app automatisierungsbote` führt alle Tests aus, auch die des Desks in `automatisierungsbote/tests/test_desk.py`. Eine Bench braucht eine Datenbank und mehrere Gigabyte Speicher; der CI-Job „Frappe site (ERPNext v16)“ baut eine aus Frappe und ERPNext `version-16`, installiert die App auf einer frischen Site, migriert, führt die Tests aus, entfernt die App und prüft die Site ohne sie.

## Linter

`pre-commit run --all-files` führt die Prüfungen aus `.pre-commit-config.yaml` aus, darunter `ruff` (Tabs, 110 Zeichen, doppelte Anführungszeichen, siehe `pyproject.toml`) und `zizmor` für die Workflows. Die CI führt zusätzlich die semgrep-Regeln von Frappe aus.

## Übersetzungen

Die Ausgangstexte der Oberfläche sind englisch. Jeder Text, den ein Benutzer liest, hat eine deutsche Zeile in `automatisierungsbote/translations/de.csv`; `test_translations.py` schlägt bei einem Text ohne Zeile fehl und bei einer Zeile, deren Text die App nicht mehr hat. Die Beschriftung jedes Felds der DocTypes der App hat eine zweite Zeile mit ihrem DocType als dritter Spalte, dem Kontext, in dem der Desk eine Beschriftung übersetzt: Frappe nimmt eine Zeile mit diesem Kontext vor einer Zeile ohne Kontext jeder App, sodass eine andere App neben dieser, die einen kurzen Text wie „Outcome“ für ihren eigenen Zweck übersetzt, die Beschriftung dieser App nie ändert. Der Test schlägt bei einem Feld ohne eine solche Zeile fehl. Die Sätze, mit denen eine Entscheidung dargestellt wird, stehen in `TEXTS` von `records/presentation.py` und der Ansichten eines Pakets (`packs/accounting/views.py`); ein benannter Platzhalter wie `{amount}` bleibt im deutschen Text erhalten, und jeder Grundcode eines Pakets und des Kerns hat einen Satz, was die Tests der Ansichten und der Darstellung prüfen.

Die Dokumentation gibt es auf Englisch (`docs/en/`, `README.md`, `CHANGELOG.md`) und auf Deutsch (`docs/de/`, `README.de.md`, `CHANGELOG.de.md`). `test_docs.py` hält beide gleich:

- Zu jeder englischen Seite gibt es eine deutsche Seite mit demselben Namen und umgekehrt.
- Beide haben dieselben Überschriften, in derselben Reihenfolge und auf denselben Ebenen.
- Jede Seite verlinkt ihren Spiegel.
- Die erste Zeile jeder deutschen Seite nennt die englische Seite, aus der sie übersetzt ist, und deren SHA-256, etwa `<!-- translated from docs/en/index.md sha256 … -->`. Jede Änderung an der englischen Seite ändert ihren SHA-256, und der Test schlägt fehl, bis die deutsche Seite nachgezogen ist und ihre erste Zeile den neuen SHA-256 trägt. Die Fehlermeldung zeigt die Zeile, die der Test erwartet.

Eine Änderung an der Dokumentation kommt deshalb mit beiden Sprachen im selben Pull Request. Erst die englische Seite schreiben, dann die deutsche, dann die erwartete erste Zeile aus dem fehlschlagenden Test übernehmen.

## Eine Änderung

- Test zuerst: ein Commit mit dem fehlschlagenden Test vor dem Commit, der ihn grün macht.
- Ein Pull Request, ein Thema, mit seiner Dokumentation in beiden Sprachen und seiner Zeile in beiden Changelogs.
- Vor einem Merge muss die CI grün sein: Tests mit und ohne Bench, Linter und die Sicherheitsprüfungen.

Die Regeln eines Beitrags stehen in [CONTRIBUTING.md](../../CONTRIBUTING.md) und [AGENTS.md](../../AGENTS.md).
