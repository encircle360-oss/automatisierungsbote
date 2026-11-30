<!-- translated from docs/en/first-steps.md sha256 75359c3b53718303e879626521fc47c7f9d19119287b6db694b4651a71568e1b -->
# Erste Schritte für die Buchhaltung

[English](../en/first-steps.md)

Diese Seite führt die Buchhaltung von einem leeren Unternehmen bis zu den ersten Zeilen, die Automatisierungsbote selbst bucht, und zurück, wenn etwas falsch war. Jeden Schritt macht ein Mensch mit der Rolle Automatisierungsbote Manager; bis zu den letzten Schritten wird nichts gebucht. Die Vorschläge danach abzuarbeiten braucht nur die Rolle Automatisierungsbote Prüfer ([Betrieb](operation.md#rollen)). Die Einzelheiten stehen in [Betrieb](operation.md) und [Paket Buchhaltung](accounting.md).

## 1. Einstellungen

- **Automatisierungs-Einstellungen** des Unternehmens: Auswerten ab, der Tag, ab dem Dokumente ausgewertet werden; der handelnde Benutzer, ein Systembenutzer mit den Rollen Automatisierungsbote und Accounts User; Automatische Ausführung erlauben bleibt vorerst aus.
- **Einstellungen für Bankbuchungen** des Unternehmens: das Startdatum, das Geldtransitkonto, der höchste Betrag, bis zu dem eine Zeile automatisch gebucht wird (der Modus Schatten braucht ihn nicht: Solange er nicht gesetzt ist, wird nichts ohne einen Menschen gebucht, und Schattenentscheidungen werden trotzdem gemessen), die Muster der Rechnungsnummern, die Konten für Gebühren und Zinsen, die eigenen Banken der Bankkonten, der Zahlungsdienst, die Verbindlichkeitskonten mit ihren Empfängern und die Sperrliste. Eine leere Einstellung bedeutet nur, dass die Regeln, die sie brauchen, nicht geladen werden. Die eigenen Banken und die Verbindlichkeiten zeigen eine Übersicht mit **Bearbeiten**: einen Abschnitt je Bankkonto des Unternehmens für die Namen und IBANs seiner Bank und eine Tabelle der Verbindlichkeitskonten nach Rolle mit der Liste ihrer Zahlungsempfänger. Übernehmen prüft die Einträge wie das Speichern und nennt jedes Problem mit seiner Zeile.

## 2. Startregeln laden

In den Einstellungen für Bankbuchungen lädt **Startregeln laden** je eine Regel für jeden Fall, den das Paket bucht als Entwurf im Modus Schatten: Umbuchungen zwischen eigenen Konten und mit dem Zahlungsdienst, die Zahlung einer Ausgangs- oder Eingangsrechnung, Bankgebühren, Zinsen, Lohnsteuer, Sozialversicherung und Nettolöhne. Die Antwort nennt die geladenen Regeln, die unveränderten, die, von denen die App jetzt eine neuere Startversion mitliefert, mit dem Angebot, sie als nächste Version im Entwurf anzulegen, und die nicht geladenen mit der Einstellung, die jede braucht. Füllen Sie die Einstellung aus und laden Sie erneut; was vorhanden ist, wird nicht geändert.

## 3. Prüfen und im Schatten freigeben

Öffnen Sie jeden Entwurf unter Regeln: seine Bedingungen, seine Parameter wie die Wendungen und die höchste Gebühr, und die Bemerkung seines Belegs; **Parameter bearbeiten** bearbeitet sie mit einem Feld für jeden. Ändern Sie, was nicht zur Bank des Unternehmens passt, verwerfen Sie, was nicht gewollt ist, und geben Sie den Rest frei (Buchen). Die Regel für Bankgebühren nimmt auch den Abschluss des Kontos durch die Bank als Gebühr: Prüfen Sie in den Abschlussmitteilungen der Bank, dass sie keine Sollzinsen enthalten, bevor Sie sie freigeben ([Startregeln](accounting.md#startregeln)). Eine freigegebene Regel im Modus Schatten entscheidet jede Zeile, die sie trifft, und bucht nichts.

## 4. Vergleichen

Gleichen Sie die Zeilen weiter von Hand ab wie bisher. Alle 15 Minuten vergleicht der Durchlauf jede Schattenentscheidung mit dem, was für ihre Zeile gebucht wurde: Derselbe Beleg in der Sache stimmt überein, alles andere weicht ab, und eine Zeile, die noch niemand abgeglichen hat, wartet. Die Entscheidungen zeigen den Vergleich unter Schattenvergleich.

## 5. Vorschlag oder automatisch

- **Vorschlag:** Modus ändern auf Vorschlag legt jede Entscheidung der Regel in die Warteschlange; die Karte Offene Vorschläge im Arbeitsbereich zählt sie. Bestätigen bucht den vorgeschlagenen Beleg, Ablehnen lässt die Zeile einem Menschen.
- **Automatisch:** Trefferquoten-Schwelle an der Regel zeigt, ob ihre Schattenentscheidungen es erlauben: mindestens 15, über mindestens einen Kalendermonat, alle übereinstimmend. Sobald sie besteht, ändern Sie den Modus auf Automatisch und schalten in den Automatisierungs-Einstellungen Automatische Ausführung erlauben ein. Von da an wird eine Zeile, die jede Prüfung besteht, ohne einen Menschen gebucht und abgeglichen; alles andere ist ein Vorschlag. Zinsen sind immer ein Vorschlag.

## 6. Rückgängig machen

War der Beleg einer Entscheidung falsch, storniert **Rückgängig machen** an der Entscheidung ihn mit einer Begründung, und die Zeile ist wieder nicht abgeglichen. War die Regel selbst falsch, setzen Sie sie aus, machen Sie eine neue Version daraus und lassen Sie sie sich im Schatten erneut bewähren.

## 7. Jeden Monat durchsehen

Öffnen Sie am Ende jedes Monats Automatische Buchungen je Monat mit Buchungen auflisten für die Liste dessen, was automatisch gebucht wurde, und Geldtransit offen für die Teile von Umbuchungen, deren Gegenstück noch fehlt; der Schattenvergleich zeigt, wie die Regeln im Schatten mit dem übereinstimmen, was von Hand gebucht wurde. Legen Sie das Regelverzeichnis und ein Regelblatt jeder freigegebenen Regel zur Dokumentation des Verfahrens ab ([Auswertungen](reports.md)).
