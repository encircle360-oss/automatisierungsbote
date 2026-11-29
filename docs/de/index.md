<!-- translated from docs/en/index.md sha256 b617a536b85245fc46b758085c2f1441e6d3792498a275db12e67818a42c2e14 -->
# Dokumentation von Automatisierungsbote

[English](../en/index.md)

Automatisierungsbote ist eine Frappe-App für ERPNext 16, die Geschäftsvorfälle nach Regeln automatisieren soll. Sie ist im Aufbau, und noch nichts davon ist einsatzfähig.

## Seiten

- [Architektur](architecture.md): wie die App in einen Kern und Pakete geteilt ist und was ein Paket erklärt.
- [Regelmodell](rules.md): Fakten, Bedingungen mit drei Werten, Regelversionen, Zustände und Modi, Ergebnisse, der Entscheidungsdatensatz und die Trefferquoten-Schwelle.
- [Datenmodell](data-model.md): die DocTypes des Kerns, wer was mit ihnen tun darf, wie eine Regelversion freigegeben und fortgeschrieben wird und was das Entscheidungsprotokoll festhält.
- [Engine](engine.md): wie ein gebuchtes Dokument ausgewertet, festgehalten und ausgeführt wird, die Generationen einer Auswertung, die Modi, der Durchlauf, was ein Paket für die Engine erklärt und was das Protokoll enthält.
- [Modellschritte](model-steps.md): die begrenzte Frage, die eine Regel einem Sprachmodell stellen darf, was geprüft, gesendet und festgehalten wird, die Schwelle für die automatische Ausführung, die Einrichtung über die Flow Models von Frappe und wie ein Paket eine Vorlage hinzufügt.
- [Betrieb](operation.md): die Rollen, die Einstellungen eines Unternehmens, die Arbeit mit Regeln und was eine Person mit einer Entscheidung tut.
- [Paket Buchhaltung](accounting.md): die Entscheidungen über Bankdaten und ihre Grundcodes, was das Paket auf einer Site liest, seine Einstellungen und die Belege, die seine Aktionen buchen und rückgängig machen.
- [Entwicklung](development.md): wie Tests und Linter laufen, wie die Übersetzungen gleich gehalten werden und wie eine Änderung nach `main` kommt.

## Stand

Die App lässt sich auf einer Site mit ERPNext 16 installieren und zeigt ihren Arbeitsbereich mit dem Kasten „Über Automatisierungsbote“. Der Kern hält ein Register für Auslöser, Faktenquellen, Aktionen, Prüfungen und Prompt-Vorlagen sowie das Regelmodell als reines Python: Bedingungen, Regelversionen, Zustände und Modi, Ergebnisse, den Entscheidungsdatensatz und die Trefferquoten-Schwelle. Das Paket Buchhaltung trägt seinen Auslöser, seine Fakten, Aktionen und Prüfungen ein. Das Paket Buchhaltung enthält die Entscheidungen über Bankdaten als reine Funktionen: Umbuchungen zwischen eigenen Konten, die Zahlung einer offenen Rechnung, Gebühren und Zinsen, Zahlungen auf gebuchte Verbindlichkeiten und die Sperren vor einer Buchung; auf einer Site bauen, buchen, gleichen ab und stornieren seine Aktionen die Belege dieser Entscheidungen, mit seinen Einstellungen je Unternehmen und ihrer Sperrliste. Die DocTypes des Kerns halten Regelversionen mit ihren Bedingungen, das Entscheidungsprotokoll mit seinen Prüfungen und die Einstellungen jedes Unternehmens; die App bringt die Rollen Automatisierungsbote Manager und Automatisierungsbote mit. Ein Manager schreibt, gibt frei und schreibt Regeln fort und bearbeitet die Entscheidungen im Protokoll, und das Protokoll kann nur die App selbst schreiben. Die Engine wertet jedes gebuchte Dokument, für das ein Auslöser gilt, im Hintergrund als handelnder Benutzer seines Unternehmens aus, hält je Auswertung eine Entscheidung fest, führt nur aus, was sicher und automatisch ist, holt alle 15 Minuten nach, was ihr entgangen ist, und vergleicht Schattenentscheidungen mit dem, was getan wurde. Die einzigen Felder, die die App DocTypes von ERPNext hinzufügt, sind `automation_decision` an Buchungssatz und Zahlung. Eine Regel kann einem Sprachmodell in ihrem Modellschritt eine begrenzte Frage stellen, über ein Flow Model des Flow-Moduls von Frappe; die Antwort wird streng gelesen, mit der Entscheidung festgehalten und nie noch einmal erfragt, und das Paket Buchhaltung bringt eine Beispielvorlage mit, die die Art einer Bankzeile einordnet.
