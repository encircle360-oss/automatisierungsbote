<!-- translated from docs/en/index.md sha256 1eb00a35c6051205bd21c5aa87c13a43c0d3ad71a29916c92a170ecab88e38b4 -->
# Dokumentation von Automatisierungsbote

[English](../en/index.md)

Automatisierungsbote ist eine Frappe-App für ERPNext 16, die Geschäftsvorfälle nach Regeln automatisieren soll. Sie ist im Aufbau, und noch nichts davon ist einsatzfähig.

## Seiten

- [Architektur](architecture.md): wie die App in einen Kern und Pakete geteilt ist und was ein Paket erklärt.
- [Regelmodell](rules.md): Fakten, Bedingungen mit drei Werten, Regelversionen, Zustände und Modi, Ergebnisse, der Entscheidungsdatensatz und die Trefferquoten-Schwelle.
- [Datenmodell](data-model.md): die DocTypes des Kerns, wer was mit ihnen tun darf, wie eine Regelversion freigegeben und fortgeschrieben wird und was das Entscheidungsprotokoll festhält.
- [Betrieb](operation.md): die Rollen, die Einstellungen eines Unternehmens, die Arbeit mit Regeln und was eine Person mit einer Entscheidung tut.
- [Paket Buchhaltung](accounting.md): die Entscheidungen über Bankdaten und ihre Grundcodes.
- [Entwicklung](development.md): wie Tests und Linter laufen, wie die Übersetzungen gleich gehalten werden und wie eine Änderung nach `main` kommt.

## Stand

Die App lässt sich auf einer Site mit ERPNext 16 installieren und zeigt ihren Arbeitsbereich mit dem Kasten „Über Automatisierungsbote“. Der Kern hält ein Register für Auslöser, Faktenquellen, Aktionen, Prüfungen und Prompt-Vorlagen sowie das Regelmodell als reines Python: Bedingungen, Regelversionen, Zustände und Modi, Ergebnisse, den Entscheidungsdatensatz und die Trefferquoten-Schwelle. Noch trägt kein Paket etwas ein, und nichts wertet Dokumente aus. Das Paket Buchhaltung enthält die Entscheidungen über Bankdaten als reine Funktionen: Umbuchungen zwischen eigenen Konten, die Zahlung einer offenen Rechnung, Gebühren und Zinsen, Zahlungen auf gebuchte Verbindlichkeiten und die Sperren vor einer Buchung. Die DocTypes des Kerns halten Regelversionen mit ihren Bedingungen, das Entscheidungsprotokoll mit seinen Prüfungen und die Einstellungen jedes Unternehmens; die App bringt die Rollen Automatisierungsbote Manager und Automatisierungsbote mit. Ein Manager schreibt, gibt frei und schreibt Regeln fort und bearbeitet die Entscheidungen im Protokoll, und das Protokoll kann nur die App selbst schreiben. Noch wertet keine Engine Dokumente aus, und die App fügt keinem DocType von ERPNext ein Feld hinzu.
