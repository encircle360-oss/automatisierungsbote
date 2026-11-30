"""The action `bank.party_payment`: the payment to or from the party whose Bank Account carries the counterparty's
account in the master data, as a Payment Entry allocated to the open invoices the allocation of `parties` finds, or
on account; the checks it brings; and the starter rules for suppliers, customers and suppliers that share an
account."""

from collections.abc import Mapping
from datetime import timedelta
from decimal import Decimal

from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.core.results import CheckResult
from automatisierungsbote.packs.accounting.actions.parts import (
	EQUALS,
	GREATER_THAN,
	IS_SET,
	NOT_ONE_OF,
	SOURCE,
	ActionCheck,
	PackAction,
	StarterCondition,
	StarterContent,
	StarterEntry,
	check_result,
	check_unknown,
)
from automatisierungsbote.packs.accounting.invoices import InvoiceSettings
from automatisierungsbote.packs.accounting.normalise import (
	normalise_amount,
	normalise_currency,
	normalise_date,
)
from automatisierungsbote.packs.accounting.parties import (
	CUSTOMER_LAST_MONTH_PHRASES,
	CUSTOMER_PERIOD_PHRASES,
	DEFAULT_INVOICE_AFTER_PAYMENT,
	DEFAULT_PERIOD_PHRASES,
	Allocation,
	PaymentWindow,
	allocate_party_payment,
)
from automatisierungsbote.packs.accounting.plans import (
	PAYMENT_ENTRY,
	REMARK,
	Context,
	build_preview,
	ledger,
	remark,
	remark_template,
	remark_values,
)
from automatisierungsbote.packs.accounting.reading import LIABILITY_PAYEE, OWN_ACCOUNT, PAYMENT_SERVICE
from automatisierungsbote.packs.accounting.records import InvoiceKind
from automatisierungsbote.packs.accounting.results import Code, Reason, Role, not_certain, reason
from automatisierungsbote.packs.accounting.settings import BankPostingSettings
from automatisierungsbote.packs.accounting.shared import amount_of

PARTY_PAYMENT = "bank.party_payment"
INVOICE_DOCTYPES = {InvoiceKind.SALES: "Sales Invoice", InvoiceKind.PURCHASE: "Purchase Invoice"}
PARTY_TYPES = ("Customer", "Supplier")
MAX_DAYS = 3660
"""The most days a window of the payment may span; a larger number is taken for a mistake."""
SHARED_PAYMENT_AFTER_INVOICE = 31
"""How many days after its invoice a payment to suppliers that share an account may come in the starter rule: a
manager reviews it before the release."""

PARAMETERS = (
	Parameter(
		"allow_on_account",
		ParameterType.CHECK,
		"Allow Payment on Account",
		"A payment of one party that no open invoice fits is posted on account, without an invoice. Without it, such "
		"a payment waits for its invoice: it is proposed, and the sweep looks at the row again.",
	),
	Parameter(
		"max_days_invoice_after_payment",
		ParameterType.NUMBER,
		"Days an Invoice May Follow Its Payment",
		f"How many days after the payment an invoice it pays may be dated; empty, {DEFAULT_INVOICE_AFTER_PAYMENT}.",
	),
	Parameter(
		"period_phrases",
		ParameterType.LINES,
		"Phrases of the Current Month",
		"Phrases that stand for the month of the row's date, one per line, each matched as whole words, whatever the "
		"case. They tell apart open invoices of the same amount, as of a monthly fee; empty, a few common English "
		"and German phrases.",
	),
	Parameter(
		"last_month_phrases",
		ParameterType.LINES,
		"Phrases of the Last Month",
		"Phrases that stand for the month before the row's date, one per line, each matched as whole words, whatever "
		"the case. Where the text names no period by number or name, they tell apart open invoices of the same "
		"amount; when no such invoice is of that month, none is taken by the month of the row. Empty, none.",
	),
	Parameter(
		"max_days_payment_after_invoice",
		ParameterType.NUMBER,
		"Days a Payment May Follow Its Invoice",
		"How many days after its invoice's date a payment may come at most; empty, without a limit.",
	),
	REMARK,
)


def _days(parameters: Mapping[str, object], key: str, default: int | None) -> int | Reason | None:
	value = parameters.get(key)
	if value is None:
		return default
	number = None if isinstance(value, bool) else normalise_amount(value)
	if number is None or number != number.to_integral_value() or not 0 <= number <= MAX_DAYS:
		return reason(Code.SETTING_INVALID, setting=key)
	return int(number)


def _phrases(value: object, default: tuple[str, ...] = DEFAULT_PERIOD_PHRASES) -> tuple[str, ...]:
	if not isinstance(value, list | tuple):
		return default
	return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())


def payment_window(parameters: Mapping[str, object]) -> PaymentWindow | Reason:
	"""The window of the invoice dates the parameters of a rule give, or the reason of a parameter that is not
	valid."""
	after = _days(parameters, "max_days_invoice_after_payment", DEFAULT_INVOICE_AFTER_PAYMENT)
	if isinstance(after, Reason):
		return after
	before = _days(parameters, "max_days_payment_after_invoice", None)
	if isinstance(before, Reason):
		return before
	return PaymentWindow(after, before)  # type: ignore[arg-type]


def build_party_payment(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""The payment to or from the party of the counterparty's account: a Payment Entry between the bank account and
	the party, allocated to the invoices the allocation finds, or on account, with the row's name as its reference.
	A payment to one of several parties that share the account, and one whose invoice only the month of the row's
	date tells apart from others of the same amount, is only ever proposed."""
	window = payment_window(parameters)

	def decide():
		if isinstance(window, Reason):
			return not_certain(window), None
		settings = context.settings
		result = allocate_party_payment(
			context.row,
			context.parties,
			tuple(item.record for item in context.invoices),
			InvoiceSettings(settings.sales_invoice_pattern, settings.purchase_invoice_pattern),
			window,
			on_account=parameters.get("allow_on_account") is True,
			period_phrases=_phrases(parameters.get("period_phrases")),
			last_month_phrases=_phrases(parameters.get("last_month_phrases"), ()),
		)
		if not result.certain:
			return result, None
		return result, lambda rule: _payment_entry(context, parameters, rule, result.value)

	preview = build_preview(PARTY_PAYMENT, context, parameters, decide)
	names = {party.name for party in context.parties}
	voucher = preview.get("voucher")
	by_date = isinstance(voucher, Mapping) and any(
		item["code"] == Code.INVOICE_OF_BOOKING_MONTH.value
		for item in preview["reasons"]  # type: ignore[union-attr]
	)
	return preview | {
		"proposal_only": len(names) > 1 or by_date,
		"parties": [
			{
				"party_type": party.party_type,
				"party": party.name,
				"disabled": party.disabled,
				"frozen": party.frozen,
				"payments_on_hold": party.payments_on_hold,
			}
			for party in sorted(context.parties, key=lambda item: (item.party_type, item.name))
		],
		"window": None
		if isinstance(window, Reason)
		else {
			"invoice_after_payment": window.invoice_after_payment,
			"payment_after_invoice": window.payment_after_invoice,
		},
	}


def _payment_entry(
	context: Context, parameters: Mapping[str, object], rule: Mapping[str, object], allocation: Allocation
) -> dict[str, object] | None:
	row = context.row
	signed = amount_of(row)
	amount = abs(signed)  # type: ignore[arg-type]
	by_record = {id(item.record): item.name for item in context.invoices}
	references = [
		{
			"invoice_doctype": INVOICE_DOCTYPES[InvoiceKind(invoice.kind)],
			"invoice": by_record[id(invoice)],
			"allocated_amount": allocated,
			"outstanding": invoice.outstanding,
			"posting_date": invoice.posting_date,
		}
		for invoice, allocated in allocation.invoices
	]
	invoices = ", ".join(item["invoice"] for item in references) or None  # type: ignore[misc]
	bank_ledger = ledger(context, Role.BANK, row.account)
	text = remark(remark_template(parameters), remark_values(context, rule, row.booking_date, invoices))
	if text is None:
		return None
	allocated = sum((item["allocated_amount"] for item in references), Decimal(0))  # type: ignore[misc]
	return {
		"doctype": PAYMENT_ENTRY,
		"payment_type": "Pay" if signed < 0 else "Receive",  # type: ignore[operator]
		"company": context.settings.company,
		"posting_date": row.booking_date,
		"reference_no": row.key,
		"reference_date": row.booking_date,
		"remarks": text,
		"bank_transaction": row.key,
		"bank_account": row.account,
		"bank_ledger_account": bank_ledger,
		"account_type": context.account_types.get(bank_ledger, ""),
		"party_type": allocation.party_type,
		"party": allocation.party,
		"currency": normalise_currency(row.currency),
		"amount": amount,
		"paid_amount": amount,
		"references": references,
		"unallocated_amount": amount - allocated,
	}


def _voucher(preview: Mapping[str, object]) -> Mapping[str, object] | None:
	voucher = preview.get("voucher")
	return voucher if isinstance(voucher, Mapping) else None


def _parties(preview: Mapping[str, object]) -> list[Mapping[str, object]]:
	found = preview.get("parties")
	if not isinstance(found, list | tuple):
		return []
	return [item for item in found if isinstance(item, Mapping)]


def party_active(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the party paid is one of the parties of the counterparty's account and is neither disabled nor
	frozen, and, for a supplier, its payments are not on hold."""
	name = "bank.party_active"
	voucher = _voucher(preview)
	if voucher is None:
		return check_unknown(name, "voucher")
	party = voucher.get("party")
	found = next(
		(
			item
			for item in _parties(preview)
			if (item.get("party_type"), item.get("party")) == (voucher.get("party_type"), party)
		),
		None,
	)
	if found is None:
		return check_result(name, False, Code.PARTY_NOT_OF_MASTER_DATA.value, {"party": party})
	for key, code in (
		("disabled", Code.PARTY_DISABLED),
		("frozen", Code.PARTY_FROZEN),
		("payments_on_hold", Code.PARTY_ON_HOLD),
	):
		if found.get(key) is not False:
			return check_result(name, False, code.value, {"party": party})
	return check_result(name, True, Code.PARTY_ACTIVE.value, {"party": party})


def with_counterparty(preview: Mapping[str, object], facts: Mapping[str, object]) -> dict[str, object]:
	"""The preview with the party facts of the row it was built for, so that `party_of_master_data` reads them from
	the preview alone, as `execute` checks it; a count that is no whole number is left out."""
	count = facts.get("counterparty_party_count")
	whole = (
		int(count)
		if isinstance(count, int | Decimal) and not isinstance(count, bool) and count == int(count)
		else None
	)
	return {**preview, "counterparty": {"party": facts.get("counterparty_party"), "count": whole}}


def party_of_master_data(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the parties the preview was built for are the parties the facts of the row named from the master
	data (`with_counterparty`): as many, and the same one where there is one. The site reads the master data once
	more before it posts."""
	name = "bank.party_of_master_data"
	counterparty = preview.get("counterparty")
	count = counterparty.get("count") if isinstance(counterparty, Mapping) else None
	if not isinstance(count, int) or isinstance(count, bool):
		return check_unknown(name, "counterparty_party_count")
	names = {item.get("party") for item in _parties(preview)}
	same = len(names) == count and count > 0
	if same and count == 1:
		same = names == {counterparty.get("party")}  # type: ignore[union-attr]
	code = Code.PARTY_OF_MASTER_DATA if same else Code.PARTY_NOT_OF_MASTER_DATA
	return check_result(name, same, code.value, {"count": len(names)})


def invoice_window(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when every invoice the voucher pays is dated within the window of the payment that the rule gives."""
	name = "bank.invoice_window"
	voucher, window = _voucher(preview), preview.get("window")
	if voucher is None or not isinstance(window, Mapping):
		return check_unknown(name, "voucher")
	day = normalise_date(voucher.get("posting_date"))
	references = voucher.get("references")
	if day is None or not isinstance(references, list | tuple):
		return check_unknown(name, "references")
	after, before = window.get("invoice_after_payment"), window.get("payment_after_invoice")
	for item in references:
		invoice_date = normalise_date(item.get("posting_date")) if isinstance(item, Mapping) else None
		number = item.get("invoice") if isinstance(item, Mapping) else None
		inside = (
			invoice_date is not None
			and isinstance(after, int)
			and invoice_date <= day + timedelta(days=after)
			and (before is None or (isinstance(before, int) and invoice_date >= day - timedelta(days=before)))
		)
		if not inside:
			return check_result(
				name, False, Code.INVOICE_OUTSIDE_WINDOW.value, {"number": number, "date": invoice_date}
			)
	return check_result(name, True, Code.INVOICES_WITHIN_WINDOW.value, {"count": len(references)})


RULES_OF_THEIR_OWN = "\n".join((OWN_ACCOUNT, PAYMENT_SERVICE, LIABILITY_PAYEE))
"""What the company knows the counterparties as whose rows the rules of the transfers, the payment service, the
liabilities and the tax office take, also where the master data record them as a party."""


def _starter(directions: tuple[str, ...], party_type: str, shared: bool, **extra: object):
	"""A starter rule with one group of conditions per direction: the party type of the counterparty, either
	exactly one party or several that share the account, and a counterparty that no rule of its own takes, as the
	company knows it at the time of the row (`counterparty_known_as`)."""

	def build(settings: BankPostingSettings) -> StarterContent:
		conditions = []
		for group, direction in enumerate(directions, start=1):
			conditions += [
				StarterCondition("direction", EQUALS, direction, group),
				StarterCondition("counterparty_party_type", EQUALS, party_type, group),
				StarterCondition("counterparty_party_count", GREATER_THAN, "1", group)
				if shared
				else StarterCondition("counterparty_party", IS_SET, "", group),
				StarterCondition("counterparty_known_as", NOT_ONE_OF, RULES_OF_THEIR_OWN, group),
			]
		parameters = (
			{"max_days_payment_after_invoice": SHARED_PAYMENT_AFTER_INVOICE}
			if shared
			else {"max_days_invoice_after_payment": DEFAULT_INVOICE_AFTER_PAYMENT}
		)
		return StarterContent(PARTY_PAYMENT, tuple(conditions), parameters | extra)

	return build


def _suggests(
	voucher: Mapping[str, object], settings: BankPostingSettings, others: frozenset[str] | None
) -> bool:
	return (
		voucher.get("doctype") == PAYMENT_ENTRY
		and voucher.get("party_type") in PARTY_TYPES
		and bool(voucher.get("party"))
		and voucher.get("party") == voucher.get("counterparty_party")
	)


ACTION = PackAction(
	PARTY_PAYMENT,
	build_party_payment,
	PARAMETERS,
	title="Payment to the party of the counterparty",
	summary="The payment to or from the supplier or customer whose Bank Account carries the counterparty's account: a "
	"Payment Entry on the date of the row between the bank account and the party, allocated to the open invoices the "
	"row names or to the one invoice of its amount, or on account where the rule allows it, and reconciled with the "
	"row.",
	checks=(
		ActionCheck("bank.party_active", party_active, "Party enabled and not on hold"),
		ActionCheck(
			"bank.party_of_master_data", party_of_master_data, "Party of the counterparty in the master data"
		),
		ActionCheck("bank.invoice_window", invoice_window, "Invoices within the window of the payment"),
	),
	starter=(
		StarterEntry(
			"supplier_payment",
			"Payment to a supplier of the counterparty's account",
			f"Supplier payment, {SOURCE}",
			_starter(("withdrawal", "deposit"), "Supplier", shared=False),
		),
		StarterEntry(
			"customer_payment",
			"Payment from a customer of the counterparty's account",
			f"Customer payment, {SOURCE}",
			_starter(
				("deposit",),
				"Customer",
				shared=False,
				period_phrases=list(CUSTOMER_PERIOD_PHRASES),
				last_month_phrases=list(CUSTOMER_LAST_MONTH_PHRASES),
			),
		),
		StarterEntry(
			"shared_supplier_payment",
			"Payment to one of the suppliers sharing an account, proposed only",
			f"Supplier payment, {SOURCE}",
			_starter(("withdrawal",), "Supplier", shared=True),
		),
	),
	suggests=_suggests,
)
