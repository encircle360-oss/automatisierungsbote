<!-- translated from docs/en/operation.md sha256 432776a2500c296ccf51b181eef108c7502dd8b2b326e882aeda6ff934ab40e2 -->
# Betrieb

[English](../en/operation.md)

Diese Seite beschreibt, wie die App auf einer Site eingerichtet und benutzt wird: ihre Rollen, die Einstellungen eines Unternehmens, die Arbeit mit Regeln und was eine Person mit einer Entscheidung tut. Was die DocTypes enthalten, beschreibt [Datenmodell](data-model.md). Wie die Engine Dokumente auswertet, beschreibt [Engine](engine.md).

## Rollen

Die Installation der App legt zwei Rollen an, und jede Migration legt sie wieder an, wenn sie fehlen:

- **Automatisierungsbote Manager** schreibt und gibt Regeln frei, ändert ihren Zustand und Modus, pflegt die Einstellungen der Unternehmen und bestätigt, ändert, lehnt ab und macht Entscheidungen rückgängig.
- **Automatisierungsbote** ist die Rolle des handelnden Benutzers, in dessen Namen die App Dokumente erzeugt. Sie liest Regeln, Entscheidungen und Einstellungen und darf eine Regel aussetzen; sie darf keine freigeben und keinen Modus ändern.

Accounts Manager, Accounts User und Auditor lesen Regeln und Entscheidungen; der System Manager liest sie und die Einstellungen. Die vollständige Übersicht steht in [Datenmodell](data-model.md#wer-was-tun-darf). Wird die App entfernt, werden beide Rollen mit jeder Zuweisung entfernt.

## Die Einstellungen eines Unternehmens

Ein Manager legt je Unternehmen ein Dokument Automation Company Settings an:

1. Einen handelnden Benutzer anlegen: einen Systembenutzer, aktiv, mit der Rolle Automatisierungsbote und den Rollen, die die Aktionen der Pakete brauchen, um ihre Dokumente zu erzeugen; das Paket Buchhaltung braucht Accounts User. Ihn benutzt allein die App; er ist nicht der Administrator.
2. Den handelnden Benutzer und den Tag eintragen, ab dem Dokumente ausgewertet werden, und Dokumente auswerten einschalten.
3. Automatische Ausführung erlauben ausgeschaltet lassen, bis sich Regeln im Schattenbetrieb bewährt haben. Solange es aus ist, geht jede Regel des Unternehmens höchstens bis zu einem Vorschlag.
4. Modellschritte nur mit einem Flow Model des Flow-Moduls von Frappe erlauben. Eine Site ohne Flow-Modul bietet kein Modell an, und Modellschritte bleiben aus. Welches Modell verwendet wird, und damit, wohin die Fakten gehen, die eine Vorlage sendet, wählt der Betreiber ([Modellschritte](model-steps.md#einrichtung)).

## Regeln

Ein Manager schreibt eine Regel als Entwurf: den Schlüssel, den Titel, das Unternehmen, den Auslöser, die Bedingungen, die Aktion mit ihren Parametern und den Modus, in dem sie beginnt (aus, Schatten oder Vorschlag). Die Parameter erscheinen als Tabelle; **Parameter bearbeiten** bearbeitet jeden Parameter, den die Aktion erklärt, in einem eigenen Feld und behält alles andere als JSON ([Regelmodell](rules.md#parameter)). Beim Speichern werden die Bedingungen gegen die Fakten des Auslösers geprüft. Das Buchen gibt die Regel frei, nachdem sie gegen alles geprüft wurde, was die Pakete erklären.

Eine Freigabe, die die Regel nicht besteht, nennt jedes Problem in der Sprache des Benutzers. Die Schaltflächen unter Aktionen ändern eine freigegebene Regel: Aussetzen, Fortsetzen und Außer Kraft setzen mit einer Begründung, Modus ändern mit dem neuen Modus und einer Begründung, und Trefferquoten-Schwelle, die zeigt, ob ihre Schattenentscheidungen den Wechsel zu Automatisch erlauben. Neue Version legt einen Entwurf der nächsten Version an; seine Freigabe setzt die Version davor außer Kraft. Ein Entwurf kann verworfen werden. Die Begründung jeder Änderung steht an der Regel als Begründung der letzten Änderung, und ihre Historie listet jede Änderung mit ihrer Begründung.

## Entscheidungen

Der Arbeitsbereich zeigt zuerst die Karte Offene Vorschläge: die Zahl der Entscheidungen im Modus Vorschlag, die noch niemand bearbeitet hat und die keine spätere Auswertung ihres Dokuments ersetzt; ein Klick öffnet ihre Liste. Das Formular einer Entscheidung zeigt ihre Fakten, ihre Prüfungen und was ihre Aktion tun würde, und ein Manager bearbeitet sie mit einer Schaltfläche:

- **Bestätigen** führt die Prüfungen auf den gespeicherten Fakten erneut aus und führt die vorgeschlagene Aktion als handelnder Benutzer aus. Die Entscheidung hält das erzeugte Dokument fest, wer bestätigt hat und wann.
- **Ändern** fragt nach den eigenen Werten der Person als JSON-Objekt anstelle der Parameter der Regel, baut die Aktion neu, führt die Prüfungen aus und führt sie als handelnder Benutzer aus. Die Entscheidung behält die vorgeschlagene Aktion und hält die Werte der Person daneben fest.
- **Ablehnen** fragt nach einer Begründung und führt nichts aus; das Dokument bleibt für eine Person zur Bearbeitung. Ein Kandidat, auf den keine Regel mit bekannten Fakten passt, kann nur abgelehnt werden.
- **Erneut auswerten** lässt das Dokument in der nächsten Generation neu auswerten, mit den jetzt freigegebenen Regeln; abgelehnt wird es, solange eine ausgeführte Entscheidung zu dem Dokument nicht rückgängig gemacht ist. Einen Vorschlag, den eine spätere Auswertung ersetzt, kann niemand mehr bestätigen oder ändern.
- **Rückgängig machen** nimmt eine ausgeführte Entscheidung mit dem Rückgängigmachen ihrer Aktion zurück, als handelnder Benutzer, und hält fest, wer es getan hat, wann und warum. Was Rückgängigmachen bedeutet, hängt von der Aktion ab; ein Dokument, das storniert werden kann, storniert die Aktion ausdrücklich.

Jeder, der eine Entscheidung lesen darf, kann sie mit der Schaltfläche **Überprüfen** gegen ihre kanonische Form und Prüfsumme prüfen; jedes abweichende Feld wird genannt.

Ein Vorschlag wird nur ausgeführt, solange seine Regelversion mit demselben Hash freigegeben ist, der handelnde Benutzer gültig ist und jede Prüfung besteht; sonst wird nichts ausgeführt und der Grund angezeigt. Zwei Personen können dieselbe Entscheidung nicht gleichzeitig bearbeiten: Die erste sperrt sie.
