<!-- translated from CHANGELOG.md sha256 ccf88ebc1cefbca912c77c3baaf48ce3fd74401c5f4846ca1ac0bcb1ad1f9301 -->
# Änderungen

[English](CHANGELOG.md)

Alle nennenswerten Änderungen an Automatisierungsbote stehen in dieser Datei. Das Format folgt [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), die Versionen folgen [Semantic Versioning](https://semver.org/lang/de/). Diese Datei ist der deutsche Spiegel von [CHANGELOG.md](CHANGELOG.md); eine Änderung wird im selben Pull Request in beide eingetragen.

## [Unreleased]

### Hinzugefügt

- Die Frappe-App für Frappe 16 und ERPNext 16: Modul, Arbeitsbereich, Seitenleiste, Eintrag in der Leiste des Desks und der Kasten „Über Automatisierungsbote“ mit der installierten Version, auf Englisch und Deutsch.
- Das Register des Kerns: Pakete tragen benannte Faktenquellen, Aktionen und Prüfungen ein; ein Name ist innerhalb seiner Art eindeutig, und die Auflistung ist sortiert.
- Das Paket Buchhaltung.
- Erklärungen der Pakete im Register: Auslöser, Faktenquellen mit typisierten Fakten, Aktionen mit Vorschau, Ausführen und Rückgängigmachen, Prüfungen mit den Aktionen, für die sie gelten, und Prompt-Vorlagen mit Kennung und Version; `build` weist Erklärungen zurück, die nennen, was kein Paket erklärt.
- Bedingungen einer Regel: Gruppen von Zeilen mit den Operatoren gleich, in, beginnt mit, endet mit, enthält, regulärer Ausdruck, zwischen, größer als, kleiner als, gesetzt und nicht gesetzt, vor der Freigabe gegen die Typen der Fakten geprüft und mit drei Werten ausgewertet, wobei ein fehlender Fakt unbekannt ist und eine positive Bedingung nie wahr macht.
- Eine sichere Teilmenge regulärer Ausdrücke für Bedingungen, die in einer Zeit linear zur Länge des Textes prüft.
- Regelversionen: ein fester Schlüssel, Versionen ab 1, ein kanonischer Inhalt und sein SHA-256 sowie die Prüfung einer Regel gegen das Register vor der Freigabe.
- Zustände und Modi einer Regel mit ihren Übergängen und Rollen, die Ergebnisklassen sicher, Vorschlag, Kandidat und keine mit dem Hauptschalter des Unternehmens, der Entscheidungsdatensatz mit kanonischer Form, Duplikatschlüssel und protokollierbaren Feldern sowie die Trefferquoten-Schwelle vom Schatten- in den automatischen Modus.
- Die Entscheidungen des Pakets Buchhaltung über Bankdaten, als reine Funktionen mit Grundcodes: Normalisierung von IBANs, Beträgen, Währungen, Referenzen, Rechnungsnummern und Zeiträumen; Umbuchungen zwischen eigenen Konten, Bank zu Bank und Zahlungsdienst zu Bank, mit der Buchung jedes Teils über das Geldtransitkonto und dem offenen Saldo des Geldtransits; die Zahlung genau einer offenen Rechnung; Bankgebühren und Zinsen; Zahlungen auf gebuchte Verbindlichkeiten; und die Sperren vor einer automatischen Buchung.
- Die DocTypes des Kerns: Automation Rule (Regel) mit ihren Bedingungen, freigegeben durch Buchen und fortgeschrieben in die nächste Version ihres Schlüssels, deren Inhalt sich nach der Freigabe nicht ändern kann und deren Zustand und Modus sich nur über ihre Aktionen mit Begründung ändern; Automation Decision (Entscheidung) mit ihren Prüfungen, nur von der App geschrieben, eine je Dokument und Auswertung, aufbewahrt, solange ihr Dokument existiert; und Automation Company Settings (Automatisierungs-Einstellungen), eine je Unternehmen, mit Hauptschalter, handelndem Benutzer und Modellschritten.
- Die Rollen Automatisierungsbote Manager und Automatisierungsbote mit ihren Rechten an den DocTypes des Kerns, angelegt bei Installation und Migration und mit der App entfernt.
- Bestätigen, Ändern, Ablehnen und Rückgängigmachen einer Entscheidung durch den Manager, wobei die Aktion, die ein Paket eingetragen hat, als handelnder Benutzer des Unternehmens ausgeführt wird; die Trefferquoten-Schwelle im Formular einer Regel.
- Die Begründung jeder Änderung von Zustand oder Modus an der Regel, so dass ihre Historie sie mit dem festhält, der sie gegeben hat, und wann; das kanonische JSON und die Prüfsumme jeder Entscheidung mit jeder Regel, auf der sie beruht, und die Schaltfläche Überprüfen, die eine Entscheidung dagegen prüft; der Schattenvergleich einer Entscheidung, einmal vom Code der App festgehalten und von der Trefferquoten-Schwelle gezählt.
- Codes für die Probleme von Bedingungen und Regelversionen, so dass eine Freigabe jedes Problem in der Sprache des Benutzers nennt.
- Das Paket Buchhaltung auf einer Site: Es trägt einen Auslöser auf gebuchte Banktransaktionen, deren Fakten (einschließlich der strukturierten Felder des Transports, wo die Site sie hat), fünf Aktionen (Teil einer Umbuchung, Rechnungszahlung, Gebühr, Zinsen, Zahlung auf Verbindlichkeiten) und dreizehn Prüfungen ein. Jede Aktion baut die Vorschau ihres Belegs, bucht und gleicht ihn mit den eigenen Funktionen von ERPNext am Tag der Zeile ab und macht ihn rückgängig, indem sie den Beleg ausdrücklich storniert. Die Einstellungen je Unternehmen, Bank Posting Settings, mit ihrer Sperrliste. Das Feld Automation Decision an Buchungssatz und Zahlung, das einen Beleg des Pakets mit seiner Entscheidung verknüpft.
- Dokumentation auf Englisch und Deutsch, mit einem Test, der beide Sprachen gleich hält.
