<!-- translated from CHANGELOG.md sha256 5e38364afdfd7f566756d291cdd4d68800f369ba92d34f03191be98122143db7 -->
# Änderungen

[English](CHANGELOG.md)

Alle nennenswerten Änderungen an Automatisierungsbote stehen in dieser Datei. Das Format folgt [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), die Versionen folgen [Semantic Versioning](https://semver.org/lang/de/). Diese Datei ist der deutsche Spiegel von [CHANGELOG.md](CHANGELOG.md); eine Änderung wird im selben Pull Request in beide eingetragen.

## [Unreleased]

### Hinzugefügt

- Die Frappe-App für Frappe 16 und ERPNext 16: Modul, Arbeitsbereich, Seitenleiste, Eintrag in der Leiste des Desks und der Kasten „Über Automatisierungsbote“ mit der installierten Version, auf Englisch und Deutsch.
- Das Register des Kerns: Pakete tragen benannte Faktenquellen, Aktionen und Prüfungen ein; ein Name ist innerhalb seiner Art eindeutig, und die Auflistung ist sortiert.
- Das Paket Buchhaltung, das noch nichts einträgt.
- Erklärungen der Pakete im Register: Auslöser, Faktenquellen mit typisierten Fakten, Aktionen mit Vorschau, Ausführen und Rückgängigmachen, Prüfungen mit den Aktionen, für die sie gelten, und Prompt-Vorlagen mit Kennung und Version; `build` weist Erklärungen zurück, die nennen, was kein Paket erklärt.
- Bedingungen einer Regel: Gruppen von Zeilen mit den Operatoren gleich, in, beginnt mit, endet mit, enthält, regulärer Ausdruck, zwischen, größer als, kleiner als, gesetzt und nicht gesetzt, vor der Freigabe gegen die Typen der Fakten geprüft und mit drei Werten ausgewertet, wobei ein fehlender Fakt unbekannt ist und eine positive Bedingung nie wahr macht.
- Eine sichere Teilmenge regulärer Ausdrücke für Bedingungen, die in einer Zeit linear zur Länge des Textes prüft.
- Regelversionen: ein fester Schlüssel, Versionen ab 1, ein kanonischer Inhalt und sein SHA-256 sowie die Prüfung einer Regel gegen das Register vor der Freigabe.
- Zustände und Modi einer Regel mit ihren Übergängen und Rollen, die Ergebnisklassen sicher, Vorschlag, Kandidat und keine mit dem Hauptschalter des Unternehmens, der Entscheidungsdatensatz mit kanonischer Form, Duplikatschlüssel und protokollierbaren Feldern sowie die Trefferquoten-Schwelle vom Schatten- in den automatischen Modus.
- Die Entscheidungen des Pakets Buchhaltung über Bankdaten, als reine Funktionen mit Grundcodes: Normalisierung von IBANs, Beträgen, Währungen, Referenzen, Rechnungsnummern und Zeiträumen; Umbuchungen zwischen eigenen Konten, Bank zu Bank und Zahlungsdienst zu Bank, mit der Buchung jedes Teils über das Geldtransitkonto und dem offenen Saldo des Geldtransits; die Zahlung genau einer offenen Rechnung; Bankgebühren und Zinsen; Zahlungen auf gebuchte Verbindlichkeiten; und die Sperren vor einer automatischen Buchung.
- Dokumentation auf Englisch und Deutsch, mit einem Test, der beide Sprachen gleich hält.
