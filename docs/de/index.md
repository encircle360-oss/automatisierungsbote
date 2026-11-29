<!-- translated from docs/en/index.md sha256 38cca5b2efc4db77233c33c5b4b6668649fa4a4292124b242c2440e9a9b283af -->
# Dokumentation von Automatisierungsbote

[English](../en/index.md)

Automatisierungsbote ist eine Frappe-App für ERPNext 16, die Geschäftsvorfälle nach Regeln automatisieren soll. Sie ist im Aufbau, und noch nichts davon ist einsatzfähig.

## Seiten

- [Architektur](architecture.md): wie die App in einen Kern und Pakete geteilt ist.
- [Paket Buchhaltung](accounting.md): die Entscheidungen über Bankdaten und ihre Grundcodes.
- [Entwicklung](development.md): wie Tests und Linter laufen, wie die Übersetzungen gleich gehalten werden und wie eine Änderung nach `main` kommt.

## Stand

Die App lässt sich auf einer Site mit ERPNext 16 installieren und zeigt ihren Arbeitsbereich mit dem Kasten „Über Automatisierungsbote“. Der Kern hält ein Register für Faktenquellen, Aktionen und Prüfungen; noch trägt kein Paket etwas darin ein. Das Paket Buchhaltung enthält die Entscheidungen über Bankdaten als reine Funktionen: Umbuchungen zwischen eigenen Konten, die Zahlung einer offenen Rechnung, Gebühren und Zinsen, Zahlungen auf gebuchte Verbindlichkeiten und die Sperren vor einer Buchung. Die App bringt keinen DocType, kein benutzerdefiniertes Feld und keine Rolle mit und ändert kein Dokument von ERPNext.
