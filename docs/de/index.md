<!-- translated from docs/en/index.md sha256 f050a605490e926f2670055c7e45f64368d16a625c621462322c2aa40c9a7af7 -->
# Dokumentation von Automatisierungsbote

[English](../en/index.md)

Automatisierungsbote ist eine Frappe-App für ERPNext 16, die Geschäftsvorfälle nach Regeln automatisieren soll. Sie ist im Aufbau, und noch nichts davon ist einsatzfähig.

## Seiten

- [Architektur](architecture.md): wie die App in einen Kern und Pakete geteilt ist und was ein Paket erklärt.
- [Regelmodell](rules.md): Fakten, Bedingungen mit drei Werten, Regelversionen, Zustände und Modi, Ergebnisse, der Entscheidungsdatensatz und die Trefferquoten-Schwelle.
- [Paket Buchhaltung](accounting.md): die Entscheidungen über Bankdaten und ihre Grundcodes, was das Paket auf einer Site liest, seine Einstellungen und die Belege, die seine Aktionen buchen und rückgängig machen.
- [Entwicklung](development.md): wie Tests und Linter laufen, wie die Übersetzungen gleich gehalten werden und wie eine Änderung nach `main` kommt.

## Stand

Die App lässt sich auf einer Site mit ERPNext 16 installieren und zeigt ihren Arbeitsbereich mit dem Kasten „Über Automatisierungsbote“. Der Kern hält ein Register für Auslöser, Faktenquellen, Aktionen, Prüfungen und Prompt-Vorlagen sowie das Regelmodell als reines Python: Bedingungen, Regelversionen, Zustände und Modi, Ergebnisse, den Entscheidungsdatensatz und die Trefferquoten-Schwelle. Das Paket Buchhaltung trägt seinen Auslöser, seine Fakten, Aktionen und Prüfungen ein, aber noch wertet nichts Dokumente aus. Das Paket Buchhaltung enthält die Entscheidungen über Bankdaten als reine Funktionen: Umbuchungen zwischen eigenen Konten, die Zahlung einer offenen Rechnung, Gebühren und Zinsen, Zahlungen auf gebuchte Verbindlichkeiten und die Sperren vor einer Buchung; auf einer Site bauen, buchen, gleichen ab und stornieren seine Aktionen die Belege dieser Entscheidungen. Die App bringt als einzige DocTypes die Einstellungen des Pakets Buchhaltung je Unternehmen mit ihrer Sperrliste mit und kein benutzerdefiniertes Feld; von sich aus ändert sie kein Dokument von ERPNext.
