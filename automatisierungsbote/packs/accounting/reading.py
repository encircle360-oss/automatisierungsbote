"""Reading what ERPNext stores into the records of the pack, without Frappe: the values come as a mapping of field
names, as the database returns them, and a field the site does not have is missing from the mapping.

The transport of the bank data may add structured fields to Bank Transaction (`STRUCTURED_FIELDS`); each is read
only where the site has it, and a missing field or an empty value is unknown. For the rows of a payment service the
event code is the stock field `transaction_type`, and as long as the structured field for the bank reference is
missing or empty, the reference is read from the line `Bank reference: <value>` that the transport writes into the
description."""

import math
from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.registry import Fact, FactType
from automatisierungsbote.packs.accounting.normalise import (
	is_unknown,
	normalise_amount,
	normalise_currency,
	normalise_iban,
	normalise_identifier,
	normalise_text,
)
from automatisierungsbote.packs.accounting.records import (
	BankRow,
	InvoiceKind,
	OpenInvoice,
	OpenLiability,
	OwnAccount,
)

STRUCTURED_FIELDS: Mapping[str, str] = {
	"end_to_end_reference": "bankbote_end_to_end_id",
	"mandate_reference": "bankbote_mandate_reference",
	"creditor_id": "bankbote_creditor_id",
	"bank_transaction_code": "bankbote_transaction_code",
	"bank_transaction_code_addition": "bankbote_transaction_code_addition",
	"purpose_code": "bankbote_purpose_code",
	"source_bank_reference": "bankbote_paypal_bank_reference_id",
	"related_source_record_id": "bankbote_paypal_reference_id",
}
"""What each structured field of the transport means, by the name the pack gives it."""

STOCK_FIELDS = (
	"name",
	"docstatus",
	"status",
	"date",
	"bank_account",
	"company",
	"currency",
	"deposit",
	"withdrawal",
	"allocated_amount",
	"unallocated_amount",
	"description",
	"reference_number",
	"transaction_type",
	"bank_party_name",
	"bank_party_iban",
	"bank_party_account_number",
)
"""The fields of Bank Transaction that ERPNext 16 always has and the pack reads."""

SERVICE_FACTS = ("service_event_code", "service_fee_row", "service_bank_reference", "service_related_record")
"""The facts that only a record of the payment service has."""
BANK_REFERENCE_LABEL = "Bank reference: "
FEE_SUFFIX = "-fee"
GRANULARITIES = ("month", "quarter")

FACTS = (
	Fact("bank_transaction", FactType.CODE, "Bank Transaction", document_type="Bank Transaction"),
	Fact("bank_account", FactType.TEXT, "Bank Account", document_type="Bank Account"),
	Fact("company", FactType.TEXT, "Company", document_type="Company"),
	Fact(
		"direction",
		FactType.CODE,
		"Direction (deposit or withdrawal)",
		choices=(("deposit", "Deposit"), ("withdrawal", "Withdrawal")),
	),
	Fact("amount", FactType.NUMBER, "Amount"),
	Fact("currency", FactType.CODE, "Currency", document_type="Currency"),
	Fact("booking_date", FactType.DATE, "Booking date"),
	Fact("counterparty_name", FactType.TEXT, "Counterparty name"),
	Fact("counterparty_iban", FactType.CODE, "Counterparty IBAN", observed=True),
	Fact("counterparty_account_number", FactType.CODE, "Counterparty account number", observed=True),
	Fact("reference", FactType.TEXT, "Reference"),
	Fact("description", FactType.TEXT, "Description"),
	Fact("transaction_type", FactType.CODE, "Transaction type", observed=True, plain=True),
	Fact("end_to_end_reference", FactType.CODE, "End-to-end reference"),
	Fact("mandate_reference", FactType.CODE, "Mandate reference", observed=True, plain=True),
	Fact("creditor_id", FactType.CODE, "Creditor id", observed=True, plain=True),
	Fact("bank_transaction_code", FactType.CODE, "Bank transaction code", observed=True, plain=True),
	Fact(
		"bank_transaction_code_addition",
		FactType.CODE,
		"Addition to the bank transaction code",
		observed=True,
		plain=True,
	),
	Fact("purpose_code", FactType.CODE, "Purpose code", observed=True, plain=True),
	Fact("service_event_code", FactType.CODE, "Event code of the payment service", observed=True, plain=True),
	Fact("service_fee_row", FactType.BOOLEAN, "Fee row of the payment service"),
	Fact("service_bank_reference", FactType.CODE, "Bank reference of the payment service"),
	Fact("service_related_record", FactType.CODE, "Related record of the payment service"),
	Fact("counterparty_is_own_account", FactType.BOOLEAN, "Counterparty is an own account"),
	Fact("counterparty_stopped", FactType.BOOLEAN, "Counterparty is on the stop list"),
)
"""The facts of a Bank Transaction that a rule may test; a form offers the two directions as a choice, links the
facts that name a document and offers the values of the observed facts from the company's rows: the counterparty's
IBAN and account number masked, because they identify an account; the creditor id, the mandate reference and the
codes of the bank and of the payment service in full, because a person recognises them only in full and none of them
identifies an account. A reference that changes from row to row is not offered."""


def structured_fields(site_fields: Iterable[str]) -> dict[str, str]:
	"""The structured fields the site has, by the name the pack gives them."""
	present = set(site_fields)
	return {key: field for key, field in STRUCTURED_FIELDS.items() if field in present}


def site_amount(value: object) -> Decimal | None:
	"""An amount as the site returns it, exactly: Frappe gives the fields of type Currency as floats, and the shortest
	text of such a float is the decimal the database holds."""
	if isinstance(value, float):
		return normalise_amount(repr(value)) if math.isfinite(value) else None
	if isinstance(value, Decimal) and not value.is_finite():
		return None
	return normalise_amount(value)


def site_date(value: object) -> date | None:
	"""A date as the site returns it: a date, or its ISO text."""
	if isinstance(value, date):
		return value
	if isinstance(value, str):
		try:
			return date.fromisoformat(value.strip())
		except ValueError:
			return None
	return None


def _text(value: object) -> str | None:
	return None if is_unknown(value) or not isinstance(value, str) else value.strip()


def bank_reference_in_description(description: object) -> str | None:
	"""The bank reference of a payment service record from the line `Bank reference: <value>` of its description:
	the label exactly, at the start of a line. Two lines with different values are no reference."""
	if not isinstance(description, str):
		return None
	found = {
		line.removeprefix(BANK_REFERENCE_LABEL).strip()
		for line in description.splitlines()
		if line.startswith(BANK_REFERENCE_LABEL)
	} - {""}
	return found.pop() if len(found) == 1 else None


def bank_row(values: Mapping[str, object], *, service_account: str | None) -> BankRow:
	"""The row of a Bank Transaction. The event code and the bank reference of a payment service are read only for
	the rows of the service's Bank Account."""
	structured = {key: _text(values.get(field)) for key, field in STRUCTURED_FIELDS.items()}
	account = _text(values.get("bank_account"))
	is_service = account is not None and account == service_account
	bank_reference = structured["source_bank_reference"]
	if is_service and bank_reference is None:
		bank_reference = bank_reference_in_description(values.get("description"))
	return BankRow(
		key=_text(values.get("name")) or "",
		account=account or "",
		company=_text(values.get("company")) or "",
		booking_date=site_date(values.get("date")),
		deposit=site_amount(values.get("deposit")),
		withdrawal=site_amount(values.get("withdrawal")),
		currency=_text(values.get("currency")),
		counterparty_name=_text(values.get("bank_party_name")),
		counterparty_iban=_text(values.get("bank_party_iban")),
		text=_text(values.get("description")),
		reference=_text(values.get("reference_number")),
		end_to_end_reference=structured["end_to_end_reference"],
		mandate_reference=structured["mandate_reference"],
		creditor_id=structured["creditor_id"],
		bank_transaction_code=structured["bank_transaction_code"],
		source_event_code=_text(values.get("transaction_type")) if is_service else None,
		source_bank_reference=bank_reference if is_service else None,
		related_source_record_id=structured["related_source_record_id"] if is_service else None,
	)


def facts(
	values: Mapping[str, object],
	*,
	service_account: str | None,
	own_ibans: Iterable[str],
	stopped_ibans: Iterable[str] | None,
) -> dict[str, object]:
	"""The facts of a Bank Transaction. A fact whose field is empty or cannot be read is left out, so it is unknown;
	without a stop list (`None`, for a company without settings) whether the counterparty is stopped is unknown.

	The facts of a payment service (`SERVICE_FACTS`) are passed as known to be empty (`None`) for a row on another
	Bank Account than the one the settings name for the service: such a row is no record of the service, so it has
	no event code, fee row, bank reference or related record of it. Without a service account in the settings, or
	for a row whose Bank Account is not known, they stay unknown. No other fact is ever passed as empty, because an
	empty field may be one the transport has not filled."""
	row = bank_row(values, service_account=service_account)
	found: dict[str, object] = {
		"bank_transaction": row.key,
		"bank_account": row.account,
		"company": row.company,
		"booking_date": row.booking_date,
		"currency": normalise_currency(row.currency),
		"counterparty_name": normalise_text(row.counterparty_name),
		"counterparty_account_number": normalise_identifier(values.get("bank_party_account_number")),
		"reference": normalise_text(row.reference),
		"description": normalise_text(row.text),
		"transaction_type": _text(values.get("transaction_type")),
		"end_to_end_reference": row.end_to_end_reference,
		"mandate_reference": row.mandate_reference,
		"creditor_id": row.creditor_id,
		"bank_transaction_code": row.bank_transaction_code,
		"bank_transaction_code_addition": _text(
			values.get(STRUCTURED_FIELDS["bank_transaction_code_addition"])
		),
		"purpose_code": _text(values.get(STRUCTURED_FIELDS["purpose_code"])),
		"service_event_code": row.source_event_code,
		"service_bank_reference": row.source_bank_reference,
		"service_related_record": row.related_source_record_id,
	}
	if row.source_event_code is not None:
		found["service_fee_row"] = row.source_event_code.lower().endswith(FEE_SUFFIX)
	deposit, withdrawal = row.deposit or Decimal(0), row.withdrawal or Decimal(0)
	if row.deposit is not None and row.withdrawal is not None and bool(deposit) != bool(withdrawal):
		found["direction"] = "deposit" if deposit else "withdrawal"
		found["amount"] = deposit or withdrawal
	iban = normalise_iban(row.counterparty_iban)
	if iban is not None:
		found["counterparty_iban"] = iban
		found["counterparty_is_own_account"] = iban in {normalise_iban(item) for item in own_ibans}
		if stopped_ibans is not None:
			found["counterparty_stopped"] = iban in {normalise_iban(item) for item in stopped_ibans}
	known = {key: value for key, value in found.items() if value is not None and value != ""}
	if service_account is not None and row.account and row.account != service_account:
		known |= dict.fromkeys(SERVICE_FACTS)
	return known


def own_account(values: Mapping[str, object]) -> OwnAccount:
	"""A company Bank Account with the currency of its ledger account. A payment service account has an account
	number instead of an IBAN."""
	return OwnAccount(
		key=_text(values.get("name")) or "",
		company=_text(values.get("company")) or "",
		currency=_text(values.get("account_currency")) or "",
		iban=normalise_iban(values.get("iban")),
		account_number=_text(values.get("bank_account_no")),
		ledger_account=_text(values.get("account")),
	)


def open_invoice(
	values: Mapping[str, object], kind: InvoiceKind, party_ibans: tuple[str, ...]
) -> OpenInvoice:
	"""An open Sales or Purchase Invoice: a sales invoice is quoted by its name, a purchase invoice by the supplier's
	number."""
	sales = kind is InvoiceKind.SALES
	return OpenInvoice(
		number=_text(values.get("name" if sales else "bill_no")) or "",
		kind=kind,
		company=_text(values.get("company")) or "",
		party=_text(values.get("customer" if sales else "supplier")) or "",
		outstanding=site_amount(values.get("outstanding_amount")) or Decimal(0),
		currency=_text(values.get("currency")) or "",
		party_ibans=party_ibans,
		posting_date=site_date(values.get("posting_date")),
		due_date=site_date(values.get("due_date")),
	)


def _period(day: date, granularity: str) -> str:
	if granularity == "month":
		return f"{day.year}-{day.month:02d}"
	return f"{day.year}-Q{(day.month - 1) // 3 + 1}"


def open_liabilities(
	entries: Iterable[Mapping[str, object]], role: str, company: str, granularity: str
) -> tuple[OpenLiability, ...] | None:
	"""The open liabilities of one liability account from its general ledger entries: per party, the credits of each
	period, reduced by all debits of that party, oldest period first. `None` when an entry cannot be read."""
	if granularity not in GRANULARITIES:
		return None
	credits: dict[tuple[str, str], Decimal] = {}
	debits: dict[str, Decimal] = {}
	for entry in entries:
		day = site_date(entry.get("posting_date"))
		credit, debit = site_amount(entry.get("credit") or 0), site_amount(entry.get("debit") or 0)
		if day is None or credit is None or debit is None:
			return None
		party = _text(entry.get("party")) or ""
		key = (party, _period(day, granularity))
		credits[key] = credits.get(key, Decimal(0)) + credit
		debits[party] = debits.get(party, Decimal(0)) + debit
	found = []
	for party, period in sorted(credits):
		amount = credits[(party, period)]
		paid = min(amount, debits[party])
		debits[party] -= paid
		if amount - paid > 0:
			found.append(OpenLiability(role, company, amount - paid, period, party or None))
	return tuple(found)
