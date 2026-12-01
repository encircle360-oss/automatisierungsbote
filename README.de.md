<!-- translated from README.md sha256 15eb038b266122f413df5ee39b5ca5fccf0de9920a69cee93babddad7ba68518 -->
# Automatisierungsbote

[English](README.md)

Automatisierungsbote automatisiert Geschäftsvorfälle in ERPNext nach Regeln. Jede Entscheidung durchläuft feste Prüfungen, landet in einer Prüfliste, wenn sie nicht sicher ist, und wird in einem Entscheidungsprotokoll festgehalten. Das erste Paket bucht aus Bank- und PayPal-Daten: Umbuchungen zwischen eigenen Konten, die Zahlung einer offenen Rechnung, Gebühren sowie Zahlungen an Behörden und Löhne gegen gebuchte Verbindlichkeiten.

> **Stand: im Aufbau, noch nicht einsatzfähig.** Die App entscheidet gebuchte Banktransaktionen nach Regeln, im Schattenbetrieb, als Vorschlag für eine Person oder, wenn sich eine Regel bewährt hat, automatisch. Sie ist bisher nur auf Testsites gelaufen. Bitte nicht auf einer Site mit echten Daten installieren.

## Was es heute gibt

- Eine Frappe-App für Frappe 16 und ERPNext 16 mit ihrem Modul, einem Arbeitsbereich, einem Eintrag in der Seitenleiste und in der Leiste des Desks und dem Kasten „Über Automatisierungsbote“ mit der installierten Version.
- Das Register des Kerns, in das Pakete Auslöser, Faktenquellen mit typisierten Fakten, Aktionen, Prüfungen und Prompt-Vorlagen erklären.
- Das Regelmodell des Kerns als reines Python: Bedingungen mit drei Werten, Regelversionen mit Hash, Zustände und Modi, Ergebnisklassen, der Entscheidungsdatensatz und die Trefferquoten-Schwelle vom Schatten- in den automatischen Modus.
- Die DocTypes des Kerns: Regelversionen, die ein Manager schreibt, freigibt, aussetzt, außer Kraft setzt und fortschreibt und die ihren Inhalt nach der Freigabe behalten; das Entscheidungsprotokoll, das nur die App schreibt und niemand ändern kann, mit Bestätigen, Ändern, Ablehnen und Rückgängigmachen einer Entscheidung; und die Einstellungen jedes Unternehmens mit seinem handelnden Benutzer. Die Engine wertet gebuchte Dokumente im Hintergrund aus, hält je Auswertung eine Entscheidung fest und führt nur aus, was sicher und automatisch ist.
- Das Paket Buchhaltung: seine Entscheidungen über Bankdaten als reine Funktionen, seine Einstellungen je Unternehmen und die Aktionen, die einen Teil einer Umbuchung, eine Rechnungszahlung, eine Gebühr, Zinsen oder eine Zahlung auf Verbindlichkeiten in ERPNext buchen, mit ihrer Banktransaktion abgleichen und rückgängig machen; ein Beleg, den es bucht, verweist auf die Entscheidung, für die er gebucht wurde. Von sich aus ruft sie noch nichts auf.
- Vier Auswertungen und ein Druckformat für die Prüfung und die Dokumentation des Verfahrens: die automatischen Buchungen je Monat mit ihrer Monatsliste, das offene Geld im Transit, der Schattenvergleich, das Regelverzeichnis und das Regelblatt einer Regelversion ([Auswertungen](docs/de/reports.md)).

Was die App werden soll, beschreibt [Architektur](docs/de/architecture.md) in allgemeinen Worten.

## Einblick

Die Bilder zeigen Automatisierungsbote mit ERPNext 16 auf Deutsch, mit den erfundenen Daten des [Seeds der Bilder](docs/de/development.md#bilder-des-readme): Unternehmen, Banken, IBANs, Kunden, Lieferanten, Belegnummern und Beträge sind ausgedacht, und kein Modell wurde gefragt. Ein Klick auf ein Bild öffnet es in voller Größe.

<table>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidungen.png"><img src="docs/bilder/entscheidungen.png" width="280" alt="Liste der Entscheidungen: jede Bankzeile und jeder Beleg mit Datum, Betrag und Gegenseite, dem Status (offener Vorschlag, ausgeführt, abgelehnt, rückgängig gemacht, keine Regel greift, Schatten noch nicht verglichen, Schatten stimmt überein oder weicht ab) und dem Modus und der Regel, in denen entschieden wurde"></a><br>
      Die Entscheidungen: jede Bankzeile und jeder Beleg, den die Regeln angesehen haben, mit seinem Status und dem Modus seiner Regel.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidung-zahlungseingang.png"><img src="docs/bilder/entscheidung-zahlungseingang.png" width="280" alt="Ein offener Vorschlag für einen Zahlungseingang über 1.428,00 EUR von einem Kunden: die Bankzeile, die vorgeschlagene Zahlung auf die offene Ausgangsrechnung, warum (die IBAN gehört dem Kunden, der Text nennt die Rechnung), 16 bestandene Prüfungen und die Schaltflächen Bestätigen, Ändern und Ablehnen"></a><br>
      Ein offener Vorschlag zu einer Bankzeile: die Zeile, die Zahlung, die die Regel vorschlägt, warum, und die Prüfungen; eine Person bestätigt, ändert oder lehnt ab.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidung-eingangsrechnung.png"><img src="docs/bilder/entscheidung-eingangsrechnung.png" width="280" alt="Ein offener Vorschlag zu einer eingegangenen PDF-Rechnung eines Bürobedarfslieferanten: der gelesene Beleg, der Entwurf der Eingangsrechnung mit Lieferant, Daten, Steuerfall, Steuervorlage, Summen und einem Konto je Position, die Steuer gegen die Rechnung von ERPNext geprüft und der schon angelegte Entwurf zum Einreichen durch eine Person"></a><br>
      Ein eingegangener Beleg: was aus ihm gelesen wurde und der Entwurf der Eingangsrechnung, den eine Regel daraus gemacht hat, mit einem Konto je Position, zum Prüfen und Einreichen durch eine Person.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/regel.png"><img src="docs/bilder/regel.png" width="280" alt="Eine freigegebene Regel im Modus Vorschlag: Schlüssel, Titel, Unternehmen, Version, Zustand, Modus und Inhalts-Hash, der Auslöser, die vier Bedingungen (Zahlungseingang, die Gegenseite ist ein Kunde, die Partei ist bekannt, das Konto ist kein eigenes) und die Aktion, die die Zahlung anlegt"></a><br>
      Eine Regel: wann sie greift, was sie tut und in welchem Modus sie läuft, Schatten, Vorschlag oder Automatisch; eine freigegebene Regel behält ihren Inhalt.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/einstellungen.png"><img src="docs/bilder/einstellungen.png" width="280" alt="Automatisierungs-Einstellungen eines Unternehmens: Auswertung an, der Tag, ab dem ausgewertet wird, der Hauptschalter für die automatische Ausführung, der handelnde Benutzer, Modellschritte erlaubt mit einem erfundenen Modell namens Model A, ein optionales zweites Modell und die Modell-Einrichtung"></a><br>
      Die Einstellungen eines Unternehmens: ab wann ausgewertet wird, der Hauptschalter für die automatische Ausführung, der handelnde Benutzer und das Modell der Modellschritte.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/schattenvergleich.png"><img src="docs/bilder/schattenvergleich.png" width="280" alt="Bericht Schattenvergleich von September bis November 2026: je Regel im Schatten die Schattenentscheidungen, wie viele mit der Buchung einer Person übereinstimmen, wie viele abweichen mit der Grundlage des Vergleichs, wie viele ausstehen, und der Stand der Trefferquoten-Schwelle"></a><br>
      Der Schattenvergleich: wie die Entscheidungen jeder Regel im Schatten zu dem stehen, was eine Person gebucht hat, das Maß der Trefferquoten-Schwelle.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/belege-hochladen.png"><img src="docs/bilder/belege-hochladen.png" width="280" alt="Die Liste der Eingangsrechnungen mit geöffnetem Dialog Belege hochladen: das Unternehmen und ein Feld, um die Dateien eingegangener Belege abzulegen oder zu wählen"></a><br>
      Belege hochladen in der Liste der Eingangsrechnungen bringt die Dateien eingegangener Belege in den Belegeingang eines Unternehmens.
    </td>
  </tr>
</table>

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
- [Schnittstelle für das Abgleichwerkzeug von Bankbote](docs/de/bankbote-interface.md)
- [Änderungen](CHANGELOG.de.md)

## Mitwirken

Issues und Pull Requests sind willkommen, siehe [CONTRIBUTING.md](CONTRIBUTING.md). Sicherheitslücken bitte nicht als öffentliches Issue melden, sondern wie in [SECURITY.md](SECURITY.md) beschrieben.

## Lizenz

Automatisierungsbote ist freie Software unter der [GNU Affero General Public License v3.0 oder später](LICENSE), von der encircle360 GmbH und allen Mitwirkenden.

Einführung, Betrieb und Unterstützung: [encircle360.com](https://encircle360.com/?ref=automatisierungsbote)

## Haftungsausschluss

Automatisierungsbote kommt ohne jede Gewähr, wie die Lizenz sagt. Die App ist im Aufbau und darf nicht für die echte Buchhaltung verwendet werden. Wer sie später betreibt, bleibt für jede Buchung in seinem ERPNext verantwortlich, auch für die, die die App vorschlägt oder vornimmt.
