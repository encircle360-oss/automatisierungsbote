# Accounting pack

[Deutsch](../de/accounting.md)

The accounting pack (`automatisierungsbote/packs/accounting/`) holds the decisions on bank data: whether a row is a transfer between own accounts, pays exactly one open invoice, is a bank fee or interest, or pays a posted liability, and which guards it passes. They are pure functions over plain records: they import no Frappe, read and write nothing, and always return the same result for the same input. The pack does not register them yet, posts nothing and brings no DocType and no custom field.

## Results

Every function returns a `Result` (`results.py`) with one of three statuses:

- **certain** (`certain`): the function has concluded; `value` holds the conclusion.
- **not certain** (`not certain`): something speaks for it, but not enough; `value` is empty and `candidates` may hold what came close. A result that is not certain is never a guess.
- **not applicable** (`not applicable`): the row is not such a case.

A result always carries `reasons`: each a reason code from `Code` with parameters as strings, such as `amount_above_cap` with `amount` and `cap`. A reason carries no free text, so it can be stored, counted and translated. A certain result names the evidence it rests on; a result that is not certain names what failed or is missing.

A posting is data (`Posting`): a date, a currency, a flag `proposal_only` and lines (`PostingLine`) with side (`debit`, `credit`), an exact amount and the account by its **role**: `bank` (with the key of the own account as `qualifier`), `transit`, `fee_expense`, `interest_income` or `liability` (with the account role of the liability as `qualifier` and its `party`). The code names no account of a chart of accounts. Every posting balances.

## Records

The records (`records.py`) hold what a site knows:

- `BankRow`: a row of a bank account or of a payment service: `key`, `account` (the key of the own account), `company`, `booking_date`, `value_date`, the amount as `amount` (signed, a deposit is positive) or as `deposit` and `withdrawal` (unsigned), `currency`, `counterparty_name`, `counterparty_iban`, `text`, `reference`, `end_to_end_reference`, `mandate_reference`, `creditor_id`, `bank_transaction_code`, `source_event_code`, `source_bank_reference` and `related_source_record_id`.
- `OpenInvoice`: `number` (the number the counterparty quotes: the name of a sales invoice, the supplier's number of a purchase invoice), `kind` (`sales` or `purchase`), `company`, `party`, `outstanding`, `currency`, `party_ibans`, `posting_date`, `due_date`.
- `OpenLiability`: `account_role` (such as `wage_tax`), `company`, `amount`, `period` (`YYYY-MM` or `YYYY-Qn`), `party`.
- `OwnAccount`: `key`, `company`, `currency`, `iban`, `account_number`, `ledger_account`.

**Unknown is not absent.** An empty field (`None` or a blank string) means that the value is not known, never that the bank sent none: a transport that does not fill a field looks the same as a bank that has nothing for it. A function that needs a field that is unknown returns not certain with `field_unknown` and the name of the field; a field that is there but cannot be read gives `field_invalid`. No function raises on a record, whatever its fields hold; a key, an account or a company that is not a string matches nothing.

## Normalisation

`normalise.py` reads what banks deliver:

- **IBAN**: blanks removed, upper case, and valid only with correct check digits (modulo 97). `de17 1234 5678 0000 0000 01` and `DE17123456780000000001` are the same IBAN.
- **Amounts**: a finite `Decimal` as it is, an integer, or a plain decimal string such as `-12.30`. A float is refused, because it is not exact; nothing is rounded. A row's amount comes from `amount` or from `deposit` and `withdrawal`; when both are given they must agree (`amount_conflict`), a deposit and a withdrawal at once or a negative one is `field_invalid`, and an amount of zero is `amount_zero`.
- **Currencies**: three letters, upper case.
- **References**: a reference appears in a text when it occurs as a whole token or a run of whole tokens, ignoring case and runs of blanks. Tokens are separated by blanks and by `/ , ; : + ( ) [ ] { } < > " ' | * # ! ? = &`; a `.` ends a token only before a blank or at the end of the text. `-` and `.` inside a token belong to it, so `2026-0015` does not appear in `RE-2026-0015`, and `4711` does not appear in `4711.50`.
- **Invoice numbers**: the matches of a configured regular expression that are whole tokens, ignoring case.
- **Periods** quoted in a text: `MM/YYYY`, `MM.YYYY`, `MM-YYYY` and `YYYY-MM` as months, `Qn/YYYY`, `Qn YYYY` and `YYYY-Qn` as quarters. The month and year of a full date such as `15.11.2026` or `01/11/2026` are no period.

## Own-account transfers

`transfers.py` recognises transfers between own accounts of one company. Each leg posts on its own booking date through the transit account, so the books of each account follow its statement.

**Bank to bank** (`pair_own_transfer(row, own_accounts, candidates, window_days)`): a row is a leg when its counterparty IBAN is the IBAN of another own account of the same company (`counterparty_is_own_account`). Its mirror is a candidate row:

- on that other account, of the same company, not the row itself;
- in the opposite direction, with the same amount and currency;
- at most `window_days` days apart by booking date, or by value date where a booking date is unknown;
- naming, if it names a counterparty IBAN at all, the IBAN of the row's account.

The result is **certain** with `transfer_paired` when exactly one mirror is found and the mirror's own search finds only this row; **certain** with `transfer_leg_alone` when there is none, because the IBAN alone shows that the row is a leg. It is not certain with `several_mirrors` for two or more mirrors, `mirror_ambiguous` when the mirror has another mirror, and `mirror_date_unknown` for a candidate whose dates are unknown. Pairing is symmetric: when a row pairs with its mirror, the mirror pairs with the row.

**Payment service to bank** (`pair_service_transfer(row, own_accounts, candidates, settings)`): `ServiceTransferSettings` names the own account of the service, the event codes of its deposits to and withdrawals from the bank, the IBANs the service shows on bank rows and the window. A record of the service with one of these event codes is a leg (`service_transfer_event`); it pairs with the bank row of the same company that carries the record's `source_bank_reference` as its reference or as whole tokens of its text, with the same amount and currency in the opposite direction, within the window. Without that bank row it is a leg alone. A bank row is a leg only once its service record is found: until then it is not certain with `counterpart_missing` when its counterparty IBAN is one the service shows, and not applicable otherwise.

**Postings** (`transfer_leg_posting(pairing)`): a withdrawal debits `transit` and credits `bank`; a deposit debits `bank` and credits `transit`; both on the leg's own booking date. `open_transit_balance(postings, on=None)` adds up the `transit` lines per currency, debit positive, of the postings dated on or before `on`: a balance other than zero is money in flight between two legs.

## Payment of one open invoice

`match_invoice_payment(row, invoices, settings)` decides whether a row pays exactly one open invoice of its company. `InvoiceSettings` holds a regular expression per kind (`sales_pattern`, `purchase_pattern`); without one, an invoice of that kind is named when its whole number appears in the row. The texts searched are `text`, `reference` and `end_to_end_reference`.

The result is **certain** when all of these hold:

- exactly one open invoice is named (`invoice_number_found`) and no other number matching a pattern is;
- the amount equals the outstanding amount exactly (`amount_equals_outstanding`);
- the currency is the invoice's currency;
- the direction fits the kind: a deposit pays a sales invoice, a withdrawal a purchase invoice;
- when the row names a counterparty IBAN and the party has known IBANs, it is one of them (`counterparty_iban_of_party`); when either is unknown, the IBAN is not checked and the result says so (`counterparty_iban_not_checked`).

Not certain, never a forced match: several numbers named (`several_invoices_named`), less than outstanding (`partial_payment`), more (`overpayment`), the wrong direction (`direction_does_not_fit`), another currency (`currency_mismatch`), an IBAN that is not the party's (`counterparty_iban_not_of_party`), a number that names no open invoice (`named_invoice_not_open`), and an invoice whose outstanding amount is not positive (`field_invalid`). Every failing check is named. A row without a number whose amount, currency, direction and IBAN fit an invoice gives that invoice as a candidate only (`invoice_number_not_found`); a row that names and fits nothing is not applicable (`no_invoice_named`).

## Fees and interest

`classify_charge(row, settings)` decides whether a row is a bank fee or interest. `ChargeSettings` belongs to one own account and holds the bank transaction codes and the phrases of the text (whole tokens, ignoring case) of each kind, the most a fee and an interest row may be, and how the account's own bank appears as the counterparty: by IBAN or by name.

The result is **certain** when the code or a phrase shows exactly one kind (`bank_fee` or `interest`, with the evidence), the counterparty is the own bank (`counterparty_is_own_bank`), a fee is a withdrawal and interest a deposit, and the amount is at most the bound of its kind. A row that names no counterparty at all is accepted only when `accept_unknown_counterparty` is set; otherwise it is not certain with `field_unknown`. Evidence for both kinds gives `fee_and_interest`, another counterparty `counterparty_not_own_bank`, a larger amount `amount_above_bound`; evidence for neither is not applicable (`not_fee_or_interest`).

A fee debits `fee_expense` and credits `bank`; interest debits `bank` and credits `interest_income`. Neither carries tax. An interest posting is always `proposal_only` (`proposal_only`).

## Payments against posted liabilities

`match_liability_payment(row, liabilities, payees)` decides whether a withdrawal pays posted liabilities such as wage tax, social security, a VAT prepayment or net wages. A `LiabilityPayee` is an authority, a fund or an employee: its IBANs and creditor ids, the account roles of the liabilities it is paid for, and, for an employee, the party. The row's counterparty IBAN or creditor id finds the payees.

The explanations of a payment are each open liability of a payee alone and, per period, the sum of all of the payee's open liabilities of that period; liabilities of different periods never add up. The result is **certain** (`liability_matched`) when exactly one explanation equals the amount exactly and, when the text or a reference quotes a period, its period is one of them (`period_matches_reference`, or `period_not_in_reference` when none is quoted). Not certain: no explanation with that amount (`no_liability_matches_amount`), several (`several_liabilities_match`, such as two open months of the same amount), or a quoted period that fits none (`period_mismatch`). A deposit is not applicable (`direction_does_not_fit`), and so is a counterparty that is no payee (`counterparty_not_a_payee`). The posting debits each `liability` with its amount and credits `bank` with the sum.

## Guards

`guards.py` holds predicates that must pass before a row may be posted automatically. Each is certain when it passes and not certain when it fails or cannot tell:

- `check_stop_list(row, stopped_ibans)`: fails with `counterparty_stopped` for an IBAN on the stop list; a row without a counterparty IBAN passes with `counterparty_not_stopped`, because no IBAN can be on the list.
- `check_amount_cap(row, cap)`: `amount_within_cap` or `amount_above_cap`.
- `check_start_date(row, start)`: `date_on_or_after_start` or `date_before_start`.
- `check_period_open(period_open)`: `period_open` or `period_closed`, as the site reports it.
- `check_not_allocated(allocated)`: `row_not_allocated` or `row_already_allocated`, as the site reports it.
- `check_account_currency(row, own_accounts)`: `currency_of_account` or `currency_mismatch`.

An unknown flag, date or setting fails.

## Reason codes

| Code | Meaning |
|---|---|
| `field_unknown` | A field the decision needs is unknown; `field` names it. |
| `field_invalid` | A field is there but cannot be read, such as an IBAN with wrong check digits or a float amount. |
| `setting_invalid` | A setting cannot be used; `setting` names it. |
| `amount_known` | The amount of a row was read. |
| `amount_conflict` | `amount` and `deposit`/`withdrawal` disagree. |
| `amount_zero` | The amount is zero. |
| `own_account_unknown` | The row's account is no own account of its company. |
| `currency_mismatch` | Two currencies that must be the same differ. |
| `direction_does_not_fit` | Deposit or withdrawal does not fit the case. |
| `counterparty_not_own_account` | The counterparty IBAN is no own account of the company. |
| `counterparty_is_same_account` | The counterparty IBAN is the row's own account. |
| `several_own_accounts_with_iban` | Several own accounts carry the counterparty IBAN. |
| `counterparty_is_own_account` | The counterparty IBAN is another own account. |
| `not_a_service_transfer` | No transfer of a payment service's balance. |
| `service_transfer_event` | The record's event code marks a transfer of the service's balance. |
| `transfer_paired` | Exactly one other leg was found. |
| `transfer_leg_alone` | The row is a leg; no other leg was found. |
| `counterpart_missing` | A bank row whose service record is not found yet. |
| `several_mirrors` | Several rows fit as the other leg. |
| `mirror_ambiguous` | The other leg has another fitting leg. |
| `mirror_date_unknown` | A row could be the other leg, but its dates are unknown. |
| `transfer_leg_posting` | The posting of a leg through the transit account. |
| `transit_balance` | The open balance of the transit account per currency. |
| `invoice_number_found` | The invoice numbers named in the row. |
| `no_invoice_named` | The row names and fits no open invoice. |
| `invoice_number_not_found` | No number named, but invoices fit by amount and party. |
| `named_invoice_not_open` | The number named is no open invoice of the company. |
| `several_invoices_named` | More than one invoice is named. |
| `amount_equals_outstanding` | The amount equals the outstanding amount exactly. |
| `partial_payment` | The amount is less than outstanding. |
| `overpayment` | The amount is more than outstanding. |
| `counterparty_iban_of_party` | The counterparty IBAN is an IBAN of the party. |
| `counterparty_iban_not_of_party` | The counterparty IBAN is not an IBAN of the party. |
| `counterparty_iban_not_checked` | The IBAN could not be checked, because it or the party's IBANs are unknown. |
| `bank_fee` | The row is a bank fee, by code or text. |
| `interest` | The row is interest, by code or text. |
| `not_fee_or_interest` | Neither code nor text marks a fee or interest. |
| `fee_and_interest` | The evidence marks both a fee and interest. |
| `counterparty_is_own_bank` | The counterparty is the account's own bank. |
| `counterparty_not_own_bank` | The counterparty is not the account's own bank. |
| `amount_above_bound` | The amount is above the bound of a fee or of interest. |
| `proposal_only` | The posting may only be proposed. |
| `counterparty_not_a_payee` | The counterparty is no payee of a liability. |
| `liability_matched` | Exactly one liability, or one period's set, fits. |
| `no_liability_matches_amount` | No liability fits the amount. |
| `several_liabilities_match` | Several liabilities fit the amount. |
| `period_matches_reference` | The liability's period is quoted in the row. |
| `period_not_in_reference` | The row quotes no period. |
| `period_mismatch` | The row quotes a period that fits no liability of that amount. |
| `counterparty_stopped` | The counterparty IBAN is on the stop list. |
| `counterparty_not_stopped` | The counterparty IBAN is not on the stop list, or unknown. |
| `amount_within_cap` | The amount is at most the cap. |
| `amount_above_cap` | The amount is above the cap. |
| `date_on_or_after_start` | The booking date is on or after the start date. |
| `date_before_start` | The booking date is before the start date. |
| `period_open` | The period is open. |
| `period_closed` | The period is closed. |
| `row_not_allocated` | Nothing of the row is allocated. |
| `row_already_allocated` | The row is already allocated. |
| `currency_of_account` | The row's currency is the currency of its account. |
| `transaction_submitted` | The Bank Transaction is submitted. |
| `transaction_not_submitted` | The Bank Transaction is not submitted. |
| `company_of_rule` | The row, its Bank Account and the settings belong to the company of the rule. |
| `company_mismatch` | The row, its Bank Account or the settings belong to another company than the rule. |
| `not_reconciled_elsewhere` | No voucher is linked to the row and none is reserved for it. |
| `reconciled_elsewhere` | A voucher is already linked to the row or reserved for it. |
| `automatic_allowed` | The voucher may be posted automatically. |
| `voucher_balances` | The voucher balances and has the row's amount. |
| `voucher_unbalanced` | The voucher does not balance, or its amount is not the row's. |
| `no_tax_line` | The voucher has no line on a tax account. |
| `tax_line` | The voucher has a line on a tax account. |

## Example: roles in SKR03

The pack names accounts only by their role and does not resolve them. For a company on the SKR03 chart of accounts, the roles would stand for accounts like these:

| Role | Example account |
|---|---|
| `bank` | 1200 Bank |
| `transit` | 1360 Geldtransit |
| `fee_expense` | 4970 Nebenkosten des Geldverkehrs |
| `interest_income` | 2650 Sonstige Zinsen und ähnliche Erträge |
| `liability` `wage_tax` | 1741 Verbindlichkeiten aus Lohn- und Kirchensteuer |
| `liability` `social_security` | 1742 Verbindlichkeiten im Rahmen der sozialen Sicherheit |
| `liability` `vat_prepayment` | 1780 Umsatzsteuer-Vorauszahlungen |
| `liability` `net_wages` | 1740 Verbindlichkeiten aus Lohn und Gehalt |

For PayPal as a payment service, a deposit from the bank carries the event code `T0300`, and a withdrawal to the bank `T0400` or `T0403`. The codes are settings, not part of the code, so a site lists the ones its records carry.
