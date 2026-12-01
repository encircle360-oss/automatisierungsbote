"""The action `bank.invoice_payment`: the payment of exactly one open invoice the row names, as a Payment Entry, and
the checks it brings: whether the payer is the party of the invoice, and whether the payer is recorded for another
party."""

from collections.abc import Iterable, Mapping

from automatisierungsbote.core.results import CheckResult
from automatisierungsbote.packs.accounting.actions.parts import (
	EQUALS,
	IS_NOT_SET,
	PATTERN,
	SOURCE,
	ActionCheck,
	Built,
	PackAction,
	StarterCondition,
	StarterContent,
	StarterEntry,
	check_result,
	check_unknown,
)
from automatisierungsbote.packs.accounting.invoices import InvoiceSettings, match_invoice_payment
from automatisierungsbote.packs.accounting.normalise import normalise_currency
from automatisierungsbote.packs.accounting.plans import (
	PAYMENT_ENTRY,
	REMARK,
	Context,
	SiteInvoice,
	build_preview,
	ledger,
	remark,
	remark_template,
	remark_values,
)
from automatisierungsbote.packs.accounting.records import InvoiceKind
from automatisierungsbote.packs.accounting.results import Code, Role
from automatisierungsbote.packs.accounting.settings import BankPostingSettings
from automatisierungsbote.packs.accounting.shared import amount_of

INVOICE_PAYMENT = "bank.invoice_payment"
INVOICE_DOCTYPES = {InvoiceKind.SALES: "Sales Invoice", InvoiceKind.PURCHASE: "Purchase Invoice"}
PARTY_TYPES = {InvoiceKind.SALES: "Customer", InvoiceKind.PURCHASE: "Supplier"}
PAYMENT_TYPES = {InvoiceKind.SALES: "Receive", InvoiceKind.PURCHASE: "Pay"}
INVOICE_PAYMENTS = {("Sales Invoice", "Receive"), ("Purchase Invoice", "Pay")}


def build_invoice_payment(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""The payment of exactly one open invoice: a Payment Entry against the invoice, allocated at most its
	outstanding amount, with the row's name as its reference."""

	def decide():
		settings = context.settings
		records = tuple(item.record for item in context.invoices)
		result = match_invoice_payment(
			context.row,
			records,
			InvoiceSettings(settings.sales_invoice_pattern, settings.purchase_invoice_pattern),
		)
		if not result.certain:
			return result, None
		invoice = next(item for item in context.invoices if item.record is result.value)
		return result, lambda rule: invoice_payment_entry(context, parameters, rule, invoice)

	return build_preview(INVOICE_PAYMENT, context, parameters, decide)


def invoice_payment_entry(
	context: Context, parameters: Mapping[str, object], rule: Mapping[str, object], invoice: SiteInvoice
) -> dict[str, object] | None:
	row, record = context.row, invoice.record
	amount = abs(amount_of(row))
	bank_ledger = ledger(context, Role.BANK, row.account)
	text = remark(remark_template(parameters), remark_values(context, rule, row.booking_date, invoice.name))
	if text is None:
		return None
	kind = InvoiceKind(record.kind)
	return {
		"doctype": PAYMENT_ENTRY,
		"payment_type": PAYMENT_TYPES[kind],
		"company": context.settings.company,
		"posting_date": row.booking_date,
		"reference_no": row.key,
		"reference_date": row.booking_date,
		"remarks": text,
		"bank_transaction": row.key,
		"bank_account": row.account,
		"bank_ledger_account": bank_ledger,
		"account_type": context.account_types.get(bank_ledger, ""),
		"party_type": PARTY_TYPES[kind],
		"party": record.party,
		"invoice_doctype": INVOICE_DOCTYPES[kind],
		"invoice": invoice.name,
		"currency": normalise_currency(row.currency),
		"amount": amount,
		"paid_amount": amount,
		"outstanding": record.outstanding,
		"allocated_amount": min(amount, record.outstanding),
	}


IBAN_CODES = (
	Code.COUNTERPARTY_IBAN_OF_PARTY.value,
	Code.COUNTERPARTY_IBAN_NOT_OF_PARTY.value,
	Code.COUNTERPARTY_IBAN_NOT_CHECKED.value,
)


def counterparty_of_party(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the row's counterparty IBAN is an IBAN of the invoice's party; fails when the decision could not
	check it, because the row or the party has no IBAN, or when it is another IBAN. A payer that the books do not
	know is never taken for the party without a person; a person may confirm despite it."""
	name = "bank.counterparty_of_party"
	reasons = preview.get("reasons")
	found = [
		item
		for item in (reasons if isinstance(reasons, list | tuple) else ())
		if isinstance(item, Mapping) and item.get("code") in IBAN_CODES
	]
	if not found:
		return check_unknown(name, "counterparty_iban")
	first = min(found, key=lambda item: IBAN_CODES.index(item["code"]))
	return check_result(name, first["code"] == IBAN_CODES[0], first["code"], first.get("params"))


OTHER_PARTY_FIELD = "counterparty_parties"
"""The key of the preview of an invoice payment that names the parties whose Bank Accounts carry the row's IBAN, each
as `[party type, party]`; the site adds it to the build (`site.Builder`)."""


def with_counterparty_parties(
	preview: Mapping[str, object], parties: Iterable[tuple[str, str]]
) -> dict[str, object]:
	"""The preview of an invoice payment with the parties whose Bank Accounts carry the row's IBAN, each once and in
	order; the preview of another action as it is."""
	if preview.get("action") != INVOICE_PAYMENT:
		return dict(preview)
	return {**preview, OTHER_PARTY_FIELD: [list(item) for item in sorted(set(parties))]}


def _text(value: object) -> bool:
	return isinstance(value, str) and bool(value.strip())


def _parties(value: object) -> list[tuple[str, str]] | None:
	if not isinstance(value, list | tuple):
		return None
	found = []
	for item in value:
		if not isinstance(item, list | tuple) or len(item) != 2 or not all(_text(part) for part in item):
			return None
		found.append((item[0], item[1]))
	return found


def counterparty_not_other_party(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Fails when the row's IBAN is recorded on a Bank Account of another party than the voucher's: the money came
	from or goes to someone the books know as another party, so it is not posted for this one, also not after a
	person confirmed it. An IBAN that no party has, or only the voucher's party, passes."""
	name = "bank.counterparty_not_other_party"
	voucher = preview.get("voucher")
	if (
		not isinstance(voucher, Mapping)
		or not _text(voucher.get("party_type"))
		or not _text(voucher.get("party"))
	):
		return check_unknown(name, "voucher")
	parties = _parties(preview.get(OTHER_PARTY_FIELD))
	if parties is None:
		return check_unknown(name, OTHER_PARTY_FIELD)
	others = [item for item in parties if item != (voucher["party_type"], voucher["party"])]
	if others:
		party_type, party = others[0]
		return check_result(
			name,
			False,
			Code.COUNTERPARTY_IBAN_OF_OTHER_PARTY.value,
			{"party_type": party_type, "party": party},
		)
	return check_result(name, True, Code.COUNTERPARTY_IBAN_OF_NO_OTHER_PARTY.value)


def _invoice(direction: str, field: str):
	def build(settings: BankPostingSettings) -> Built:
		pattern = getattr(settings, field)
		if not pattern:
			return (field,)
		return StarterContent(
			INVOICE_PAYMENT,
			(
				StarterCondition("direction", EQUALS, direction),
				StarterCondition("counterparty_party", IS_NOT_SET, ""),
				StarterCondition("description", PATTERN, pattern),
			),
		)

	return build


def _suggests(
	voucher: Mapping[str, object], settings: BankPostingSettings, others: frozenset[str] | None
) -> bool:
	if voucher.get("doctype") != PAYMENT_ENTRY:
		return False
	kind = (voucher.get("invoice_doctype"), voucher.get("payment_type"))
	return bool(voucher.get("invoice")) and kind in INVOICE_PAYMENTS


ACTION = PackAction(
	INVOICE_PAYMENT,
	build_invoice_payment,
	(REMARK,),
	title="Payment of an invoice",
	summary="The payment of one open invoice: a Payment Entry on the date of the row, received for a sales invoice or "
	"paid for a purchase invoice, between the bank account and the party, allocated to that invoice and reconciled "
	"with the row.",
	checks=(
		ActionCheck(
			"bank.counterparty_of_party", counterparty_of_party, "Counterparty's IBAN belongs to the party"
		),
		ActionCheck(
			"bank.counterparty_not_other_party",
			counterparty_not_other_party,
			"Counterparty's IBAN belongs to no other party",
		),
	),
	starter=(
		StarterEntry(
			"sales_invoice",
			"Payment of one sales invoice",
			f"Payment of {{invoice}}, {SOURCE}",
			_invoice("deposit", "sales_invoice_pattern"),
		),
		StarterEntry(
			"purchase_invoice",
			"Payment of one purchase invoice",
			f"Payment of {{invoice}}, {SOURCE}",
			_invoice("withdrawal", "purchase_invoice_pattern"),
		),
	),
	suggests=_suggests,
)
