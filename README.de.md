<!-- translated from README.md sha256 7f4635b7cd6106298cada65084fe4134941a3aa216fa152bd54ddfaffbd2f125 -->
# Automatisierungsbote

[English](README.md)

Automatisierungsbote automatisiert Geschäftsvorfälle in ERPNext nach Regeln. Jede Entscheidung durchläuft feste Prüfungen, landet in einer Prüfliste, wenn sie nicht sicher ist, und wird in einem Entscheidungsprotokoll festgehalten. Das erste Paket bucht aus Bank- und PayPal-Daten: Umbuchungen zwischen eigenen Konten, die Zahlung einer offenen Rechnung, Gebühren sowie Zahlungen an Behörden und Löhne gegen gebuchte Verbindlichkeiten.

> **Stand: im Aufbau. Noch nichts ist einsatzfähig.** Die App lässt sich auf ERPNext 16 installieren und zeigt ihren Arbeitsbereich, automatisiert aber nichts. Bitte nicht auf einer Site mit echten Daten installieren.

## Was es heute gibt

- Eine Frappe-App für Frappe 16 und ERPNext 16 mit ihrem Modul, einem Arbeitsbereich, einem Eintrag in der Seitenleiste und in der Leiste des Desks und dem Kasten „Über Automatisierungsbote“ mit der installierten Version.
- Das Register des Kerns, in das Pakete Auslöser, Faktenquellen mit typisierten Fakten, Aktionen, Prüfungen und Prompt-Vorlagen erklären.
- Das Regelmodell des Kerns als reines Python, ohne Speicherung und ohne Engine: Bedingungen mit drei Werten, Regelversionen mit Hash, Zustände und Modi, Ergebnisklassen, der Entscheidungsdatensatz und die Trefferquoten-Schwelle vom Schatten- in den automatischen Modus.
- Das Paket Buchhaltung: seine Entscheidungen über Bankdaten als reine Funktionen, seine Einstellungen je Unternehmen und die Aktionen, die einen Teil einer Umbuchung, eine Rechnungszahlung, eine Gebühr, Zinsen oder eine Zahlung auf Verbindlichkeiten in ERPNext buchen, mit ihrer Banktransaktion abgleichen und rückgängig machen. Noch ruft sie nichts auf.

Was die App werden soll, beschreibt [Architektur](docs/de/architecture.md) in allgemeinen Worten.

## Voraussetzungen

- Frappe 16 und ERPNext 16
- Python 3.14

## Installation

Für die Entwicklung und zum Ausprobieren des Grundgerüsts auf einer Test-Site:

```sh
bench get-app https://github.com/encircle360-oss/automatisierungsbote
bench --site <site> install-app automatisierungsbote
```

## Dokumentation

- [Dokumentation](docs/de/index.md)
- [Entwicklung](docs/de/development.md)
- [Änderungen](CHANGELOG.de.md)

## Mitwirken

Issues und Pull Requests sind willkommen, siehe [CONTRIBUTING.md](CONTRIBUTING.md). Sicherheitslücken bitte nicht als öffentliches Issue melden, sondern wie in [SECURITY.md](SECURITY.md) beschrieben.

## Lizenz

Automatisierungsbote ist freie Software unter der [GNU Affero General Public License v3.0 oder später](LICENSE), von der encircle360 GmbH und allen Mitwirkenden.

Einführung, Betrieb und Unterstützung: [encircle360.com](https://encircle360.com/?ref=automatisierungsbote)

## Haftungsausschluss

Automatisierungsbote kommt ohne jede Gewähr, wie die Lizenz sagt. Die App ist im Aufbau und darf nicht für die echte Buchhaltung verwendet werden. Wer sie später betreibt, bleibt für jede Buchung in seinem ERPNext verantwortlich, auch für die, die die App vorschlägt oder vornimmt.
