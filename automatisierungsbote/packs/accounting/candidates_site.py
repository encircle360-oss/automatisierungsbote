"""The candidates of a bank row on an ERPNext site: what `candidates` lists, read from the database.

Frappe is imported inside the functions, so that the pack can be imported without it. The facts are provided only
for a row that still waits for a person and a company that allows model steps, because reading the open invoices,
the parties and the earlier bookings costs more than the facts of the row itself. Everything is read as the session
user and nothing is written.

The tests of this module run on a bench (`tests/test_accounting_candidates_site.py`)."""

from collections.abc import Iterable, Mapping
from decimal import Decimal

from automatisierungsbote.packs.accounting import candidates, choice_classes, history, reading, site
from automatisierungsbote.packs.accounting.candidates import (
	EarlierRow,
	InvoiceRecord,
	PartyRecord,
	Proposal,
)
from automatisierungsbote.packs.accounting.plans import JOURNAL_ENTRY, PAYMENT_ENTRY
from automatisierungsbote.packs.accounting.records import BankRow, InvoiceKind

SETTINGS = "Automation Company Settings"
INVOICES = {
	InvoiceKind.PURCHASE: ("Purchase Invoice", "supplier", "supplier_name"),
	InvoiceKind.SALES: ("Sales Invoice", "customer", "customer_name"),
}
PARTIES = (("Supplier", "supplier_name"), ("Customer", "customer_name"))
PARTY_TYPES = tuple(party_type for party_type, _field in PARTIES)
LIMIT = 5000
"""The most open invoices of a kind and the most parties of a type that are read, the latest invoices first."""
EARLIER = history.Thresholds(min_history=1, window=20, max_age_days=3660)
"""How far back the earlier rows of the counterparty are read: the latest twenty of the last ten years."""
OPENING = "Yes"


def _model_steps_allowed(company: str) -> bool:
	import frappe

	return bool(frappe.db.get_value(SETTINGS, company, "model_steps_allowed"))


def _waits(values: Mapping[str, object]) -> bool:
	unallocated = reading.site_amount(values.get("unallocated_amount"))
	return values.get("docstatus") == 1 and unallocated is not None and unallocated > 0


def _amount(value: object) -> Decimal:
	return reading.site_amount(value) or Decimal(0)


def _open_invoices(company: str, kind: InvoiceKind) -> list[InvoiceRecord]:
	"""The submitted invoices of a kind with an amount outstanding, no credit notes; an opening invoice carries the
	first line of its text."""
	import frappe

	doctype, party_field, name_field = INVOICES[kind]
	fields = [
		"name",
		party_field,
		name_field,
		"posting_date",
		"due_date",
		"grand_total",
		"outstanding_amount",
		"currency",
		"is_opening",
	]
	if kind is InvoiceKind.PURCHASE:
		fields += ["bill_no", "bill_date"]
	rows = frappe.get_all(
		doctype,
		filters={"docstatus": 1, "company": company, "outstanding_amount": [">", 0], "is_return": 0},
		fields=fields,
		order_by="posting_date desc, name",
		limit=LIMIT,
	)
	opening = [row.name for row in rows if row.is_opening == OPENING]
	texts: dict[str, str] = {}
	if opening:
		for item in frappe.get_all(
			f"{doctype} Item",
			filters={"parenttype": doctype, "parent": ["in", opening]},
			fields=["parent", "description"],
			order_by="parent, idx",
		):
			texts.setdefault(item.parent, " ".join(str(item.description or "").split()))
	purchase = kind is InvoiceKind.PURCHASE
	return [
		InvoiceRecord(
			document=row.name,
			kind=kind,
			number=(row.bill_no if purchase else row.name) or row.name,
			party=row[party_field],
			party_name=row[name_field] or row[party_field],
			invoice_date=reading.site_date((row.bill_date if purchase else None) or row.posting_date),
			due_date=reading.site_date(row.due_date),
			gross=_amount(row.grand_total),
			outstanding=_amount(row.outstanding_amount),
			currency=row.currency or "",
			text=texts.get(row.name, ""),
		)
		for row in rows
	]


def _paid(company: str, invoices: Iterable[InvoiceRecord]) -> frozenset[str]:
	"""The keys of the invoices that are settled and that an open invoice names as its original: the numbers of the
	text of the open opening invoices, looked up by the number of a sales invoice and by the number or the name of a
	purchase invoice."""
	import frappe

	originals = sorted({invoice.original_number for invoice in invoices if invoice.original_number})
	found: set[str] = set()
	if not originals:
		return frozenset()
	for kind, (doctype, _party, _name) in INVOICES.items():
		purchase = kind is InvoiceKind.PURCHASE
		rows = frappe.get_all(
			doctype,
			filters={"docstatus": 1, "company": company, "outstanding_amount": ["<=", 0], "is_return": 0},
			or_filters=[["name", "in", originals], *([["bill_no", "in", originals]] if purchase else [])],
			fields=["name", *(["bill_no"] if purchase else [])],
		)
		found |= {candidates.key(str(value)) for row in rows for value in row.values() if value}
	return frozenset(found)


def _parties() -> list[PartyRecord]:
	import frappe

	found = []
	for party_type, name_field in PARTIES:
		rows = frappe.get_all(
			party_type, filters={"disabled": 0}, fields=["name", name_field], order_by="name", limit=LIMIT
		)
		found += [PartyRecord(party_type, row.name, row[name_field] or row.name) for row in rows]
	return found


def _quoted(doctype: str, name: str) -> str:
	"""The number a party quotes for an invoice: the supplier's number of a purchase invoice, else its name."""
	import frappe

	if doctype == "Purchase Invoice":
		return frappe.db.get_value(doctype, name, "bill_no") or name
	return name


def _settled(vouchers: Iterable[tuple[str, str]]) -> tuple[str, ...]:
	"""The numbers of the invoices the vouchers of an earlier row settled: the references of a Payment Entry and of
	the lines of a Journal Entry."""
	import frappe

	invoice_types = [doctype for doctype, _party, _name in INVOICES.values()]
	found: dict[str, None] = {}
	for doctype, name in vouchers:
		if doctype == PAYMENT_ENTRY:
			rows = frappe.get_all(
				"Payment Entry Reference",
				filters={"parent": name, "parenttype": doctype, "reference_doctype": ["in", invoice_types]},
				fields=["reference_doctype as invoice_doctype", "reference_name as invoice"],
				order_by="idx",
			)
		elif doctype == JOURNAL_ENTRY:
			rows = frappe.get_all(
				"Journal Entry Account",
				filters={"parent": name, "parenttype": doctype, "reference_type": ["in", invoice_types]},
				fields=["reference_type as invoice_doctype", "reference_name as invoice"],
				order_by="idx",
			)
		else:
			rows = []
		found |= dict.fromkeys(_quoted(row.invoice_doctype, row.invoice) for row in rows if row.invoice)
	return tuple(found)


def _earlier(values: Mapping[str, object], row: BankRow) -> list[EarlierRow]:
	"""The earlier rows of the row's counterparty that are reconciled, with their amounts and the invoices they
	settled."""
	import frappe

	key = history.history_key(values)
	bookings = site.earlier_bookings(values, row, key, EARLIER) if key is not None else ()
	amounts = {
		item.name: _amount(item.deposit) or _amount(item.withdrawal)
		for item in frappe.get_all(
			site.BANK_TRANSACTION,
			filters={"name": ["in", [booking.bank_transaction for booking in bookings]]},
			fields=["name", "deposit", "withdrawal"],
		)
	}
	return [
		EarlierRow(
			booking.bank_transaction,
			booking.booking_date,
			amounts.get(booking.bank_transaction, Decimal(0)),
			booking.shape,
			_settled(booking.vouchers),
		)
		for booking in bookings
	]


def load(name: str, proposal: Proposal | None = None) -> list[dict[str, object]] | None:
	"""The candidates of a Bank Transaction, numbered; None for a row that waits for nobody, of a company that does
	not allow model steps, or without a company. `proposal` is what the rules proposed for the row, where the
	caller has it."""
	values = site.transaction_values(name)
	company = values.get("company")
	if not isinstance(company, str) or not company or not _waits(values):
		return None
	if not _model_steps_allowed(company):
		return None
	settings = site.load_settings(company)
	row = reading.bank_row(values, service_account=settings.service_bank_account if settings else None)
	deposit = row.deposit is not None and row.deposit > 0
	invoices = _open_invoices(company, InvoiceKind.SALES if deposit else InvoiceKind.PURCHASE)
	identifier = reading.counterparty_identifier(values)
	account_parties = (
		[
			(party_type, party)
			for party_type, party in reading.counted_parties(
				identifier, site.party_accounts(identifier), company
			)
			if party_type in PARTY_TYPES
		]
		if identifier is not None
		else []
	)
	return candidates.build(
		row,
		invoices=invoices,
		parties=_parties(),
		earlier=_earlier(values, row),
		account_parties=account_parties,
		paid=_paid(company, invoices),
		proposal=proposal,
	)


def _account_kinds(name: str, found: list[dict[str, object]]) -> str:
	"""What the company calls the accounts the candidates post to and the accounts of its settings, as the JSON text of
	the fact `candidate_account_kinds` (`choice_classes.account_kinds`)."""
	values = site.transaction_values(name)
	settings = site.load_settings(values.get("company"))
	accounts = {
		str(entry["shape"]["account"])  # type: ignore[index]
		for entry in found
		if isinstance(entry.get("shape"), dict) and entry["shape"].get("kind") == history.ACCOUNT  # type: ignore[union-attr]
	}
	if settings is not None:
		accounts |= {item.account for item in settings.liability_accounts}
		accounts |= {settings.transit_account} - {None}
	return choice_classes.kinds_text(
		choice_classes.account_kinds(settings, site.account_infos(accounts))  # type: ignore[arg-type]
	)


def _facts(name: str, found: list[dict[str, object]] | None) -> dict[str, object]:
	if found is None:
		return {}
	return {**candidates.facts(found), choice_classes.ACCOUNT_KINDS_FACT: _account_kinds(name, found)}


def provide(document) -> dict[str, object]:
	"""The candidate facts of a Bank Transaction; none for a row that waits for nobody or a company that does not
	allow model steps, which leaves them unknown."""
	return _facts(document.name, load(document.name))


def provide_with_proposal(document, proposed) -> dict[str, object]:
	"""The candidate facts of a Bank Transaction with the proposal the rules left for it among the candidates."""
	found = load(document.name, candidates.proposal_of(proposed.rule.key, proposed.preview))
	return _facts(document.name, found)
