<!-- translated from docs/en/accounting.md sha256 e582ca3b77d3beaea9e7fc91643a949e4c2156d5b62045cf526f0fccdb9ffaea -->
# Paket Buchhaltung

[English](../en/accounting.md)

Das Paket Buchhaltung (`automatisierungsbote/packs/accounting/`) enthält die Entscheidungen über Bankdaten: ob eine Zeile eine Umbuchung zwischen eigenen Konten ist, genau eine offene Rechnung bezahlt, eine Bankgebühr oder ein Zins ist oder eine gebuchte Verbindlichkeit bezahlt, und welche Sperren sie besteht. Es sind reine Funktionen über einfache Datensätze: Sie importieren kein Frappe, lesen und schreiben nichts und geben für dieselbe Eingabe immer dasselbe Ergebnis. Das Paket trägt sie noch nicht ein, bucht nichts und bringt keinen DocType und kein benutzerdefiniertes Feld mit.

## Ergebnisse

Jede Funktion gibt ein `Result` (`results.py`) mit einem von drei Zuständen zurück:

- **sicher** (`certain`): Die Funktion hat entschieden; `value` enthält die Entscheidung.
- **nicht sicher** (`not certain`): Etwas spricht dafür, aber nicht genug; `value` ist leer, und `candidates` kann enthalten, was nahe kam. Ein Ergebnis, das nicht sicher ist, ist nie geraten.
- **nicht zutreffend** (`not applicable`): Die Zeile ist kein solcher Fall.

Ein Ergebnis trägt immer `reasons`: jeweils einen Grundcode aus `Code` mit Parametern als Zeichenketten, etwa `amount_above_cap` mit `amount` und `cap`. Ein Grund trägt keinen freien Text, so dass er gespeichert, gezählt und übersetzt werden kann. Ein sicheres Ergebnis nennt die Belege, auf denen es beruht; ein Ergebnis, das nicht sicher ist, nennt, was fehlschlug oder fehlt.

Eine Buchung ist Daten (`Posting`): ein Datum, eine Währung, ein Merkmal `proposal_only` und Zeilen (`PostingLine`) mit Seite (`debit` Soll, `credit` Haben), einem genauen Betrag und dem Konto nach seiner **Rolle**: `bank` (mit dem Schlüssel des eigenen Kontos als `qualifier`), `transit`, `fee_expense`, `interest_income` oder `liability` (mit der Kontorolle der Verbindlichkeit als `qualifier` und ihrer `party`). Der Code nennt kein Konto eines Kontenrahmens. Jede Buchung ist ausgeglichen.

## Datensätze

Die Datensätze (`records.py`) halten, was eine Site weiß:

- `BankRow`: eine Zeile eines Bankkontos oder eines Zahlungsdienstes: `key`, `account` (der Schlüssel des eigenen Kontos), `company`, `booking_date` (Buchungstag), `value_date` (Wertstellung), der Betrag als `amount` (mit Vorzeichen, eine Gutschrift ist positiv) oder als `deposit` und `withdrawal` (ohne Vorzeichen), `currency`, `counterparty_name`, `counterparty_iban`, `text`, `reference`, `end_to_end_reference`, `mandate_reference`, `creditor_id`, `bank_transaction_code` (Geschäftsvorfallcode), `source_event_code`, `source_bank_reference` und `related_source_record_id`.
- `OpenInvoice`: `number` (die Nummer, die die Gegenseite angibt: der Name einer Ausgangsrechnung, die Nummer des Lieferanten bei einer Eingangsrechnung), `kind` (`sales` oder `purchase`), `company`, `party`, `outstanding` (offener Betrag), `currency`, `party_ibans`, `posting_date`, `due_date`.
- `OpenLiability`: `account_role` (etwa `wage_tax`), `company`, `amount`, `period` (`YYYY-MM` oder `YYYY-Qn`), `party`.
- `OwnAccount`: `key`, `company`, `currency`, `iban`, `account_number`, `ledger_account`.

**Unbekannt ist nicht abwesend.** Ein leeres Feld (`None` oder eine leere Zeichenkette) bedeutet, dass der Wert nicht bekannt ist, nie, dass die Bank keinen geschickt hat: Ein Transport, der ein Feld nicht füllt, sieht genauso aus wie eine Bank, die nichts dafür hat. Eine Funktion, die ein unbekanntes Feld braucht, gibt nicht sicher mit `field_unknown` und dem Namen des Felds zurück; ein Feld, das da ist, sich aber nicht lesen lässt, ergibt `field_invalid`. Keine Funktion wirft bei einem Datensatz einen Fehler, was seine Felder auch enthalten; ein Schlüssel, ein Konto oder ein Unternehmen, das keine Zeichenkette ist, passt zu nichts.

## Normalisierung

`normalise.py` liest, was Banken liefern:

- **IBAN**: ohne Leerzeichen, in Großbuchstaben, und gültig nur mit richtigen Prüfziffern (Modulo 97). `de17 1234 5678 0000 0000 01` und `DE17123456780000000001` sind dieselbe IBAN.
- **Beträge**: ein endliches `Decimal`, wie es ist, eine ganze Zahl oder eine schlichte Dezimalzeichenkette wie `-12.30`. Ein Float wird abgelehnt, weil er nicht genau ist; nichts wird gerundet. Der Betrag einer Zeile kommt aus `amount` oder aus `deposit` und `withdrawal`; sind beide angegeben, müssen sie übereinstimmen (`amount_conflict`), eine Gutschrift und eine Belastung zugleich oder eine negative ergibt `field_invalid`, und ein Betrag von null ist `amount_zero`.
- **Währungen**: drei Buchstaben, groß geschrieben.
- **Referenzen**: Eine Referenz steht in einem Text, wenn sie dort als ganzes Token oder als Folge ganzer Tokens vorkommt, ohne Rücksicht auf Groß- und Kleinschreibung und auf mehrfache Leerzeichen. Tokens werden durch Leerzeichen und durch `/ , ; : + ( ) [ ] { } < > " ' | * # ! ? = &` getrennt; ein `.` beendet ein Token nur vor einem Leerzeichen oder am Ende des Texts. `-` und `.` innerhalb eines Tokens gehören dazu, so dass `2026-0015` nicht in `RE-2026-0015` steht und `4711` nicht in `4711.50`.
- **Rechnungsnummern**: die Treffer eines eingestellten regulären Ausdrucks, die ganze Tokens sind, ohne Rücksicht auf Groß- und Kleinschreibung.
- **Zeiträume** in einem Text: `MM/YYYY`, `MM.YYYY`, `MM-YYYY` und `YYYY-MM` als Monate, `Qn/YYYY`, `Qn YYYY` und `YYYY-Qn` als Quartale. Monat und Jahr eines vollen Datums wie `15.11.2026` oder `01/11/2026` sind kein Zeitraum.

## Umbuchungen zwischen eigenen Konten

`transfers.py` erkennt Umbuchungen zwischen eigenen Konten eines Unternehmens. Jeder Teil bucht an seinem eigenen Buchungstag über das Geldtransitkonto, so dass die Bücher jedes Kontos seinem Auszug folgen.

**Bank zu Bank** (`pair_own_transfer(row, own_accounts, candidates, window_days)`): Eine Zeile ist ein Teil, wenn ihre Gegen-IBAN die IBAN eines anderen eigenen Kontos desselben Unternehmens ist (`counterparty_is_own_account`). Ihr Gegenstück ist eine Kandidatenzeile:

- auf diesem anderen Konto, desselben Unternehmens, nicht die Zeile selbst;
- in der Gegenrichtung, mit demselben Betrag und derselben Währung;
- höchstens `window_days` Tage entfernt nach Buchungstag, oder nach Wertstellung, wo ein Buchungstag unbekannt ist;
- die, wenn sie überhaupt eine Gegen-IBAN nennt, die IBAN des Kontos der Zeile nennt.

Das Ergebnis ist **sicher** mit `transfer_paired`, wenn genau ein Gegenstück gefunden wird und dessen eigene Suche nur diese Zeile findet; **sicher** mit `transfer_leg_alone`, wenn es keins gibt, denn schon die IBAN zeigt, dass die Zeile ein Teil ist. Es ist nicht sicher mit `several_mirrors` bei zwei oder mehr Gegenstücken, `mirror_ambiguous`, wenn das Gegenstück ein weiteres Gegenstück hat, und `mirror_date_unknown` bei einem Kandidaten, dessen Daten unbekannt sind. Die Paarung ist symmetrisch: Wenn eine Zeile mit ihrem Gegenstück gepaart wird, wird das Gegenstück mit der Zeile gepaart.

**Zahlungsdienst zu Bank** (`pair_service_transfer(row, own_accounts, candidates, settings)`): `ServiceTransferSettings` nennt das eigene Konto des Dienstes, die Ereigniscodes seiner Einzahlungen von der Bank und Auszahlungen an die Bank, die IBANs, die der Dienst auf Bankzeilen zeigt, und das Zeitfenster. Ein Datensatz des Dienstes mit einem dieser Ereigniscodes ist ein Teil (`service_transfer_event`); er wird mit der Bankzeile desselben Unternehmens gepaart, die seine `source_bank_reference` als Referenz oder als ganze Tokens ihres Texts trägt, mit demselben Betrag und derselben Währung in der Gegenrichtung, innerhalb des Zeitfensters. Ohne diese Bankzeile ist er ein Teil allein. Eine Bankzeile ist erst ein Teil, wenn ihr Datensatz des Dienstes gefunden ist: bis dahin ist sie nicht sicher mit `counterpart_missing`, wenn ihre Gegen-IBAN eine ist, die der Dienst zeigt, und sonst nicht zutreffend.

**Buchungen** (`transfer_leg_posting(pairing)`): Eine Belastung bucht `transit` im Soll und `bank` im Haben; eine Gutschrift bucht `bank` im Soll und `transit` im Haben; beide am eigenen Buchungstag des Teils. `open_transit_balance(postings, on=None)` summiert die `transit`-Zeilen je Währung, Soll positiv, aus den Buchungen mit Datum bis einschließlich `on`: ein Saldo ungleich null ist Geld unterwegs zwischen zwei Teilen.

## Zahlung einer offenen Rechnung

`match_invoice_payment(row, invoices, settings)` entscheidet, ob eine Zeile genau eine offene Rechnung ihres Unternehmens bezahlt. `InvoiceSettings` hält einen regulären Ausdruck je Art (`sales_pattern`, `purchase_pattern`); ohne einen ist eine Rechnung dieser Art genannt, wenn ihre ganze Nummer in der Zeile steht. Durchsucht werden `text`, `reference` und `end_to_end_reference`.

Das Ergebnis ist **sicher**, wenn all dies gilt:

- genau eine offene Rechnung ist genannt (`invoice_number_found`), und keine andere Nummer, die zu einem Muster passt;
- der Betrag ist genau der offene Betrag (`amount_equals_outstanding`);
- die Währung ist die der Rechnung;
- die Richtung passt zur Art: Eine Gutschrift bezahlt eine Ausgangsrechnung, eine Belastung eine Eingangsrechnung;
- wenn die Zeile eine Gegen-IBAN nennt und die Partei bekannte IBANs hat, ist sie eine davon (`counterparty_iban_of_party`); ist eins von beiden unbekannt, wird die IBAN nicht geprüft, und das Ergebnis sagt es (`counterparty_iban_not_checked`).

Nicht sicher, nie erzwungen: mehrere Nummern genannt (`several_invoices_named`), weniger als offen (`partial_payment`), mehr (`overpayment`), die falsche Richtung (`direction_does_not_fit`), eine andere Währung (`currency_mismatch`), eine IBAN, die nicht der Partei gehört (`counterparty_iban_not_of_party`), eine Nummer, die keine offene Rechnung nennt (`named_invoice_not_open`), und eine Rechnung, deren offener Betrag nicht positiv ist (`field_invalid`). Jede fehlgeschlagene Prüfung wird genannt. Eine Zeile ohne Nummer, deren Betrag, Währung, Richtung und IBAN zu einer Rechnung passen, ergibt diese Rechnung nur als Kandidaten (`invoice_number_not_found`); eine Zeile, die nichts nennt und zu nichts passt, ist nicht zutreffend (`no_invoice_named`).

## Gebühren und Zinsen

`classify_charge(row, settings)` entscheidet, ob eine Zeile eine Bankgebühr oder ein Zins ist. `ChargeSettings` gehört zu einem eigenen Konto und hält die Geschäftsvorfallcodes und die Wendungen des Texts (ganze Tokens, ohne Rücksicht auf Groß- und Kleinschreibung) jeder Art, den Höchstbetrag einer Gebühr und einer Zinszeile, und wie die eigene Bank des Kontos als Gegenseite erscheint: über IBAN oder Namen.

Das Ergebnis ist **sicher**, wenn Code oder Wendung genau eine Art zeigen (`bank_fee` oder `interest`, mit dem Beleg), die Gegenseite die eigene Bank ist (`counterparty_is_own_bank`), eine Gebühr eine Belastung und ein Zins eine Gutschrift ist, und der Betrag höchstens die Grenze seiner Art erreicht. Eine Zeile, die gar keine Gegenseite nennt, wird nur angenommen, wenn `accept_unknown_counterparty` gesetzt ist; sonst ist sie nicht sicher mit `field_unknown`. Belege für beide Arten ergeben `fee_and_interest`, eine andere Gegenseite `counterparty_not_own_bank`, ein größerer Betrag `amount_above_bound`; Belege für keine Art sind nicht zutreffend (`not_fee_or_interest`).

Eine Gebühr bucht `fee_expense` im Soll und `bank` im Haben; ein Zins bucht `bank` im Soll und `interest_income` im Haben. Keine von beiden trägt Steuer. Eine Zinsbuchung ist immer `proposal_only` (`proposal_only`).

## Zahlungen auf gebuchte Verbindlichkeiten

`match_liability_payment(row, liabilities, payees)` entscheidet, ob eine Belastung gebuchte Verbindlichkeiten bezahlt, etwa Lohnsteuer, Sozialversicherung, eine Umsatzsteuer-Vorauszahlung oder Nettolöhne. Ein `LiabilityPayee` ist eine Behörde, eine Kasse oder ein Mitarbeiter: seine IBANs und Gläubiger-IDs, die Kontorollen der Verbindlichkeiten, für die er bezahlt wird, und bei einem Mitarbeiter die Partei. Die Gegen-IBAN oder die Gläubiger-ID der Zeile findet die Empfänger.

Die Erklärungen einer Zahlung sind jede offene Verbindlichkeit eines Empfängers allein und, je Zeitraum, die Summe aller offenen Verbindlichkeiten des Empfängers in diesem Zeitraum; Verbindlichkeiten verschiedener Zeiträume werden nie zusammengezählt. Das Ergebnis ist **sicher** (`liability_matched`), wenn genau eine Erklärung genau dem Betrag entspricht und, wenn der Text oder eine Referenz einen Zeitraum nennt, ihr Zeitraum einer davon ist (`period_matches_reference`, oder `period_not_in_reference`, wenn keiner genannt ist). Nicht sicher: keine Erklärung mit diesem Betrag (`no_liability_matches_amount`), mehrere (`several_liabilities_match`, etwa zwei offene Monate mit demselben Betrag), oder ein genannter Zeitraum, der zu keiner passt (`period_mismatch`). Eine Gutschrift ist nicht zutreffend (`direction_does_not_fit`), ebenso eine Gegenseite, die kein Empfänger ist (`counterparty_not_a_payee`). Die Buchung bucht jede `liability` mit ihrem Betrag im Soll und `bank` mit der Summe im Haben.

## Sperren

`guards.py` enthält Prädikate, die bestehen müssen, bevor eine Zeile automatisch gebucht werden darf. Jedes ist sicher, wenn es besteht, und nicht sicher, wenn es fehlschlägt oder nicht entscheiden kann:

- `check_stop_list(row, stopped_ibans)`: schlägt mit `counterparty_stopped` fehl bei einer IBAN auf der Sperrliste; eine Zeile ohne Gegen-IBAN besteht mit `counterparty_not_stopped`, weil keine IBAN auf der Liste stehen kann.
- `check_amount_cap(row, cap)`: `amount_within_cap` oder `amount_above_cap`.
- `check_start_date(row, start)`: `date_on_or_after_start` oder `date_before_start`.
- `check_period_open(period_open)`: `period_open` oder `period_closed`, wie die Site es meldet.
- `check_not_allocated(allocated)`: `row_not_allocated` oder `row_already_allocated`, wie die Site es meldet.
- `check_account_currency(row, own_accounts)`: `currency_of_account` oder `currency_mismatch`.

Ein unbekanntes Merkmal, Datum oder eine unbekannte Einstellung schlägt fehl.

## Grundcodes

| Code | Bedeutung |
|---|---|
| `field_unknown` | Ein Feld, das die Entscheidung braucht, ist unbekannt; `field` nennt es. |
| `field_invalid` | Ein Feld ist da, lässt sich aber nicht lesen, etwa eine IBAN mit falschen Prüfziffern oder ein Float-Betrag. |
| `setting_invalid` | Eine Einstellung ist nicht verwendbar; `setting` nennt sie. |
| `amount_known` | Der Betrag einer Zeile wurde gelesen. |
| `amount_conflict` | `amount` und `deposit`/`withdrawal` widersprechen sich. |
| `amount_zero` | Der Betrag ist null. |
| `own_account_unknown` | Das Konto der Zeile ist kein eigenes Konto ihres Unternehmens. |
| `currency_mismatch` | Zwei Währungen, die gleich sein müssen, unterscheiden sich. |
| `direction_does_not_fit` | Gutschrift oder Belastung passt nicht zum Fall. |
| `counterparty_not_own_account` | Die Gegen-IBAN ist kein eigenes Konto des Unternehmens. |
| `counterparty_is_same_account` | Die Gegen-IBAN ist das eigene Konto der Zeile. |
| `several_own_accounts_with_iban` | Mehrere eigene Konten tragen die Gegen-IBAN. |
| `counterparty_is_own_account` | Die Gegen-IBAN ist ein anderes eigenes Konto. |
| `not_a_service_transfer` | Keine Umbuchung des Guthabens eines Zahlungsdienstes. |
| `service_transfer_event` | Der Ereigniscode des Datensatzes zeigt eine Umbuchung des Guthabens des Dienstes. |
| `transfer_paired` | Genau ein anderer Teil wurde gefunden. |
| `transfer_leg_alone` | Die Zeile ist ein Teil; kein anderer Teil wurde gefunden. |
| `counterpart_missing` | Eine Bankzeile, deren Datensatz des Dienstes noch nicht gefunden ist. |
| `several_mirrors` | Mehrere Zeilen passen als anderer Teil. |
| `mirror_ambiguous` | Der andere Teil hat einen weiteren passenden Teil. |
| `mirror_date_unknown` | Eine Zeile könnte der andere Teil sein, aber ihre Daten sind unbekannt. |
| `transfer_leg_posting` | Die Buchung eines Teils über das Geldtransitkonto. |
| `transit_balance` | Der offene Saldo des Geldtransitkontos je Währung. |
| `invoice_number_found` | Die Rechnungsnummern, die die Zeile nennt. |
| `no_invoice_named` | Die Zeile nennt keine offene Rechnung und passt zu keiner. |
| `invoice_number_not_found` | Keine Nummer genannt, aber Rechnungen passen nach Betrag und Partei. |
| `named_invoice_not_open` | Die genannte Nummer ist keine offene Rechnung des Unternehmens. |
| `several_invoices_named` | Mehr als eine Rechnung ist genannt. |
| `amount_equals_outstanding` | Der Betrag ist genau der offene Betrag. |
| `partial_payment` | Der Betrag ist kleiner als der offene Betrag. |
| `overpayment` | Der Betrag ist größer als der offene Betrag. |
| `counterparty_iban_of_party` | Die Gegen-IBAN ist eine IBAN der Partei. |
| `counterparty_iban_not_of_party` | Die Gegen-IBAN ist keine IBAN der Partei. |
| `counterparty_iban_not_checked` | Die IBAN ließ sich nicht prüfen, weil sie oder die IBANs der Partei unbekannt sind. |
| `bank_fee` | Die Zeile ist eine Bankgebühr, nach Code oder Text. |
| `interest` | Die Zeile ist ein Zins, nach Code oder Text. |
| `not_fee_or_interest` | Weder Code noch Text zeigen eine Gebühr oder einen Zins. |
| `fee_and_interest` | Die Belege zeigen sowohl eine Gebühr als auch einen Zins. |
| `counterparty_is_own_bank` | Die Gegenseite ist die eigene Bank des Kontos. |
| `counterparty_not_own_bank` | Die Gegenseite ist nicht die eigene Bank des Kontos. |
| `amount_above_bound` | Der Betrag liegt über der Grenze einer Gebühr oder eines Zinses. |
| `proposal_only` | Die Buchung darf nur vorgeschlagen werden. |
| `counterparty_not_a_payee` | Die Gegenseite ist kein Empfänger einer Verbindlichkeit. |
| `liability_matched` | Genau eine Verbindlichkeit oder die Gruppe eines Zeitraums passt. |
| `no_liability_matches_amount` | Keine Verbindlichkeit passt zum Betrag. |
| `several_liabilities_match` | Mehrere Verbindlichkeiten passen zum Betrag. |
| `period_matches_reference` | Der Zeitraum der Verbindlichkeit steht in der Zeile. |
| `period_not_in_reference` | Die Zeile nennt keinen Zeitraum. |
| `period_mismatch` | Die Zeile nennt einen Zeitraum, der zu keiner Verbindlichkeit dieses Betrags passt. |
| `counterparty_stopped` | Die Gegen-IBAN steht auf der Sperrliste. |
| `counterparty_not_stopped` | Die Gegen-IBAN steht nicht auf der Sperrliste oder ist unbekannt. |
| `amount_within_cap` | Der Betrag erreicht höchstens die Obergrenze. |
| `amount_above_cap` | Der Betrag liegt über der Obergrenze. |
| `date_on_or_after_start` | Der Buchungstag liegt am oder nach dem Startdatum. |
| `date_before_start` | Der Buchungstag liegt vor dem Startdatum. |
| `period_open` | Der Zeitraum ist offen. |
| `period_closed` | Der Zeitraum ist geschlossen. |
| `row_not_allocated` | Von der Zeile ist nichts zugeordnet. |
| `row_already_allocated` | Die Zeile ist schon zugeordnet. |
| `currency_of_account` | Die Währung der Zeile ist die Währung ihres Kontos. |
| `transaction_submitted` | Die Banktransaktion ist gebucht. |
| `transaction_not_submitted` | Die Banktransaktion ist nicht gebucht. |
| `company_of_rule` | Die Zeile, ihr Bankkonto und die Einstellungen gehören zum Unternehmen der Regel. |
| `company_mismatch` | Die Zeile, ihr Bankkonto oder die Einstellungen gehören zu einem anderen Unternehmen als die Regel. |
| `not_reconciled_elsewhere` | Mit der Zeile ist kein Beleg verknüpft, und keiner ist für sie vorgemerkt. |
| `reconciled_elsewhere` | Mit der Zeile ist schon ein Beleg verknüpft, oder einer ist für sie vorgemerkt. |
| `automatic_allowed` | Der Beleg darf automatisch gebucht werden. |
| `voucher_balances` | Der Beleg ist ausgeglichen und hat den Betrag der Zeile. |
| `voucher_unbalanced` | Der Beleg ist nicht ausgeglichen, oder sein Betrag ist nicht der der Zeile. |
| `no_tax_line` | Der Beleg hat keine Zeile auf einem Steuerkonto. |
| `tax_line` | Der Beleg hat eine Zeile auf einem Steuerkonto. |

## Beispiel: Rollen im SKR03

Das Paket nennt Konten nur nach ihrer Rolle und löst sie nicht auf. Für ein Unternehmen mit dem Kontenrahmen SKR03 stünden die Rollen etwa für diese Konten:

| Rolle | Beispielkonto |
|---|---|
| `bank` | 1200 Bank |
| `transit` | 1360 Geldtransit |
| `fee_expense` | 4970 Nebenkosten des Geldverkehrs |
| `interest_income` | 2650 Sonstige Zinsen und ähnliche Erträge |
| `liability` `wage_tax` | 1741 Verbindlichkeiten aus Lohn- und Kirchensteuer |
| `liability` `social_security` | 1742 Verbindlichkeiten im Rahmen der sozialen Sicherheit |
| `liability` `vat_prepayment` | 1780 Umsatzsteuer-Vorauszahlungen |
| `liability` `net_wages` | 1740 Verbindlichkeiten aus Lohn und Gehalt |

Für PayPal als Zahlungsdienst trägt eine Einzahlung von der Bank den Ereigniscode `T0300` und eine Auszahlung an die Bank `T0400` oder `T0403`. Die Codes sind Einstellungen, nicht Teil des Codes, so dass eine Site die einträgt, die ihre Datensätze tragen.
