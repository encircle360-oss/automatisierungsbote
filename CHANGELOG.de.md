<!-- translated from CHANGELOG.md sha256 44d8097a964289ca80fa90592e94be7d86f07d22c6286fd2c3fec0e43182b4de -->
# Änderungen

[English](CHANGELOG.md)

Alle nennenswerten Änderungen an Automatisierungsbote stehen in dieser Datei. Das Format folgt [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), die Versionen folgen [Semantic Versioning](https://semver.org/lang/de/). Diese Datei ist der deutsche Spiegel von [CHANGELOG.md](CHANGELOG.md); eine Änderung wird im selben Pull Request in beide eingetragen.

## [Unreleased]

### Hinzugefügt

- Die Frappe-App für Frappe 16 und ERPNext 16: Modul, Arbeitsbereich, Seitenleiste, Eintrag in der Leiste des Desks und der Kasten „Über Automatisierungsbote“ mit der installierten Version, auf Englisch und Deutsch.
- Das Register des Kerns: Pakete tragen benannte Faktenquellen, Aktionen und Prüfungen ein; ein Name ist innerhalb seiner Art eindeutig, und die Auflistung ist sortiert.
- Das Paket Buchhaltung, das noch nichts einträgt.
- Die Entscheidungen des Pakets Buchhaltung über Bankdaten, als reine Funktionen mit Grundcodes: Normalisierung von IBANs, Beträgen, Währungen, Referenzen, Rechnungsnummern und Zeiträumen; Umbuchungen zwischen eigenen Konten, Bank zu Bank und Zahlungsdienst zu Bank, mit der Buchung jedes Teils über das Geldtransitkonto und dem offenen Saldo des Geldtransits; die Zahlung genau einer offenen Rechnung; Bankgebühren und Zinsen; Zahlungen auf gebuchte Verbindlichkeiten; und die Sperren vor einer automatischen Buchung.
- Dokumentation auf Englisch und Deutsch, mit einem Test, der beide Sprachen gleich hält.
