<!-- translated from docs/en/engine.md sha256 6653a720cb885a0d2ede285ce10153b8230b3c4677f1e05f0fe3574ad1168672 -->
# Engine

[English](../en/engine.md)

Diese Seite beschreibt die Engine: wie aus einem gebuchten Dokument eine Auswertung, eine festgehaltene Entscheidung und, wo eine Regel sicher und automatisch ist, eine ausgeführte Aktion wird; was ein Paket für sie erklärt; und was geschieht, wenn etwas fehlschlägt. Die Engine ist `automatisierungsbote/engine.py` auf der Seite von Frappe und `automatisierungsbote/core/evaluation.py` im Kern.

## Wie ein Dokument ausgewertet wird

### Der Hook

Die App hat ein einziges Dokumentereignis mit Platzhalter, `on_submit` jedes Dokuments (`hooks.py`). Der Hook sucht die Auslöser, die Pakete für den Dokumenttyp und dieses Ereignis erklären, und fragt ihre Filter. Gilt einer, liest er das Unternehmen und das Datum des Dokuments aus den Feldern, die der Auslöser nennt, liest die Einstellungen des Unternehmens in einem eigenen Sicherungspunkt und plant, wenn das Unternehmen Dokumente auswertet und das Dokument auf oder nach Auswerten ab datiert ist, die Auswertung für nach dem Commit ein. Sonst geschieht in der Anfrage nichts: Der Hook schreibt nichts, ändert nichts am Dokument und führt vor dem Buchen nichts aus.

Der Hook wirft nie einen Fehler in die Anfrage, in der er läuft. Ein fehlerhaftes Register, ein fehlerhafter Filter eines Pakets, ein fehlgeschlagenes Lesen der Einstellungen, ein Unternehmen ohne Einstellungen und eine nicht erreichbare Warteschlange lassen das Buchen gelingen, auch wenn ein Transportdienst ein Dokument in einer REST-Anfrage anlegt und bucht. Das Einreihen läuft nach dem Commit und ist selbst abgesichert, weil ein Fehler dort sonst die Anfrage erreichte, die schon committet hat. Ein Dokumenttyp, den kein Auslöser nennt, kostet keine Abfrage.

### Der Auftrag

Der Auftrag `automatisierungsbote.engine.evaluate` läuft in der Warteschlange default mit der Auftragskennung `automatisierungsbote:evaluate:<Dokumenttyp>:<Name>:<Generation>`, ohne Doppel, solange er wartet. Er:

1. Sperrt die Zeile des Dokuments, hört auf, wenn das Dokument fehlt, und hört auf, wenn es eine Entscheidung dieser Generation gibt.
2. Fragt die Auslöser erneut, ob sie gelten (ein storniertes Dokument gehört nicht mehr dazu), liest den Rahmen des Unternehmens erneut und prüft den handelnden Benutzer. Ohne gültigen handelnden Benutzer hält er nichts fest und schreibt eine Zeile ins Protokoll.
3. Läuft von hier an als handelnder Benutzer und stellt am Ende den Benutzer wieder her, als der er lief.
4. Sammelt die Fakten jeder Faktenquelle der Auslöser, jede in einem eigenen Sicherungspunkt. Eine Quelle, die einen Fehler wirft oder mit etwas antwortet, das keine Zuordnung ist oder keine kanonische Form hat, fällt als Ganzes aus: Ihre Fakten sind unbekannt, und die Entscheidung nennt sie mit dem Grund `fact_provider_failed`.
5. Wertet jede freigegebene Regel des Unternehmens auf diesen Auslösern, die nicht aus ist, mit ihren übersetzten Bedingungen aus. Eine Regel, die sich nicht mehr lesen oder übersetzen lässt oder nicht zu dem Hash passt, mit dem sie freigegeben wurde, zählt als eine, die passen könnte, und die Entscheidung nennt sie mit `rule_invalid`; neben ihr wird nichts ausgeführt.
6. Fragt für eine Regel mit Modellschritt das Modell ihre Frage ([Modellschritte](model-steps.md#wann-das-modell-gefragt-wird)). Baut für genau eine passende Regel die Vorschau ihrer Aktion und führt die Prüfungen aus, die das Register für die Aktion nennt, und die, die die Regel hinzufügt, jede in einem eigenen Sicherungspunkt. Eine Prüfung, die einen Fehler wirft oder mit etwas anderem als ihrem eigenen Ergebnis antwortet, ist nicht bestanden (`check_error`); eine Vorschau, die sich nicht bauen lässt, besteht die Prüfung `engine.preview` nicht.
7. Leitet mit dem Kern das Urteil ab und hält die Entscheidung über das Entscheidungsprotokoll fest.
8. Führt die Aktion aus, wenn und nur wenn das Urteil es sagt.

### Transaktionen und Sicherungspunkte

Der Auftrag ist eine Transaktion, die Frappe committet, wenn der Auftrag zurückkehrt. Jeder Aufruf in ein Paket läuft in einem eigenen Sicherungspunkt und wird auf ihn zurückgerollt, wenn er fehlschlägt, mit den Meldungen, die er hinterlassen hat. Die Entscheidung und die Ausführung teilen sich einen Sicherungspunkt: Schlägt die Ausführung fehl, werden die Entscheidung und alles, was die Aktion getan hat, gemeinsam zurückgerollt, die Rückrufe zum Commit, die die Aktion angemeldet hat, verworfen, und die Entscheidung wird erneut festgehalten, in jedem Feld gleich, nur dass sie ein Vorschlag im Modus Vorschlag ist, nicht ausgeführt, mit dem Grund `execution_failed` und dem Fehler als Einzelheit. Eine fehlgeschlagene Ausführung hinterlässt so einen Vorschlag mit dem Fehler für eine Person und nichts halb Gebuchtes. Nichts wird erneut versucht.

Ein Fehler der Engine selbst, außerhalb der Aufrufe in Pakete, rollt den Auftrag auf seinen Anfang zurück, hält nichts fest, schreibt eine Zeile ins Protokoll und hinterlässt einen Eintrag im Error Log mit dem Titel „Automatisierungsbote evaluation“, der nur die Kennungen des Dokuments und die Klasse des Fehlers enthält. Der Auftrag wirft nie einen Fehler, damit keine Wiederholung der Warteschlange ihn wiederholt und kein Traceback mit den Werten des Falls ins Error Log gelangt.

### Generationen

Eine Generation ist die laufende Nummer der Auswertungen eines Dokuments. Der Hook und der Durchlauf fragen nach Generation 1. Ein Manager, der ein Dokument erneut auswerten lässt, fragt nach der Generation nach der höchsten, die es hat. Ein Auftrag für eine Generation, die eine Entscheidung hat, hält nichts fest; eine bloße Wiederholung oder ein zweiter Worker hält also nie eine zweite Entscheidung fest, und der eindeutige Index des Entscheidungsprotokolls sorgt dafür auch dann, wenn zwei Worker im selben Moment auswerten.

Die Freigabe einer neuen Regelversion wertet Dokumente nicht erneut aus; darum bittet eine Person.

Nur die neueste Generation wird bearbeitet: Ein Vorschlag, den eine spätere Auswertung seines Dokuments ersetzt, wird nicht mehr bestätigt oder geändert, und nichts weiter wird ausgeführt, weder von der Engine noch von einer Person, solange eine andere Entscheidung zu dem Dokument ausgeführt und nicht rückgängig gemacht ist.

### Modi

- **Aus:** Die Regel wird übergangen.
- **Schatten:** Die Entscheidung wird mit der Klasse festgehalten, die die Regel für sich erreichen würde, ohne den Hauptschalter und die Prüfungen, die nur entscheiden, ob ein Mensch bestätigt, nichts wird ausgeführt, und sie ist kein offener Vorschlag.
- **Vorschlag:** Die Entscheidung wird festgehalten und wartet in der Liste der offenen Vorschläge.
- **Automatisch:** Die Aktion wird nur ausgeführt, wenn der Fall sicher ist und Automatische Ausführung erlauben des Unternehmens eingeschaltet ist; sonst ist die Entscheidung ein Vorschlag.

Eine Regel mit Modellschritt stellt ihrem Modell über den Adapter für Modelle eine begrenzte Frage, bevor ihre Vorschau gebaut wird: einmal je Entscheidung, nur wenn ihre Bedingungen zutreffen und das Unternehmen Modellschritte erlaubt, und nie neben einer zutreffenden Regel ohne Modellschritt, hinter die sie zurücktritt. Ein Fall ohne gültige Antwort ist höchstens ein Vorschlag. [Modellschritte](model-steps.md) beschreibt es.

### Der Durchlauf

Der Durchlauf läuft alle 15 Minuten (`*/15 * * * *` in `hooks.scheduler_events`). Für jedes Unternehmen, das Dokumente auswertet und einen gültigen handelnden Benutzer hat, und für jeden Auslöser auf einem Ereignis der Engine plant er die erste Auswertung der Dokumente ein, die keine Entscheidung haben: des Unternehmens, auf oder nach Auswerten ab datiert, gebucht, wo das Ereignis das Buchen ist, und ohne fehlgeschlagene Auswertung am letzten Tag, die ältesten nach ihrem Datum zuerst, höchstens 100 je Unternehmen und Auslöser jedes Mal. Er liest bis zu fünfmal so viele und überspringt die, die der Filter des Auslösers ablehnt. So holt er Dokumente nach, deren Hook verpasst wurde, Dokumente, die vor der Installation der App entstanden, und Auswertungen, die ganz fehlschlugen; diese warten einen Tag, bevor sie erneut versucht werden.

Danach fragt der Durchlauf die Vergleicher nach Schattenentscheidungen (siehe unten). Er setzt keine Regel aus: Aussetzen ist die Entscheidung einer Person.

## Was ein Paket erklärt

- **Auslöser** `Trigger(name, document_type, event, applies, company_field="company", date_field="posting_date")`: Das Ereignis ist eines der Ereignisse, an die die Engine gebunden ist, heute `on_submit`. `applies(document)` liest nur das Dokument. `company_field` und `date_field` nennen die Felder, die das Unternehmen und das Datum des Dokuments enthalten; der Durchlauf fragt sie ab.
- **Faktenquelle** `provide(document)` liefert die Fakten nach Schlüssel; sie darf die Datenbank lesen. Was sie nicht erklärt, bleibt außen vor.
- **Aktion** `build(facts, parameters)` bekommt die Parameter der Regel und unter `rule` Schlüssel, Version und Unternehmen der Regel, für die sie läuft; dasselbe gilt für die Werte der Änderung einer Person. `execute(preview)` läuft als handelnder Benutzer und liefert `{"doctype", "name"}` (weitere Schlüssel sind erlaubt) dessen, was sie erzeugt hat. `undo(reference, reason)` nimmt es zurück. Eine Aktion, die nie etwas tut, etwa eine, die an ihrem Vorschlag nur eine Bezeichnung zeigt, erklärt `compared=False`: Der Durchlauf fragt dann nie einen Vergleicher nach ihren Schattenentscheidungen, so dass sie nie die Trefferquoten-Schwelle erreichen, die eine solche Aktion weder bestehen kann noch braucht.
- **Prüfung** `evaluate(facts, preview)` liefert ihr eigenes `CheckResult`. Vor einer automatischen Ausführung müssen jede Prüfung, die das Register für die Aktion nennt, und jede, die die Regel hinzufügt, bestehen.
- **Vergleicher** `Comparer(name, trigger, compare)`: höchstens einer je Auslöser. `compare(document, preview)` bekommt das Dokument einer Schattenentscheidung und die mit ihr gespeicherte Vorschau, liest nur und liefert einen `Comparison`: übereinstimmend oder abweichend, jeweils mit einem Grund und dem Dokument, mit dem verglichen wurde, als `(Dokumenttyp, Name)`, oder ausstehend, mit einem Grund und ohne Dokument, solange noch nichts getan wurde.

### Schattenvergleiche

Für jede Schattenentscheidung auf einer Regel mit einer Vorschau, die noch nicht verglichen ist, die ältesten zuerst und höchstens 100 jedes Mal, fragt der Durchlauf den Vergleicher des Auslösers der Regel als handelnder Benutzer. Ausstehend wird beim nächsten Mal wieder gefragt; übereinstimmend oder abweichend wird einmal mit der Entscheidung gespeichert, mit seinem Grund und dem Dokument, mit dem verglichen wurde, für die Trefferquoten-Schwelle. Ein Vergleicher, der fehlschlägt, wird protokolliert und beim nächsten Mal wieder gefragt, da er nur liest. Der Vergleich wird mit `decisions.record_shadow_comparison` gespeichert, das eine Entscheidung einmal festhält. Danach fragt der Durchlauf noch einmal, höchstens 100 jedes Mal und die am frühesten verglichenen zuerst, nach den verglichenen Entscheidungen, deren verglichenes Dokument seither storniert oder gelöscht ist: Eine übereinstimmende oder abweichende Antwort ersetzt das alte Ergebnis, und eine ausstehende zieht es zurück (`decisions.withdraw_shadow_comparison`, protokolliert als `comparison_withdrawn`), so dass die Schwelle es nicht mehr zählt und die Entscheidung wieder verglichen wird, sobald etwas getan ist. Den Vergleicher des Pakets Buchhaltung beschreibt [Paket Buchhaltung](accounting.md#schattenvergleich).

## Betrieb

- **Handelnder Benutzer:** ein aktiver Systembenutzer mit der Rolle Automatisierungsbote und den Rollen, die die Aktionen brauchen; das Paket Buchhaltung braucht Accounts User. Er wird für jeden Auftrag erneut geprüft; ohne gültigen wird für das Unternehmen nichts festgehalten, und der Durchlauf überspringt es.
- **Beginn:** Auswerten ab. Dokumente mit einem Datum davor werden nie ausgewertet, weder vom Hook noch vom Durchlauf.
- **Erneut auswerten:** Die Schaltfläche Erneut auswerten an einer Entscheidung oder `automatisierungsbote.engine.reevaluate(subject_type, subject)` (POST, nur Manager) plant die nächste Generation ein. Abgelehnt wird es, solange eine ausgeführte Entscheidung zu dem Dokument nicht rückgängig gemacht ist, und für ein Dokument, für das kein Auslöser gilt.
- **Sofort durchgehen:** `automatisierungsbote.engine.run_sweep(company)` (POST, nur Manager) plant die verpassten Dokumente eines Unternehmens ein und vergleicht seine Schattenentscheidungen; es liefert die Anzahlen.
- **Zustand:** `automatisierungsbote.engine.health(company=None)` (nur Manager) liefert die Dokumente im Rahmen ohne Entscheidung (gezählt vor den eigenen Filtern der Auslöser, bis zu 10.000 je Unternehmen und Auslöser), die Entscheidungen des letzten Tages, die `fact_provider_failed`, `rule_invalid` oder `execution_failed` nennen, und die Einträge der Engine im Error Log des letzten Tages.

### Was das Protokoll enthält

Die Engine schreibt in den Logger `automatisierungsbote` eine Zeile je Ereignis: `automatisierungsbote event=<Ereignis>`, gefolgt von Feldern in fester Reihenfolge aus einer geschlossenen Menge: das Dokument als `<Dokumenttyp>:<Name>`, die Generation, das Unternehmen, der Auslöser, der Schritt, der Name des Entscheidungsdatensatzes, sein Duplikatschlüssel, Ergebnis, Modus, ob ausgeführt wird, die Regeln als `key@version`, die Prüfungen als `name=passed|failed`, die Grundcodes, der Modellschritt und seine Antwort, das Modell und die Dauer eines Aufrufs, die Übereinstimmung eines Vergleichs, ein Grundcode, eine Anzahl und die Klasse eines Fehlers. Ein Feld außerhalb dieser Menge wird abgelehnt. Das Protokoll enthält nie Fakten, Beträge, Namen, IBANs, Vorschauen, Einzelheiten von Gründen oder die Meldungen von Fehlern; die stehen in der Entscheidung. Die Ereignisse sind `decided`, `decision_exists`, `subject_missing`, `not_a_case`, `out_of_scope`, `acting_user_invalid`, `step_failed`, `execution_failed`, `evaluation_failed`, `hook_failed`, `enqueue_failed`, `swept`, `sweep_failed`, `trigger_fields_missing`, `compared`, `comparison_withdrawn`, `comparison_failed`, `reevaluation_asked`, `generation_invalid` und, vom Adapter für Modelle, `model_asked`.
