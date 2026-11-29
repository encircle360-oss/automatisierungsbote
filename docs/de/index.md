<!-- translated from docs/en/index.md sha256 f44b6fb253314c82ec40a46e6e310ef3376c81fc308b580c4dba6a4326f09139 -->
# Dokumentation von Automatisierungsbote

[English](../en/index.md)

Automatisierungsbote ist eine Frappe-App für ERPNext 16, die Geschäftsvorfälle nach Regeln automatisieren soll. Sie ist im Aufbau, und noch nichts davon ist einsatzfähig.

## Seiten

- [Architektur](architecture.md): wie die App in einen Kern und Pakete geteilt ist und was ein Paket erklärt.
- [Regelmodell](rules.md): Fakten, Bedingungen mit drei Werten, Regelversionen, Zustände und Modi, Ergebnisse, der Entscheidungsdatensatz und die Trefferquoten-Schwelle.
- [Datenmodell](data-model.md): die DocTypes des Kerns, wer was mit ihnen tun darf, wie eine Regelversion freigegeben und fortgeschrieben wird und was das Entscheidungsprotokoll festhält.
- [Engine](engine.md): wie ein gebuchtes Dokument ausgewertet, festgehalten und ausgeführt wird, die Generationen einer Auswertung, die Modi, der Durchlauf, was ein Paket für die Engine erklärt und was das Protokoll enthält.
- [Betrieb](operation.md): die Rollen, die Einstellungen eines Unternehmens, die Arbeit mit Regeln und was eine Person mit einer Entscheidung tut.
- [Erste Schritte für die Buchhaltung](first-steps.md): von den Einstellungen und den Startregeln über den Schatten und den Vergleich bis zur automatischen Buchung und ihrem Rückgängigmachen.
- [Paket Buchhaltung](accounting.md): die Entscheidungen über Bankdaten und ihre Grundcodes, was das Paket auf einer Site liest, seine Einstellungen, die Belege, die seine Aktionen buchen und rückgängig machen, den Schattenvergleich und die Startregeln.
- [Entwicklung](development.md): wie Tests und Linter laufen, wie die Übersetzungen gleich gehalten werden und wie eine Änderung nach `main` kommt.

## Stand

Die App lässt sich auf einer Site mit ERPNext 16 installieren und zeigt ihren Arbeitsbereich mit dem Kasten „Über Automatisierungsbote“. Der Kern hält ein Register für Auslöser, Faktenquellen, Aktionen, Prüfungen und Prompt-Vorlagen sowie das Regelmodell als reines Python: Bedingungen, Regelversionen, Zustände und Modi, Ergebnisse, den Entscheidungsdatensatz und die Trefferquoten-Schwelle. Das Paket Buchhaltung trägt seinen Auslöser, seine Fakten, Aktionen und Prüfungen ein. Das Paket Buchhaltung enthält die Entscheidungen über Bankdaten als reine Funktionen: Umbuchungen zwischen eigenen Konten, die Zahlung einer offenen Rechnung, Gebühren und Zinsen, Zahlungen auf gebuchte Verbindlichkeiten und die Sperren vor einer Buchung; auf einer Site bauen, buchen, gleichen ab und stornieren seine Aktionen die Belege dieser Entscheidungen, mit seinen Einstellungen je Unternehmen und ihrer Sperrliste; sein Vergleicher sagt der Engine, ob ein Mensch eine Zeile einer Schattenentscheidung so abgeglichen hat, wie es die Regel getan hätte, und seine Startregeln geben einem Unternehmen je einen Regelentwurf für jeden Fall, den das Paket bucht. Die DocTypes des Kerns halten Regelversionen mit ihren Bedingungen, das Entscheidungsprotokoll mit seinen Prüfungen und die Einstellungen jedes Unternehmens; die App bringt die Rollen Automatisierungsbote Manager und Automatisierungsbote mit. Ein Manager schreibt, gibt frei und schreibt Regeln fort und bearbeitet die Entscheidungen im Protokoll, und das Protokoll kann nur die App selbst schreiben. Die Engine wertet jedes gebuchte Dokument, für das ein Auslöser gilt, im Hintergrund als handelnder Benutzer seines Unternehmens aus, hält je Auswertung eine Entscheidung fest, führt nur aus, was sicher und automatisch ist, holt alle 15 Minuten nach, was ihr entgangen ist, und vergleicht Schattenentscheidungen mit dem, was getan wurde. Die einzigen Felder, die die App DocTypes von ERPNext hinzufügt, sind `automation_decision` an Buchungssatz und Zahlung.
