<!-- translated from docs/en/architecture.md sha256 74d9ec4125a4f156a220bd09ecb6abc2816d6f6bb5decb21fc90c8ce1226dd65 -->
# Architektur

[English](../en/architecture.md)

Diese Seite beschreibt, wie die App geteilt ist. Sie beschreibt die Teile, die es gibt; alles andere ist eine Richtung, kein Versprechen.

## Kern und Pakete

Die App hat zwei Schichten:

- **Der Kern** (`automatisierungsbote/core/`) kennt keine Fachlichkeit und importiert kein Frappe, so dass seine Tests ohne Bench laufen. Er soll alles enthalten, was nicht davon abhängt, was automatisiert wird: Regeln und ihre Bedingungen, Prüfungen, Entscheidungen, die Prüfliste, die Modi einer Regel, das Rückgängigmachen und die Nachvollziehbarkeit.
- **Die Pakete** (`automatisierungsbote/packs/`) bringen eine Fachlichkeit. Ein Paket erklärt, womit der Kern arbeitet: Auslöser, die sagen, welche Dokumente eine Auswertung starten; Faktenquellen, die sagen, was über einen Fall bekannt ist; Aktionen, die etwas in ERPNext tun; Prüfungen, die bestehen müssen, bevor eine Aktion ohne einen Menschen laufen darf; und Prompt-Vorlagen für Modellschritte. Das erste Paket ist die Buchhaltung (`automatisierungsbote/packs/accounting/`).

Der Kern kennt kein Paket. Ein Test hält beide Schichten an ihre Importe: Der Kern importiert weder Frappe noch ein Paket, und kein Paket importiert Frappe auf oberster Ebene.

## Das Register

Das Register (`automatisierungsbote/core/registry.py`) hält, was die Pakete erklären.

- Ein Paket ist ein Modul mit einer Funktion `register(registry)`. `automatisierungsbote/packs/__init__.py` listet die Pakete der App, und `registry.build(packs)` lässt jedes von ihnen eintragen.
- Ein Paket erklärt einen Eintrag mit `registry.declare(declaration, pack=...)`. Es gibt sechs Erklärungen:
  - `Trigger(name, document_type, event, applies, company_field, date_field)`: ein Dokumenttyp wie `Bank Transaction`, ein Ereignis wie `on_submit`, `applies(document)`, ein billiger Filter, der nur das Dokument liest, und die Felder des Unternehmens und des Datums des Dokuments, vorgegeben `company` und `posting_date`. `describe(facts)` liefert, wenn angegeben, wie ein Mensch ein Dokument des Auslösers aus den Fakten liest, die seine Entscheidung gespeichert hat (siehe unten). `identity` ist, wenn angegeben, eine `Identity`, die die Fakten nennt, die einen Fall erkennen, für eine Regel aus einer Entscheidung ([Regelmodell](rules.md#eine-regel-aus-einer-entscheidung)).
  - `FactProvider(name, triggers, facts, provide)`: die Auslöser, deren Dokumente sie liest, die Fakten, die sie liefern darf, und `provide(document)`, das die Fakten nach Schlüssel liefert. Jeder Fakt ist ein `Fact(key, type, label)` mit einem Typ aus der festen Menge Text, Code, Zahl, Datum und Wahrheitswert und einer englischen Bezeichnung, die die Oberfläche übersetzt. Ein Faktenschlüssel ist über alle Faktenquellen eindeutig.
  - `Action(name, build, execute, undo, compared, parameters, describe, summary)`: `build(facts, parameters)` liefert die Vorschau dessen, was getan würde, `execute(preview)` tut es und liefert einen Verweis auf das Erzeugte, `undo(reference, reason)` nimmt es zurück; `compared=False` hält die Schattenentscheidungen einer Aktion, die nie etwas tut, vom Vergleich fern ([Engine](engine.md#schattenvergleiche)). `parameters` erklärt die Parameter, die die Aktion nimmt, jeden als `Parameter(key, type, label, help, placeholders)` mit dem Typ `check`, `number`, `lines` oder `text`, einer englischen Beschriftung und Hilfe, die die Oberfläche übersetzt, und bei einem Text seinen Platzhaltern; das Formular einer Regel bearbeitet sie ([Regelmodell](rules.md#parameter)). Der Schlüssel `rule` gehört der Engine und wird nie erklärt. Eine Aktion ohne erklärte Parameter nimmt trotzdem jeden; das Formular zeigt sie dann als JSON. `describe(preview)` liefert, wenn angegeben, wie ein Mensch die Vorschau liest, und `summary` ist, wenn angegeben, ein englischer Satz darüber, was die Aktion allgemein erzeugt, den das Regelblatt zeigt.
  - `Check(name, evaluate, actions, title, explain)`: `evaluate(facts, preview)` liefert ein Prüfergebnis, das bestanden oder nicht bestanden mit einem Grund sagt; `actions` nennt die Aktionen, für die die Prüfung gilt, und eine leere Liste heißt jede Aktion. `title` ist ihr schlichter englischer Titel, und `explain(code, detail)` liefert, wenn angegeben, den Satz zum Grund eines Ergebnisses.
  - `PromptTemplate(name, version, facts, render, answer, required, redact)`: Kennung und Version eines Prompts, die Fakten, die er senden darf, `render(facts)`, die einzigen Antworten, die er annimmt (eine Auswahl, eine Einordnung oder ein Auszug), die Fakten, ohne die er nicht gefragt wird, und eine Schwärzung dessen, was er sendet ([Modellschritte](model-steps.md)).
  - `Comparer(name, trigger, compare, explain)`: für die Schattenentscheidungen eines Auslösers sagt `compare(document, preview)`, ob das, was seitdem getan wurde, mit der Vorschau übereinstimmt; höchstens einer je Auslöser ([Engine](engine.md#was-ein-paket-erklärt)). `explain(code)` liefert, wenn angegeben, den Satz zum Grund eines Vergleichs; `describe(doctype, name)` die `VoucherView` des Belegs, den ein Mensch gebucht hat, die das Formular neben dem Vorschlag zeigt; und `suggest(document)` die Aktion, deren Form dieser Beleg hat.
- Ein Eintrag hat eine Art (Auslöser, Faktenquelle, Aktion, Prüfung, Prompt-Vorlage oder Vergleicher), einen Namen, den Namen seines Pakets, ein aufrufbares Ziel und seine Erklärung. `registry.register(kind, name, target, pack=...)` trägt einen Eintrag ohne Erklärung ein.
- Ein Name ist schlicht: Wörter in Kleinbuchstaben, verbunden mit `_`, in Gruppen verbunden mit `.`, etwa `bank.fees`. Innerhalb einer Art ist ein Name eindeutig; ihn ein zweites Mal einzutragen ist ein Fehler, gleich welches Paket es versucht.
- Die Auflistung ist nach Art und dann nach Name sortiert und hängt so nicht von der Reihenfolge ab, in der die Pakete eintragen.
- Wie sich eine Entscheidung liest, wird aus Werten von `automatisierungsbote/core/display.py` gebaut: Ein `Sentence` ist ein englischer Quelltext mit Platzhaltern nach Namen und typisierten Werten (ein Betrag als `Decimal` oder `Money`, ein Datum, ein zu übersetzendes Wort als `Term`, ein Dokument als `Link` und ein Dokument, wie ein gespeicherter Wert es nennt, als `Reference`, die die Site nachschlägt, wenn die Entscheidung erscheint, etwa eine Partei nach ihrer Nummer mit ihrem Namen), und ein Paket beschreibt sein Dokument als `DocumentView` (Überschrift, Tabelle, was nicht bekannt ist, die Zusammenfassung für die Liste) und seinen Vorschlag als `ProposalView` (Überschrift, der Beleg als `VoucherView` mit seinen Zeilen in Soll und Haben, die Gründe in Sätzen, die Prüfungen, die nichts beurteilen konnten, weil nichts vorgeschlagen wurde). Ein Paket formatiert und übersetzt nie; `automatisierungsbote/records/presentation.py` gibt die Ansichten mit den Formaten der Site aus und gibt jedem Grundcode des Kerns einen Satz. Jede Beschreibung ist freiwillig: Ohne sie, oder wenn sie scheitert, wird eine Entscheidung aus den erklärten Fakten und der Vorschau gezeigt und ein Grund mit seinem Code.
- Das Register findet Erklärungen nach Namen und beantwortet, was die Engine und die Freigabe einer Regel brauchen: die Auslöser eines Dokumenttyps und Ereignisses, die Fakten und ihre Typen für einen Auslöser und die Prüfungen, die für eine Aktion gelten. `build` weist Erklärungen zurück, die nennen, was kein Paket erklärt: einen unbekannten Auslöser einer Faktenquelle, eine unbekannte Aktion einer Prüfung, einen unbekannten Fakt einer Prompt-Vorlage, einen unbekannten Auslöser eines Vergleichers und einen zweiten Vergleicher eines Auslösers.

Das Paket Buchhaltung trägt einen Auslöser auf gebuchte Banktransaktionen, deren Fakten, fünf Aktionen und ihre Prüfungen ein. Seine Entscheidungen über Bankdaten sind reine Funktionen über einfache Datensätze, ohne Frappe; sein Anschluss an die Site (`packs/accounting/site.py`) importiert Frappe nur innerhalb seiner Funktionen. Beides beschreibt [Paket Buchhaltung](accounting.md).

## Regeln, Ergebnisse und Entscheidungen

Der Kern beschreibt eine Regel und ihre Auswertung als Werte, ohne etwas zu speichern; [Regelmodell](rules.md) beschreibt sie im Einzelnen.

- **Bedingungen** (`core/conditions.py`, `core/pattern.py`): Gruppen von Zeilen, gegen die Typen der Fakten eines Auslösers übersetzt und mit drei Werten ausgewertet: wahr, falsch und unbekannt.
- **Regelversionen** (`core/rules.py`): eine Regel mit festem Schlüssel und einer Version, ihr kanonischer Inhalt und dessen SHA-256 sowie die Prüfung einer Regel gegen das Register vor der Freigabe.
- **Zustände und Modi** (`core/lifecycle.py`): die Zustände Entwurf, freigegeben, ausgesetzt und stillgelegt, die Modi aus, Schatten, Vorschlag und automatisch und die Wechsel zwischen ihnen mit den Rollen, die sie vornehmen dürfen.
- **Ergebnis** (`core/outcome.py`): die Klasse eines Falls (sicher, Vorschlag, Kandidat oder keine), sein wirksamer Modus und ob etwas ausgeführt wird.
- **Entscheidungsdatensatz** (`core/decision.py`): der unveränderliche Wert einer Auswertung mit seiner kanonischen Form, seinem Duplikatschlüssel und den Feldern, die protokolliert werden dürfen.
- **Trefferquoten-Schwelle** (`core/gate.py`): ob eine Regel vom Schatten- in den automatischen Modus wechseln darf.
- **Kanonische Form** (`core/canonical.py`): der JSON-Text und der SHA-256 eines Werts, unabhängig von der Reihenfolge seiner Schlüssel, mit exakten Dezimalzahlen, und das JSON, das ein Mensch für einen Wert schreiben würde, so wie die Editoren des Desks es speichern.
- **Fragen** (`core/questions.py`): die begrenzte Frage eines Modellschritts, ihre kanonische Form und das strenge Lesen ihrer Antwort ([Modellschritte](model-steps.md)).
- **Auswertung** (`core/evaluation.py`): die Auswertung eines Falls von den Fakten seiner Quellen bis zur Entscheidung, die von der Ausführung zurückgehaltene Entscheidung, der Vergleich einer Schattenentscheidung und die Zeile des Protokolls der Engine ([Engine](engine.md)).

## Die Seite von Frappe

Die Teile, die Frappe brauchen, liegen außerhalb des Kerns: `hooks.py`, das Modul mit Arbeitsbereich und Seitenleiste, der Eintrag in der Leiste (`dock/`), der Kasten „Über Automatisierungsbote“ (`about.py` ohne Frappe, `about_block.py` für den Desk, `fixtures/`), die Übersetzungen (`translations/de.csv`) sowie die Rollen und das Aufräumen, wenn die App entfernt wird (`install.py`).

Die DocTypes des Kerns liegen in `automatisierungsbote/automatisierungsbote/doctype/`; [Datenmodell](data-model.md) beschreibt sie. Ihre Controller überlassen jede Verhaltensregel dem Kern:

- **`records/`** hält ohne Frappe, wie die DocTypes die Werte des Kerns speichern und zurücklesen: die Tabelle der Bedingungen als Bedingungen, die Felder eines Regeldokuments als Regelversion, die Parameter einer Regel als Felder ihres Formulars, eine Entscheidung als Felder des Entscheidungsprotokolls, den handelnden Benutzer eines Unternehmens; dazu die Zahlen der Auswertungen und den Inhalt des Regelblatts ([Auswertungen](reports.md)). Seine Tests laufen ohne Bench und decken es vollständig ab.
- **`rules.py`** prüft eine Regel beim Speichern und bei der Freigabe und enthält die Aktionen einer Regel: die Änderungen von Zustand und Modus über die Übergangstabellen des Kerns, die neue Version eines Schlüssels und die Trefferquoten-Schwelle.
- **`decisions.py`** ist die eine Stelle, die das Entscheidungsprotokoll schreibt, mit seinen Abfragen für die Prüfliste und die Schwelle, der Prüfung einer Entscheidung gegen ihre kanonische Form, dem Schattenvergleich für die Engine und die Pakete und den Aktionen einer Person an einer Entscheidung: bestätigen, ändern, ablehnen und rückgängig machen, die die Aktion aufrufen, die ein Paket eingetragen hat.
- **`engine.py`** ist die Engine: der Platzhalter-Hook auf das Buchen, der Auftrag der Auswertung, der Durchlauf mit den Schattenvergleichen und die Methoden des Managers, ein Dokument erneut auszuwerten, ein Unternehmen sofort durchzugehen und den Zustand zu lesen ([Engine](engine.md)).
- **`flow_adapter.py`** ist das eine Modul, das das Flow-Modul von Frappe und die Bibliothek berührt, mit der Frappe Modelle aufruft: Es löst das Flow Model eines Unternehmens auf und stellt ihm die Frage eines Modellschritts ([Modellschritte](model-steps.md#einrichtung)).
- **`reports.py`** liest die Site für die Auswertungen und das Regelblatt und gibt zurück, was `records/` daraus berechnet; es schreibt nichts.
- **`guard.py`** ist die Sperre für das, was nur die App schreibt: Entscheidungen sowie Zustand und Modus einer Regel.
- **`site_registry.py`** baut das Register der Site einmal aus den Paketen; die Tests ersetzen es durch ein eigenes Paket.
- **`messages.py`** hält die Meldungen des Servers als englische Quelltexte.

Das Paket Buchhaltung bringt die DocTypes seiner Einstellungen je Unternehmen, Bank Posting Settings, und ihrer Sperrliste mit sowie das Feld `automation_decision` an Buchungssatz und Zahlung, das `install.py` anlegt und entfernt; ein Hook am Entscheidungsprotokoll verknüpft einen Beleg mit der Entscheidung, für die er gebucht wurde.

Die Engine reagiert über einen Platzhalter-Hook auf das Buchen jedes Dokuments, wertet in einem Hintergrundauftrag aus und geht alle 15 Minuten nach; [Engine](engine.md) beschreibt sie.
