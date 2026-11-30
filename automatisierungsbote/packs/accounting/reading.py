"""Reading what ERPNext stores into the records of the pack, without Frappe: the values come as a mapping of field
names, as the database returns them, and a field the site does not have is missing from the mapping.

The transport of the bank data may add structured fields to Bank Transaction (`STRUCTURED_FIELDS`); each is read
only where the site has it, and a missing field or an empty value is unknown. For the rows of a payment service the
event code is the stock field `transaction_type`, and as long as the structured field for the bank reference is
missing or empty, the reference is read from the line `Bank reference: <value>` that the transport writes into the
description. Likewise the end-to-end reference, the mandate reference and the creditor id are read from the SEPA tags
of the description where their fields are missing or empty, as on the rows delivered before the bank sent them.

The party of the counterparty comes from the Bank Accounts of the site's parties that the site has looked up for the
row's IBAN or account number (`counterparty_identifier`); which of them count is decided here (`party_facts`)."""

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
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

IBAN_IDENTIFIER, ACCOUNT_NUMBER_IDENTIFIER = "iban", "account_number"
PARTY_TYPES = ("Customer", "Supplier", "Employee")
"""The party types whose Bank Accounts name the party of a counterparty."""
ACTIVE_EMPLOYEE = "Active"

FROM_FIELD, FROM_DESCRIPTION = "field", "description"
SEPA_TAGS: Mapping[str, str] = {
	"end_to_end_reference": "EREF",
	"mandate_reference": "MREF",
	"creditor_id": "CRED",
}
"""The tag of each SEPA identifier in a description, by the name of its fact."""
# The tags of the German SEPA purpose text; a value ends before the next of them.
NEXT_TAGS = (
	"EREF",
	"KREF",
	"MREF",
	"CRED",
	"DEBT",
	"DBET",
	"COAM",
	"OAMT",
	"SVWZ",
	"ABWA",
	"ABWE",
	"IBAN",
	"BIC",
)
NEXT_TAG = re.compile(rf"\s+(?:{'|'.join(NEXT_TAGS)})(?:\+|:)")
# The characters SEPA allows in a reference, without the blank and without `+`, which would glue two tags together.
SEPA_REFERENCE = re.compile(r"[A-Za-z0-9/?:().,'-]{1,35}")
CREDITOR_ID = re.compile(r"[A-Z]{2}[0-9]{2}[A-Z0-9]{3}[A-Z0-9]{1,28}")
NOT_PROVIDED = "NOTPROVIDED"

SOURCES = ((FROM_FIELD, "Structured field"), (FROM_DESCRIPTION, "Description"))

OWN_ACCOUNT, PAYMENT_SERVICE, LIABILITY_PAYEE, OTHER = (
	"own_account",
	"payment_service",
	"liability_payee",
	"other",
)
KNOWN_AS = (
	(OWN_ACCOUNT, "Own Bank Account"),
	(PAYMENT_SERVICE, "Payment service"),
	(LIABILITY_PAYEE, "Payee of liabilities"),
	(OTHER, "Another counterparty"),
)
"""What the company knows a counterparty as, in this order: an own Bank Account, the payment service of its
settings, a payee of the liabilities of its settings, or another counterparty."""


@dataclass(frozen=True)
class NamedCounterparties:
	"""The counterparties the settings of a company name for rules of their own: the IBANs from which the payment
	service collects and pays out, and the IBANs and creditor ids of the payees of the liabilities."""

	service_ibans: tuple[str, ...] = ()
	payee_ibans: tuple[str, ...] = ()
	payee_creditor_ids: tuple[str, ...] = ()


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
	*(
		Fact(f"{key}_source", FactType.CODE, label, choices=SOURCES)
		for key, label in (
			("end_to_end_reference", "Source of the end-to-end reference"),
			("mandate_reference", "Source of the mandate reference"),
			("creditor_id", "Source of the creditor id"),
		)
	),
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
	Fact("direct_debit_return", FactType.BOOLEAN, "Returned direct debit"),
	Fact("service_bank_reference", FactType.CODE, "Bank reference of the payment service"),
	Fact("service_related_record", FactType.CODE, "Related record of the payment service"),
	Fact("counterparty_is_own_account", FactType.BOOLEAN, "Counterparty is an own account"),
	Fact("counterparty_stopped", FactType.BOOLEAN, "Counterparty is on the stop list"),
	Fact("counterparty_party", FactType.CODE, "Party of the counterparty"),
	Fact(
		"counterparty_party_type",
		FactType.CODE,
		"Party type of the counterparty",
		choices=tuple((party_type, party_type) for party_type in PARTY_TYPES),
	),
	Fact("counterparty_party_count", FactType.NUMBER, "Parties with the counterparty's account"),
	Fact("counterparty_known_as", FactType.CODE, "Counterparty known as", choices=KNOWN_AS),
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


def creditor_id_is_valid(value: object) -> bool:
	"""Whether a SEPA creditor id has its form and right check digits: the check digits are computed, as for an IBAN,
	over the national identifier and the country code, without the business code (ISO 7064, modulo 97)."""
	if not isinstance(value, str):
		return False
	identifier = value.upper()
	if not CREDITOR_ID.fullmatch(identifier):
		return False
	digits = "".join(str(int(character, 36)) for character in identifier[7:] + identifier[:4])
	return int(digits) % 97 == 1


def _well_formed(tag: str, value: str) -> bool:
	return creditor_id_is_valid(value) if tag == "CRED" else SEPA_REFERENCE.fullmatch(value) is not None


def sepa_identifier(tag: str, description: object) -> str | None:
	"""The value of a SEPA tag in a description: `TAG+value` or `TAG: value`, the tag a whole token in upper case
	and the value one token that ends the text or is followed by the next tag. A value that is malformed (a creditor
	id with wrong check digits, a token followed by anything but a tag, as when a line break splits it), two
	different values, or `NOTPROVIDED` give nothing."""
	if not isinstance(description, str):
		return None
	found = set()
	for match in re.finditer(rf"(?<!\S){tag}(?:\+|: *)(\S*)", description):
		value, rest = match.group(1), description[match.end() :]
		if not _well_formed(tag, value) or (rest.strip() and not NEXT_TAG.match(rest)):
			return None
		found.add(value)
	if len(found) != 1:
		return None
	value = found.pop()
	return None if value.upper() == NOT_PROVIDED else value


def counterparty_identifier(values: Mapping[str, object]) -> tuple[str, str] | None:
	"""What identifies the counterparty's account in the master data: the IBAN, normalised, or, for a row without an
	IBAN, the account number, as `normalise_identifier` gives it. None for a row with neither, and for a row whose
	IBAN cannot be read, because its account number then does not stand for the account the row names."""
	iban = values.get("bank_party_iban")
	if not is_unknown(iban):
		normalised = normalise_iban(iban)
		return None if normalised is None else (IBAN_IDENTIFIER, normalised)
	number = normalise_identifier(values.get("bank_party_account_number"))
	return None if number is None else (ACCOUNT_NUMBER_IDENTIFIER, number)


def iban_forms(iban: str) -> tuple[str, ...]:
	"""The forms in which ERPNext's forms store a normalised IBAN: as one word and in groups of four, in upper and in
	lower case."""
	grouped = " ".join(iban[start : start + 4] for start in range(0, len(iban), 4))
	return tuple(dict.fromkeys((iban, grouped, iban.lower(), grouped.lower())))


def lookup_values(identifier: tuple[str, str]) -> tuple[str, tuple[str, ...]]:
	"""The field of Bank Account and the values the site looks the identifier up by. The look-up only narrows the
	Bank Accounts down by an index; `party_facts` compares what it finds normalised."""
	kind, value = identifier
	if kind == IBAN_IDENTIFIER:
		return "iban", iban_forms(value)
	return "bank_account_no", tuple(dict.fromkeys((value, value.lower())))


def _carries(account: Mapping[str, object], identifier: tuple[str, str]) -> bool:
	kind, value = identifier
	if kind == IBAN_IDENTIFIER:
		return normalise_iban(account.get("iban")) == value
	return is_unknown(account.get("iban")) and normalise_identifier(account.get("bank_account_no")) == value


def _counts(account: Mapping[str, object], company: str) -> bool:
	"""Whether a party's Bank Account names its party for a row of the company: an enabled Bank Account that is no
	company account and belongs to no other company, of an enabled Customer or Supplier, which, if it is internal,
	is allowed to transact with the company, or of an active Employee of the company."""
	party_type = account.get("party_type")
	if party_type not in PARTY_TYPES or _text(account.get("party")) is None or not company:
		return False
	if account.get("is_company_account") or account.get("disabled") or account.get("party_found") is not True:
		return False
	if not is_unknown(account.get("company")) and account.get("company") != company:
		return False
	if party_type == "Employee":
		return account.get("party_status") == ACTIVE_EMPLOYEE and account.get("party_company") == company
	if account.get("party_disabled"):
		return False
	return not account.get("party_internal") or company in (account.get("party_companies") or ())


def counted_parties(
	identifier: tuple[str, str], accounts: Iterable[Mapping[str, object]], company: str
) -> tuple[tuple[str, str], ...]:
	"""The distinct parties, as party type and name, whose Bank Accounts carry the identifier and count for a row of
	the company, sorted."""
	return tuple(
		sorted(
			{
				(str(account["party_type"]), str(_text(account["party"])))
				for account in accounts
				if _carries(account, identifier) and _counts(account, company)
			}
		)
	)


def party_facts(
	identifier: tuple[str, str] | None, accounts: Iterable[Mapping[str, object]], company: str
) -> dict[str, object]:
	"""The party facts of a row from the Bank Accounts of parties: none without an identifier, so they are unknown;
	otherwise the number of distinct parties whose Bank Account carries the identifier, the party when there is
	exactly one, and the party type when all of them have the same; empty (`None`) where there is no such value."""
	if identifier is None:
		return {}
	parties = set(counted_parties(identifier, accounts, company))
	types = {party_type for party_type, _party in parties}
	return {
		"counterparty_party": next(iter(parties))[1] if len(parties) == 1 else None,
		"counterparty_party_type": types.pop() if len(types) == 1 else None,
		"counterparty_party_count": len(parties),
	}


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
	party_accounts: Iterable[Mapping[str, object]] | None = None,
	named: NamedCounterparties | None = None,
) -> dict[str, object]:
	"""The facts of a Bank Transaction. A fact whose field is empty or cannot be read is left out, so it is unknown;
	without a stop list (`None`, for a company without settings) whether the counterparty is stopped is unknown.

	An end-to-end reference, mandate reference or creditor id whose field is missing or empty is read from the tags
	of the description, and the fact `<name>_source` says where each known one came from. The party facts follow
	`party_facts` from the Bank Accounts the site looked up for the row (`party_accounts`); without them the party
	is unknown. What the company knows the counterparty as follows `known_as` with the counterparties its settings
	name (`named`); without them, for a company without settings, it is unknown.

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
	found["direct_debit_return"] = reads_as_return(found["transaction_type"], found["description"])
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
	for key, tag in SEPA_TAGS.items():
		if found[key] is not None:
			found[f"{key}_source"] = FROM_FIELD
		elif (in_text := sepa_identifier(tag, values.get("description"))) is not None:
			found |= {key: in_text, f"{key}_source": FROM_DESCRIPTION}
	known = {key: value for key, value in found.items() if value is not None and value != ""}
	if party_accounts is not None:
		known |= party_facts(counterparty_identifier(values), party_accounts, row.company)
	if service_account is not None and row.account and row.account != service_account:
		known |= dict.fromkeys(SERVICE_FACTS)
	if named is not None:
		kind = known_as(
			iban,
			known.get("creditor_id"),
			named,
			own=found.get("counterparty_is_own_account") is True,
			identified=counterparty_identifier(values) is not None,
		)
		if kind is not None:
			known["counterparty_known_as"] = kind
	return known


def known_as(
	iban: str | None, creditor_id: object, named: NamedCounterparties, *, own: bool, identified: bool
) -> str | None:
	"""What the company knows a counterparty as: an own Bank Account, the payment service by the IBAN, a payee of
	the liabilities by the IBAN or the creditor id, or another counterparty where the row names the counterparty's
	account (`identified`) and it is none of them; None, unknown, where the row names neither."""
	if own:
		return OWN_ACCOUNT
	if iban is not None and iban in {normalise_iban(item) for item in named.service_ibans}:
		return PAYMENT_SERVICE
	creditor = normalise_identifier(creditor_id)
	if (iban is not None and iban in {normalise_iban(item) for item in named.payee_ibans}) or (
		creditor is not None and creditor in {normalise_identifier(item) for item in named.payee_creditor_ids}
	):
		return LIABILITY_PAYEE
	return OTHER if identified else None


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


def ledger_until(entries: Iterable[Mapping[str, object]], until: date) -> list[dict[str, object]] | None:
	"""The general ledger entries of one account up to a day, with each cancelled voucher taken out exactly: the entries
	of one voucher and party that lie on more than one day are a voucher and the reversal of its cancellation, which
	ERPNext's immutable ledger posts on the day of the cancellation, and they are added up into one entry on the
	voucher's first day, or into none when they cancel out. So a reversal never counts as a posting of a later period,
	and a payment that was undone is no longer paid, whenever the undo happened. The entries of a voucher on one day
	stay as they are, and what lies after `until` by its first day is left out. Each entry keeps its party and party
	type; `None` when an entry cannot be read."""
	groups: dict[object, list[tuple[date, Decimal, Decimal, Mapping[str, object]]]] = {}
	for index, entry in enumerate(entries):
		day = site_date(entry.get("posting_date"))
		credit, debit = site_amount(entry.get("credit") or 0), site_amount(entry.get("debit") or 0)
		if day is None or credit is None or debit is None:
			return None
		voucher = (_text(entry.get("voucher_type")), _text(entry.get("voucher_no")))
		key = (*voucher, _text(entry.get("party"))) if voucher[1] else index
		groups.setdefault(key, []).append((day, credit, debit, entry))
	found = []
	for lines in groups.values():
		first = min(line[0] for line in lines)
		if first > until:
			continue
		if len({line[0] for line in lines}) == 1:
			found += [_ledger_entry(day, credit, debit, entry) for day, credit, debit, entry in lines]
			continue
		net = sum((line[1] - line[2] for line in lines), Decimal(0))
		if net:
			found.append(_ledger_entry(first, max(net, Decimal(0)), max(-net, Decimal(0)), lines[0][3]))
	return sorted(found, key=lambda item: item["posting_date"])  # type: ignore[arg-type,return-value]


RETURN_PATTERN = "retoure|rücklast|ruecklast|rückbelast|rueckbelast|returned direct debit"
"""What the transaction type or the description of a returned direct debit contains, ignoring case."""


def reads_as_return(transaction_type: object, description: object) -> bool | None:
	"""Whether a row reads as a returned direct debit by its transaction type or its description; None when it has
	neither."""
	texts = [value for value in (transaction_type, description) if isinstance(value, str) and value.strip()]
	if not texts:
		return None
	return any(re.search(RETURN_PATTERN, value, re.IGNORECASE) for value in texts)


OPENING = "Yes"
"""How ERPNext marks a General Ledger Entry of an opening voucher (`is_opening`)."""


def _ledger_entry(
	day: date, credit: Decimal, debit: Decimal, entry: Mapping[str, object]
) -> dict[str, object]:
	found: dict[str, object] = {
		"posting_date": day,
		"credit": credit,
		"debit": debit,
		"party": _text(entry.get("party")),
		"party_type": _text(entry.get("party_type")),
	}
	if entry.get("is_opening") == OPENING or entry.get("opening") is True:
		found["opening"] = True
	return found


def open_liabilities(
	entries: Iterable[Mapping[str, object]], role: str, company: str, granularity: str
) -> tuple[OpenLiability, ...] | None:
	"""The open liabilities of one liability account from its general ledger entries: per party, the credits of each
	period, reduced by all debits of that party, oldest period first. An entry of an opening voucher carries into the
	books what was open before their first day, so it counts for the period of the day before its date: an opening
	entry on 1 January is the December before it, or the fourth quarter. `None` when an entry cannot be read."""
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
		if entry.get("opening") is True:
			day -= timedelta(days=1)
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
