<!-- translated from docs/en/bankbote-interface.md sha256 b618e15b0da6817409a03fdf0e251013705d71d78298ecc34b13da23a701de88 -->
# Schnittstelle für das Abgleichwerkzeug von Bankbote

[English](../en/bankbote-interface.md)

Bankbote, die Schwester-App, die Kontoauszüge in ERPNext liefert, soll ein Abgleichwerkzeug bekommen: eine Seite, auf der ein Mensch Bankzeilen mit Belegen abgleicht. Ist Automatisierungsbote auf derselben Site installiert, zeigt das Werkzeug neben seinen eigenen Kandidaten die offenen Vorschläge der Regeln dieser App, lässt einen Menschen sie bestätigen oder ablehnen und hält im Entscheidungslog dieser App fest, was ein Mensch von Hand gebucht hat. Diese Seite ist der Vertrag dieser Naht, Schnittstellenversion 1, wie Automatisierungsbote sie anbietet. Sie ist so geschrieben, dass die nutzende Seite und ein Testanbieter für deren Tests allein aus ihr gebaut werden können.

Automatisierungsbote besitzt seine Regeln, die Engine, das Entscheidungslog, die Prüfungen, Bestätigen und Ablehnen und den Entwurf einer Regel aus einer Entscheidung. Das Werkzeug besitzt seine Seite, seine Kandidaten und deren Rangfolge und das Buchen und Abgleichen, das ein Mensch von Hand tut. Von Bankbote wird hier nichts importiert, und Automatisierungsbote arbeitet ohne Bankbote genauso.

## Den Anbieter finden

- Automatisierungsbote nennt seinen Anbieter in seiner `hooks.py`: `bankbote_reconciliation_providers = ["automatisierungsbote.integrations.bankbote.PROVIDER"]`. Das Werkzeug liest `frappe.get_hooks("bankbote_reconciliation_providers")` und löst einen Eintrag mit `frappe.get_attr` auf. Ohne Automatisierungsbote gibt es keinen Eintrag.
- `PROVIDER` ist ein Objekt mit sechs Methoden: `describe`, `proposals`, `confirm`, `reject`, `record_manual` und `rule_draft`. Es sind Python-Aufrufe im selben Prozess, keine Methoden des Desks oder von REST; das Werkzeug bietet eigene Methoden an und ruft aus ihnen den Anbieter auf.
- Das Werkzeug ruft zuerst `describe()` auf und nutzt den Anbieter nur, wenn `interface` eine Version ist, die es unterstützt. Sonst arbeitet es für diese Anfrage ohne den Anbieter.
- Ohne Bankbote liest niemand den Hook; der Eintrag ist eine Zeichenkette und lädt nichts. Kein Modul dieser App außerhalb von `automatisierungsbote/integrations/` importiert den Anbieter, und ein Test hält das fest.

## Aufrufe, Transaktionen und Ergebnisse

- **Als der Mensch.** Jede Methode läuft im Request des angemeldeten Menschen (`frappe.session.user`) und prüft dessen Rechte. Bestätigen bucht den Beleg als handelnder Benutzer des Unternehmens, wie das Bestätigen im Desk ([Betrieb](operation.md)).
- **In der Transaktion des Aufrufers.** Keine Methode schreibt die Transaktion fest oder rollt sie zurück. Wo eine Methode schreibt, nutzt sie eigene Sicherungspunkte und rollt nur bis zu ihnen zurück: Was das Werkzeug gebucht und was der Anbieter festgehalten hat, wird mit dem Request des Werkzeugs gemeinsam festgeschrieben oder zurückgerollt.
- **Sperren.** `confirm` und `reject` sperren die Entscheidung und die Entscheidungen zu ihrer Zeile bis zum Ende des Requests (`SELECT … FOR UPDATE`); `record_manual` sperrt die Banktransaktion und die Entscheidungen zu ihr.
- **Argumente** sind Python-Werte, wie bei jeder Methode beschrieben, kein JSON-Text.
- **Ergebnisse** sind Dicts, die `json.dumps` so schreibt, wie sie sind: Zeichenketten, ganze Zahlen, Wahrheitswerte, `None`, Listen und Dicts. Jedes hat den Schlüssel `ok`, außer dem Ergebnis von `describe`. Ein Erfolg hat `"ok": True` und die Schlüssel seiner Methode.
- **Ablehnungen.** Eine Methode, die ablehnt, gibt `{"ok": False, "reason": <Code>, "message": <Satz>}` zurück und hat nichts geändert. `reason` ist ein fester Code aus der [Tabelle unten](#grundcodes); `message` ist ein Satz in der Sprache des Menschen, der sagt, was falsch ist und was zu tun ist, auf Englisch oder Deutsch. Nur `record_manual` löst eine Ausnahme aus, statt eine Ablehnung zurückzugeben (siehe dort).
- **Texte** eines Ergebnisses (Kopfzeile, Beleg, Gründe, Prüfungen, Hinweise) sind in der Sprache des Menschen, mit den Datums- und Zahlenformaten der Site. Sie sind zum Anzeigen da, nicht zum Rechnen.

## describe()

Keine Argumente. Lehnt nie ab und braucht kein Recht.

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `app` | str | immer `"automatisierungsbote"` |
| `version` | str | die Version der installierten App, etwa `"0.3.1"` |
| `interface` | int | die Schnittstellenversion, die der Anbieter spricht: `1` |

## proposals(bank_transactions)

Die offenen Vorschläge der Regeln zu Bankzeilen. Liest nur.

**Argument.** `bank_transactions`: eine Liste (oder ein Tupel) der Namen von Banktransaktionen, höchstens 200 Einträge, jeder eine nicht leere Zeichenkette. Ein doppelt genannter Name wird einmal beantwortet.

**Ergebnis.**

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `ok` | bool | `True` |
| `rows` | dict | für jede genannte Banktransaktion, die es gibt und die der Mensch lesen darf: ihr Name als Schlüssel und als Wert der Vorschlag (unten) oder `None` |

Eine Zeile, die es nicht gibt oder die der Mensch nicht lesen darf, steht nicht in `rows`. Der Wert ist `None`, wenn die Zeile keinen Vorschlag hat, der auf einen Menschen wartet, oder wenn der Mensch die Entscheidung nicht lesen darf. Ein Vorschlag wartet auf einen Menschen, wenn die Regel ihn im Modus Vorschlag entschieden hat, er nicht ausgeführt ist, niemand ihn bestätigt, geändert oder abgelehnt hat und keine spätere Entscheidung zur Zeile ihn ersetzt, auch keine von Hand. Eine Zeile hat höchstens einen.

**Ein Vorschlag** ist ein Dict:

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `decision` | str | der Name der Entscheidung, für `confirm` und `reject` |
| `bank_transaction` | str | der Name der Zeile |
| `generation` | int | die Zählung der Auswertung der Zeile, ab 1 |
| `rule` | dict | die Regelversion, auf der er beruht: `name` (str, der Name der Regel), `key` (str), `version` (int), `title` (str, kann leer sein) |
| `preview_digest` | str | 64 kleine Hexadezimalzeichen: der SHA-256 der gespeicherten Vorschau der Entscheidung; wird unverändert an `confirm` zurückgegeben |
| `headline` | list of str | zwei Sätze: was die Zeile ist und was vorgeschlagen wird |
| `voucher` | dict or None | der Beleg, der gebucht würde (unten), oder `None`, wenn der Vorschlag keinen hat |
| `no_voucher` | str | warum es keinen Beleg gibt, wenn `voucher` `None` ist; sonst `""` |
| `reasons` | list of str | warum die Regel diesen Beleg vorschlägt, je ein Satz |
| `notes` | list of str | warum ein Mensch entscheidet, etwa „Die Regel läuft im Modus Vorschlag, daher bestätigt ein Mensch.“; je ein Satz |
| `checks` | dict | die Prüfungen der Entscheidung in drei Gruppen, jede eine Liste: `failed`, `not_evaluated` (konnte nichts beurteilen, weil nichts vorgeschlagen wurde), `passed`; jede Prüfung ist ein Dict mit `name` (str, der einfache Name der Prüfung), `title` (str) und `text` (str, der Satz ihres Ergebnisses) |
| `actions` | dict | was der Mensch tun darf: `confirm` und `reject`, jedes ein Dict mit `allowed` (bool), `reason` (str oder None, der Grundcode, wenn nicht erlaubt) und `message` (str oder None, sein Satz) |

**Der Beleg** ist ein Dict:

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `title` | str | die Art des Belegs, etwa „Bankbuchung“ |
| `rows` | list of dict | seine Felder, jedes mit `label` (str) und `value` (str) |
| `lines` | list of dict | seine Zeilen, jede mit `account`, `debit`, `credit` und `party` (je str; eine leere Zeichenkette, wo die Zeile keins hat) |
| `totals` | dict or None | `debit` und `credit` (je str) oder `None` |
| `remark` | str | seine Bemerkung oder `""` |

`actions.confirm.allowed` ist `False` mit `role_missing` für einen Menschen ohne die Rolle Automatisierungsbote Manager und mit `rule_not_released`, wenn die Regel inzwischen ausgesetzt, stillgelegt oder ersetzt wurde. `actions.reject.allowed` ist `False` mit `role_missing` für einen Menschen ohne die Rolle. Prüfungen, die erst im Moment des Bestätigens scheitern, sind erst dann bekannt: `confirm` kann einen erlaubten Vorschlag noch ablehnen.

**Ablehnungen.** `invalid_input`, wenn das Argument keine Liste nicht leerer Zeichenketten ist; `too_many_rows`, wenn es mehr als 200 Einträge hat.

**Rechte.** Lesen auf jeder Banktransaktion, Lesen auf Entscheidung für den Vorschlag.

## confirm(decision, preview_digest)

Bucht den Beleg eines offenen Vorschlags über das eigene Bestätigen der App (die Schaltfläche Bestätigen im Desk): Die Prüfungen laufen erneut, die Aktion bucht den Beleg und gleicht ihn ab, als handelnder Benutzer des Unternehmens, und die Entscheidung hält fest, wer sie wann bestätigt hat.

**Argumente.** `decision`: der Name aus einem Vorschlag. `preview_digest`: das `preview_digest` dieses Vorschlags, wie er gezeigt wurde.

**Genau das Gezeigte.** Unter der Sperre berechnet der Anbieter die Prüfsumme der gespeicherten Vorschau neu und bucht nur, wenn sie `preview_digest` gleicht. Die gespeicherte Vorschau einer Entscheidung ändert sich nie; eine andere Prüfsumme heißt, dass der Mensch die Vorschau einer anderen Entscheidung gesehen hat, und der Aufruf wird mit `preview_changed` abgelehnt.

**Ergebnis.**

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `ok` | bool | `True` |
| `decision` | str | der Name der Entscheidung |
| `voucher` | dict | der gebuchte Beleg: `doctype` (str, etwa `"Journal Entry"` oder `"Payment Entry"`) und `name` (str) |

**Ablehnungen,** in dieser Reihenfolge geprüft: `invalid_input` (`decision` ist keine nicht leere Zeichenkette oder `preview_digest` keine Zeichenkette), `role_missing`, `decision_not_found`, `not_a_proposal`, `already_reviewed`, `already_executed`, `no_preview`, `no_single_rule`, `superseded`, `subject_handled`, `preview_changed`, `rule_not_released`, `confirmation_failed`. Bei `confirmation_failed` wurde die Buchung bis zum Sicherungspunkt des Anbieters zurückgerollt, und nichts ist gebucht; die Meldung endet mit dem Satz der Ablehnung der App, etwa einer Prüfung, die jetzt scheitert, oder einem handelnden Benutzer, der nicht gültig ist.

**Rechte.** Die Rolle Automatisierungsbote Manager und Lesen auf der Entscheidung. Der Mensch braucht kein Recht auf Belegen: Der handelnde Benutzer bucht.

## reject(decision, reason)

Lehnt einen offenen Vorschlag oder Kandidaten über das eigene Ablehnen der App ab. Nichts wird gebucht; die Zeile bleibt für einen Menschen.

**Argumente.** `decision`: der Name aus einem Vorschlag. `reason`: eine nicht leere Zeichenkette, gespeichert als Begründung der Bearbeitung.

**Ergebnis.** `{"ok": True, "decision": <str>}`.

**Ablehnungen,** in dieser Reihenfolge: `invalid_input`, `role_missing`, `decision_not_found`, `not_a_proposal`, `already_reviewed`, `already_executed`, `reason_missing`.

**Rechte.** Die Rolle Automatisierungsbote Manager und Lesen auf der Entscheidung.

## record_manual(bank_transaction, result, shown)

Hält im Entscheidungslog fest, dass der Mensch für eine Zeile einen Beleg von Hand gebucht oder zugeordnet hat: eine Entscheidung von Hand ([Datenmodell](data-model.md#entscheidungen-von-hand)). Das Werkzeug ruft es auf, nachdem es den Beleg gebucht oder abgeglichen hat, in derselben Transaktion.

**Argumente.**

- `bank_transaction`: der Name der Zeile.
- `result`: der Beleg, den der Mensch angelegt oder zugeordnet hat, als `{"doctype": <str>, "name": <str>}` (ein Paar `(doctype, name)` wird auch genommen). Er muss gebucht sein, vom Menschen lesbar und mit der Zeile abgeglichen: Eine Zeile ihrer Tabelle Bank Transaction Payments nennt ihn.
- `shown`: was der Mensch gesehen hat, ein Dict mit genau diesen Schlüsseln:

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `candidates` | list of dict | die Kandidaten, die dem Menschen gezeigt wurden, höchstens 50, in der gezeigten Reihenfolge |
| `chosen` | int or None | der Index in `candidates` des Kandidaten, den der Mensch gewählt hat, ab 0; `None`, wenn er keinen davon gewählt hat, etwa bei einer Buchung auf ein Konto |
| `preview_digest` | str | die Prüfsumme der Vorschau, die der Mensch vor dem Buchen gesehen hat, 1 bis 128 Zeichen; wie das Werkzeug sie berechnet, legt es selbst fest |

Jeder Kandidat ist ein Dict mit genau diesen Schlüsseln:

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `rank` | int | sein Rang, ab 1; gleichrangige Kandidaten haben denselben |
| `kind` | str | was er ist, als einfacher Name: kleine Wörter, verbunden mit `_`, in Gruppen, verbunden mit `.`, etwa `invoice`, `voucher` oder `bank.fee` |
| `reference` | dict or None | das Dokument, das er nennt, `{"doctype": <str>, "name": <str>}`, oder `None` |
| `reasons` | list of str | seine Gründe, wie der Mensch sie gelesen hat, höchstens 20, jeder 1 bis 500 Zeichen |

Ein hier nicht genannter Schlüssel wird abgelehnt.

**Ergebnis.**

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `ok` | bool | `True` |
| `decision` | str | der Name der Entscheidung von Hand, die den Beleg festhält |
| `created` | bool | `True`, wenn sie jetzt festgehalten wurde; `False`, wenn eine stehende Entscheidung von Hand diesen Beleg zur Zeile schon festhält, die dann zurückgegeben und gelassen wird, wie sie ist |

**Was es tut.** Es hält eine Entscheidung von Hand als nächste Generation der Zeile fest, mit den Fakten der Zeile, wie das Paket Buchhaltung sie liest, dem Beleg, dem, was der Mensch gezeigt bekam, dem Menschen und der Zeit. Ein offener Vorschlag der Zeile wird im selben Schritt von ihr ersetzt: Er ist nicht mehr offen, `proposals` gibt für die Zeile `None`, `confirm` lehnt ihn mit `superseded` ab, und sein Formular sagt, dass ein Mensch es von Hand erledigt hat. Ein zweiter Aufruf mit demselben Beleg hält nichts fest und gibt dieselbe Entscheidung zurück; ein Aufruf mit einem anderen Beleg, etwa dem zweiten Beleg einer in zwei Schritten abgeglichenen Zeile, hält eine neue Entscheidung fest.

**Im Zweifel nichts.** `record_manual` gibt nichts zurück, was es nicht festhalten kann: Es löst eine Ausnahme aus. Eine Ablehnung löst `frappe.ValidationError` aus (die Unterklasse `automatisierungsbote.integrations.bankbote.Refused`), deren Attribut `reason` der Grundcode und deren Meldung sein Satz ist; das Werkzeug liest `getattr(error, "reason", None)` und muss die Klasse nicht importieren. Jede andere Ausnahme, etwa eine der Datenbank, kann ebenso kommen. Was auch immer ausgelöst wird: Nichts wurde festgehalten, und das Werkzeug rollt seine eigene Buchung zurück, etwa bis zu dem Sicherungspunkt, den es vor dem Buchen gesetzt hat, damit kein Beleg ohne den Eintrag im Log stehen bleibt.

**Ablehnungen,** in dieser Reihenfolge: `invalid_input` (`bank_transaction` ist keine nicht leere Zeichenkette), `row_not_found`, `row_not_writable`, `result_invalid`, `voucher_not_found`, `voucher_not_on_row`, `shown_invalid` (die Meldung nennt den Teil, der falsch ist: `shown`, `candidates`, `chosen` oder `preview_digest`), `recorded_meanwhile` (im selben Moment wurde eine andere Entscheidung zur Zeile festgehalten; erneut versuchen).

**Rechte.** Lesen und Schreiben auf der Banktransaktion und Lesen auf dem Beleg. Keine Rolle von Automatisierungsbote: Wer die Zeile von Hand abgleichen darf, bekommt es festgehalten.

## rule_draft(decision)

Speichert den Entwurf einer Regel aus einer Entscheidung, über das eigene Entwerfen der App (Regel daraus anlegen): eine Regel des Unternehmens der Entscheidung im Modus Schatten, auf dem Auslöser der Zeile, mit Bedingungen auf den Fakten, die die Zeile erkennen lassen (ihre Richtung und das erste bekannte von IBAN, Gläubiger-ID, Mandatsreferenz und Name der Gegenseite), der Aktion, die der Beleg nahelegt, und einem Schlüssel. Ihre Parameter bleiben leer, und ihr Titel ist „Aus Entscheidung … angelegt“ mit dem Namen der Entscheidung. Nichts wird freigegeben.

**Argument.** `decision`: der Name einer Entscheidung, bei der keine Regel zutraf oder deren Zeile ein Mensch gebucht hat, etwa der Entscheidung, die `record_manual` zurückgibt.

**Ergebnis.**

| Schlüssel | Typ | Bedeutung |
|---|---|---|
| `ok` | bool | `True` |
| `rule` | str | der Name der neuen Regel, um ihr Formular zu öffnen |
| `notes` | list of str | Sätze für den Menschen, etwa ein Fakt, der keine Bedingung ist, aber helfen kann |

**Ablehnungen,** in dieser Reihenfolge: `invalid_input`, `role_missing`, `decision_not_found`, `rule_not_permitted`, `rule_draft_refused`, `no_trigger`, `no_action` (der Beleg legt keine Aktion des Pakets nahe; der Mensch legt die Regel aus dem Formular der Entscheidung an und wählt die Aktion dort), `draft_invalid` (die Regel konnte nicht gespeichert werden; die Meldung endet mit dem Grund).

**Rechte.** Die Rolle Automatisierungsbote Manager, Lesen auf der Entscheidung und Schreiben auf Regeln des Unternehmens.

## Grundcodes

| Code | Methoden | Was falsch ist |
|---|---|---|
| `invalid_input` | alle außer `describe` | ein Argument hat nicht die hier beschriebene Form |
| `too_many_rows` | `proposals` | mehr als 200 Namen |
| `role_missing` | `confirm`, `reject`, `rule_draft`; `actions` eines Vorschlags | dem Menschen fehlt die Rolle Automatisierungsbote Manager |
| `decision_not_found` | `confirm`, `reject`, `rule_draft` | die Entscheidung gibt es nicht, oder der Mensch darf sie nicht lesen |
| `not_a_proposal` | `confirm`, `reject` | die Entscheidung ist kein offener Vorschlag (bei `reject`: kein Vorschlag und kein Kandidat) |
| `already_reviewed` | `confirm`, `reject` | ein Mensch hat sie schon bestätigt, geändert oder abgelehnt |
| `already_executed` | `confirm`, `reject` | sie ist schon ausgeführt |
| `no_preview` | `confirm` | sie hat keinen Beleg zum Buchen |
| `no_single_rule` | `confirm` | sie beruht auf mehr als einer Regel |
| `superseded` | `confirm` | eine spätere Entscheidung zur Zeile ersetzt sie, etwa eine von Hand |
| `subject_handled` | `confirm` | eine andere Entscheidung zur Zeile wurde ausgeführt und ist nicht rückgängig gemacht |
| `preview_changed` | `confirm` | `preview_digest` ist nicht die Prüfsumme der gespeicherten Vorschau |
| `rule_not_released` | `confirm`; `actions` eines Vorschlags | die Regel ist nicht mehr mit dem Hash freigegeben, den die Entscheidung nennt |
| `confirmation_failed` | `confirm` | das Bestätigen der App hat abgelehnt oder ist gescheitert; nichts wurde gebucht |
| `reason_missing` | `reject` | die Begründung ist leer |
| `row_not_found` | `record_manual` | die Banktransaktion gibt es nicht, oder der Mensch darf sie nicht lesen |
| `row_not_writable` | `record_manual` | der Mensch darf die Banktransaktion nicht schreiben |
| `result_invalid` | `record_manual` | `result` nennt keinen Dokumenttyp und Namen |
| `voucher_not_found` | `record_manual` | den Beleg gibt es nicht, er ist nicht gebucht, oder der Mensch darf ihn nicht lesen |
| `voucher_not_on_row` | `record_manual` | der Beleg ist nicht mit der Zeile abgeglichen |
| `shown_invalid` | `record_manual` | `shown` hat nicht die hier beschriebene Form |
| `recorded_meanwhile` | `record_manual` | im selben Moment wurde eine andere Entscheidung zur Zeile festgehalten |
| `rule_draft_refused` | `rule_draft` | eine Regel traf auf die Entscheidung zu, und kein Mensch hat ihre Zeile gebucht |
| `no_trigger` | `rule_draft` | kein Auslöser eines Pakets liest Dokumente vom Typ der Entscheidung |
| `no_action` | `rule_draft` | der Beleg legt keine Aktion nahe |
| `rule_not_permitted` | `rule_draft` | der Mensch darf keine Regeln des Unternehmens schreiben |
| `draft_invalid` | `rule_draft` | der Entwurf konnte nicht gespeichert werden |

Die Sätze sind die englischen Quelltexte in `automatisierungsbote/messages.py` (`PROVIDER_REFUSALS`) mit ihren deutschen Zeilen in `translations/de.csv`.

## Was Bestätigen braucht

Bestätigen und Ablehnen brauchen die Rolle Automatisierungsbote Manager, wie im Desk. Diese Rolle schreibt, gibt frei, setzt aus und legt still auch Regeln, ändert ihre Modi und macht ausgeführte Entscheidungen rückgängig ([Datenmodell](data-model.md#wer-was-tun-darf)). Ein Buchhalter, der im Werkzeug nur Vorschläge bestätigen oder ablehnen soll, bekommt all das also mit, oder er überlässt die Vorschläge jemandem, der die Rolle hat; ohne sie zeigt das Werkzeug den Vorschlag mit gesperrten Tasten und dem Satz von `role_missing`. Buchen von Hand und `record_manual` brauchen keine Rolle von Automatisierungsbote. Ob eine eigene Rolle gewünscht ist, die nur bestätigt und ablehnt, ist offen.

## Versionen

- Der Anbieter spricht genau eine Schnittstellenversion und sagt in `describe`, welche. Das Werkzeug führt die Menge der Versionen, die es unterstützt, und nutzt den Anbieter nur bei einer davon.
- **Innerhalb von Schnittstelle 1** kann ein Ergebnis Schlüssel hinzubekommen, und eine Ablehnung kann einen Grundcode tragen, den diese Seite noch nicht nennt; das Werkzeug übergeht Schlüssel, die es nicht kennt, und zeigt die `message` eines Codes, den es nicht kennt. Eine Methode kann auch ein Argument in einer Form annehmen, die sie vorher abgelehnt hat. Sonst ändert sich innerhalb von Schnittstelle 1 nichts.
- **Schnittstelle 2** braucht alles andere: einen Schlüssel entfernen oder umbenennen, seinen Typ oder seine Bedeutung ändern, einen Wert, den er nicht mehr hat, ein neues Pflichtargument, eine entfernte oder umbenannte Methode, ablehnen, was angenommen wurde, oder eine andere Transaktionssemantik. Das Werkzeug sendet nur die Schlüssel, die diese Seite nennt, damit ein Anbieter von Schnittstelle 1 sie nie ablehnt.

## Ein Testanbieter

Ein Test des Werkzeugs kann unter dem Hook einen eigenen Anbieter eintragen, etwa diesen, der jede Methode in den Formen oben beantwortet:

```python
class FakeProvider:
	def describe(self):
		return {"app": "automatisierungsbote", "version": "0.0.0", "interface": 1}

	def proposals(self, bank_transactions):
		if len(bank_transactions) > 200:
			return {"ok": False, "reason": "too_many_rows", "message": "At most 200 rows."}
		return {"ok": True, "rows": dict.fromkeys(bank_transactions)}

	def confirm(self, decision, preview_digest):
		return {"ok": True, "decision": decision, "voucher": {"doctype": "Journal Entry", "name": "JV-1"}}

	def reject(self, decision, reason):
		return {"ok": True, "decision": decision}

	def record_manual(self, bank_transaction, result, shown):
		return {"ok": True, "decision": "decision-1", "created": True}

	def rule_draft(self, decision):
		return {"ok": True, "rule": "bank.example-1", "notes": []}
```

Ein Vorschlag in `rows` eines solchen Testanbieters hat die Schlüssel der Tabelle unter [proposals](#proposalsbank_transactions); ein Testanbieter von `record_manual`, der ablehnt, löst eine Ausnahme mit dem Attribut `reason` aus.
