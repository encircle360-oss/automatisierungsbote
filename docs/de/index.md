<!-- translated from docs/en/index.md sha256 28a1ae4966583a79a6b8bec39a2c05c4850b0aa9d18181c434a029dabff24f10 -->
# Dokumentation von Automatisierungsbote

[English](../en/index.md)

Automatisierungsbote ist eine Frappe-App für ERPNext 16, die Geschäftsvorfälle nach Regeln automatisieren soll. Sie ist im Aufbau, und noch nichts davon ist einsatzfähig.

## Seiten

- [Architektur](architecture.md): wie die App in einen Kern und Pakete geteilt ist und was ein Paket erklärt.
- [Regelmodell](rules.md): Fakten, Bedingungen mit drei Werten, Regelversionen, Zustände und Modi, Ergebnisse, der Entscheidungsdatensatz und die Trefferquoten-Schwelle.
- [Paket Buchhaltung](accounting.md): die Entscheidungen über Bankdaten und ihre Grundcodes.
- [Entwicklung](development.md): wie Tests und Linter laufen, wie die Übersetzungen gleich gehalten werden und wie eine Änderung nach `main` kommt.

## Stand

Die App lässt sich auf einer Site mit ERPNext 16 installieren und zeigt ihren Arbeitsbereich mit dem Kasten „Über Automatisierungsbote“. Der Kern hält ein Register für Auslöser, Faktenquellen, Aktionen, Prüfungen und Prompt-Vorlagen sowie das Regelmodell als reines Python: Bedingungen, Regelversionen, Zustände und Modi, Ergebnisse, den Entscheidungsdatensatz und die Trefferquoten-Schwelle. Noch trägt kein Paket etwas ein, und nichts wertet Dokumente aus. Das Paket Buchhaltung enthält die Entscheidungen über Bankdaten als reine Funktionen: Umbuchungen zwischen eigenen Konten, die Zahlung einer offenen Rechnung, Gebühren und Zinsen, Zahlungen auf gebuchte Verbindlichkeiten und die Sperren vor einer Buchung. Die App bringt keinen DocType, kein benutzerdefiniertes Feld und keine Rolle mit und ändert kein Dokument von ERPNext.
