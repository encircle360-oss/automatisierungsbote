<!-- translated from docs/en/index.md sha256 7960ed31c0d558d541b8f49a0824cf34fa071aa5705c3b00b79b8d6c7bfec6bd -->
# Dokumentation von Automatisierungsbote

[English](../en/index.md)

Automatisierungsbote ist eine Frappe-App für ERPNext 16, die Geschäftsvorfälle nach Regeln automatisieren soll. Sie ist im Aufbau, und noch nichts davon ist einsatzfähig.

## Seiten

- [Architektur](architecture.md): wie die App in einen Kern und Pakete geteilt ist.
- [Entwicklung](development.md): wie Tests und Linter laufen, wie die Übersetzungen gleich gehalten werden und wie eine Änderung nach `main` kommt.

## Stand

Die App lässt sich auf einer Site mit ERPNext 16 installieren und zeigt ihren Arbeitsbereich mit dem Kasten „Über Automatisierungsbote“. Der Kern hält ein Register für Faktenquellen, Aktionen und Prüfungen; noch trägt kein Paket etwas darin ein. Die App bringt keinen DocType, kein benutzerdefiniertes Feld und keine Rolle mit und ändert kein Dokument von ERPNext.
