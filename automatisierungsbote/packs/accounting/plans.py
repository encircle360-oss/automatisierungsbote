"""The previews of the actions of the accounting pack: what a decision on a row would post, as data.

`build_*` reads nothing and writes nothing: the adapter of the site gathers the `Context` of a row (the row, the
state of the row on the site, the settings, the own accounts, the candidate rows, the open invoices and liabilities)
and the build turns it into the preview. The preview holds the decision of the pack with its reasons, the voucher
the action would create with every account resolved, and the results of the guards, which the checks of the pack
read. A voucher is only there when the decision is certain and every account is known.

The rule the action runs for is passed in the parameters under `rule`, with its key, version and company; the
engine adds it. `remark` is an optional template of the voucher's remark, with the placeholders of `PLACEHOLDERS`."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.packs.accounting.charges import ChargeKind, ChargeSettings, classify_charge
from automatisierungsbote.packs.accounting.guards import (
	check_account_currency,
	check_amount_cap,
	check_not_allocated,
	check_period_open,
	check_start_date,
	check_stop_list,
)
from automatisierungsbote.packs.accounting.invoices import InvoiceSettings, match_invoice_payment
from automatisierungsbote.packs.accounting.liabilities import match_liability_payment
from automatisierungsbote.packs.accounting.normalise import normalise_amount, normalise_currency, same
from automatisierungsbote.packs.accounting.records import (
	BankRow,
	InvoiceKind,
	OpenInvoice,
	OpenLiability,
	OwnAccount,
)
from automatisierungsbote.packs.accounting.results import (
	Code,
	Posting,
	Result,
	Role,
	Side,
	Status,
	certain,
	not_certain,
	reason,
)
from automatisierungsbote.packs.accounting.settings import BankPostingSettings
from automatisierungsbote.packs.accounting.shared import amount_of
from automatisierungsbote.packs.accounting.transfers import (
	ServiceTransferSettings,
	TransferPairing,
	pair_own_transfer,
	pair_service_transfer,
	transfer_leg_posting,
)

TRANSFER_LEG = "bank.transfer_leg"
INVOICE_PAYMENT = "bank.invoice_payment"
FEE = "bank.fee"
INTEREST = "bank.interest"
LIABILITY_PAYMENT = "bank.liability_payment"
ACTIONS = (TRANSFER_LEG, INVOICE_PAYMENT, FEE, INTEREST, LIABILITY_PAYMENT)

DEFAULT_REMARK = "Automatisierungsbote {rule_key} v{rule_version}, Bank Transaction {bank_transaction}"
PLACEHOLDERS = frozenset(
	{"rule_key", "rule_version", "bank_transaction", "posting_date", "amount", "currency", "invoice"}
)
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
MAX_REMARK = 500

REMARK = Parameter(
	"remark",
	ParameterType.TEXT,
	"Remark of the Voucher",
	"A template of the remark of the voucher with the placeholders below; empty, the default remark is written.",
	tuple(sorted(PLACEHOLDERS)),
)
CHARGE_PARAMETERS = (
	Parameter(
		"codes",
		ParameterType.LINES,
		"Bank Transaction Codes",
		"The bank transaction codes that mark a row of this kind, one per line.",
	),
	Parameter(
		"phrases",
		ParameterType.LINES,
		"Phrases of the Text",
		"The words that mark a row of this kind in its text, one per line; each matches as whole words, "
		"whatever the case.",
	),
	Parameter(
		"other_phrases",
		ParameterType.LINES,
		"Phrases of the Other Kind",
		"The words that mark a row of the other kind in its text, interest for a fee and a fee for interest, one per "
		"line; a row that names both kinds is left to a person.",
	),
	Parameter(
		"max_amount",
		ParameterType.NUMBER,
		"Largest Amount",
		"The most a row of this kind may be, in the currency of the row; without it no row is certain.",
	),
	Parameter(
		"accept_unknown_counterparty",
		ParameterType.CHECK,
		"Accept a Row Without a Counterparty",
		"A row that names no counterparty is taken as a row of the account's own bank.",
	),
	REMARK,
)
PARAMETERS: Mapping[str, tuple[Parameter, ...]] = {
	TRANSFER_LEG: (REMARK,),
	INVOICE_PAYMENT: (REMARK,),
	FEE: CHARGE_PARAMETERS,
	INTEREST: CHARGE_PARAMETERS,
	LIABILITY_PAYMENT: (REMARK,),
}
"""The parameters each action reads from its rule, as the form of a rule edits them."""

JOURNAL_ENTRY = "Journal Entry"
PAYMENT_ENTRY = "Payment Entry"
INVOICE_DOCTYPES = {InvoiceKind.SALES: "Sales Invoice", InvoiceKind.PURCHASE: "Purchase Invoice"}
PARTY_TYPES = {InvoiceKind.SALES: "Customer", InvoiceKind.PURCHASE: "Supplier"}
PAYMENT_TYPES = {InvoiceKind.SALES: "Receive", InvoiceKind.PURCHASE: "Pay"}


@dataclass(frozen=True)
class SiteState:
	"""What the site knows of a row beyond its fields: whether it is submitted, the company of its Bank Account,
	whether its posting period is open, its unallocated amount, how many vouchers are linked to it and whether
	another app has reserved a voucher for it (`None` where the site has no such field)."""

	submitted: bool
	bank_account_company: str | None
	period_open: bool | None
	unallocated: Decimal | None
	linked_vouchers: int
	reserved_voucher: bool | None = None


@dataclass(frozen=True)
class SiteInvoice:
	"""An open invoice with the name of its document."""

	record: OpenInvoice
	name: str


@dataclass(frozen=True)
class Context:
	row: BankRow
	site: SiteState
	settings: BankPostingSettings
	own_accounts: tuple[OwnAccount, ...]
	candidates: tuple[BankRow, ...] = ()
	invoices: tuple[SiteInvoice, ...] = ()
	liabilities: tuple[OpenLiability, ...] = ()
	party_types: Mapping[tuple[str, str], str] = field(default_factory=dict)
	account_types: Mapping[str, str] = field(default_factory=dict)
	root_types: Mapping[str, str] = field(default_factory=dict)


def _reasons(result: Result) -> list[dict[str, object]]:
	return [{"code": item.code.value, "params": dict(item.params)} for item in result.reasons]


def _rule(parameters: Mapping[str, object]) -> Mapping[str, object] | None:
	rule = parameters.get("rule")
	if (
		not isinstance(rule, Mapping)
		or not is_name(rule.get("key"))
		or not isinstance(rule.get("version"), int)
		or isinstance(rule.get("version"), bool)
		or rule["version"] < 1
		or not isinstance(rule.get("company"), str)
		or not rule["company"]
	):
		return None
	return rule


def remark(template: object, values: Mapping[str, object]) -> str | None:
	"""The remark of a voucher from its template: each `{name}` is replaced by its value. A name that is not a
	placeholder, a brace that is not part of one, or a remark longer than `MAX_REMARK` is no remark."""
	if not isinstance(template, str) or not template.strip():
		return None
	names = PLACEHOLDER.findall(template)
	if any(name not in PLACEHOLDERS for name in names):
		return None
	if "{" in PLACEHOLDER.sub("", template) or "}" in PLACEHOLDER.sub("", template):
		return None
	text = PLACEHOLDER.sub(lambda match: _plain(values.get(match[1])), template).strip()
	return text if len(text) <= MAX_REMARK else None


def _plain(value: object) -> str:
	if isinstance(value, date):
		return value.isoformat()
	return "" if value is None else str(value)


def _guard(result: Result) -> dict[str, object]:
	first = result.reasons[0]
	return {"passed": result.certain, "code": first.code.value, "params": dict(first.params)}


def _flag(passed: bool, yes: Code, no: Code, **params: object) -> dict[str, object]:
	return _guard(certain(True, reason(yes, **params)) if passed else not_certain(reason(no, **params)))


def guard_results(context: Context, rule: Mapping[str, object] | None) -> dict[str, dict[str, object]]:
	"""The results of the guards on the row, by the name of the check that reports them."""
	row, site, settings = context.row, context.site, context.settings
	amount = amount_of(row)
	allocated = None
	if site.unallocated is not None and isinstance(amount, Decimal):
		allocated = site.unallocated != abs(amount)
	company = rule.get("company") if rule else None
	companies = {row.company, site.bank_account_company, settings.company}
	elsewhere = site.linked_vouchers > 0 or site.reserved_voucher is True
	return {
		"bank.stop_list": _guard(check_stop_list(row, settings.stopped_ibans)),
		"bank.amount_cap": _guard(check_amount_cap(row, settings.max_automatic_amount)),
		"bank.start_date": _guard(check_start_date(row, settings.start_date)),
		"bank.period_open": _guard(check_period_open(site.period_open)),
		"bank.not_allocated": _guard(check_not_allocated(allocated)),
		"bank.account_currency": _guard(check_account_currency(row, context.own_accounts)),
		"bank.transaction_submitted": _flag(
			site.submitted, Code.TRANSACTION_SUBMITTED, Code.TRANSACTION_NOT_SUBMITTED
		),
		"bank.company_of_rule": _flag(
			isinstance(company, str) and companies == {company}, Code.COMPANY_OF_RULE, Code.COMPANY_MISMATCH
		),
		"bank.not_reconciled_elsewhere": _flag(
			not elsewhere,
			Code.NOT_RECONCILED_ELSEWHERE,
			Code.RECONCILED_ELSEWHERE,
			vouchers=site.linked_vouchers,
			reserved=site.reserved_voucher is True,
		),
	}


class _Unresolved(Exception):
	"""An account role of a posting that the settings do not resolve; carries the setting at fault."""

	def __init__(self, setting: str) -> None:
		super().__init__(setting)
		self.setting = setting


def _ledger(context: Context, role: Role, qualifier: str | None) -> str:
	settings = context.settings
	if role is Role.BANK:
		account = next(
			(
				item
				for item in context.own_accounts
				if same(item.key, qualifier) and same(item.company, settings.company)
			),
			None,
		)
		found = account.ledger_account if account else None
		setting = "bank_account"
	elif role is Role.LIABILITY:
		liability = settings.liability_account(qualifier or "")
		found = liability.account if liability else None
		setting = "liabilities"
	else:
		setting = {
			Role.TRANSIT: "transit_account",
			Role.FEE_EXPENSE: "fee_expense_account",
			Role.INTEREST_INCOME: "interest_income_account",
		}[role]
		found = getattr(settings, setting)
	if not found:
		raise _Unresolved(setting)
	return found


def _lines(context: Context, posting: Posting) -> list[dict[str, object]]:
	lines = []
	for line in posting.lines:
		account = _ledger(context, line.role, line.qualifier)
		party_type = None
		if line.party:
			party_type = context.party_types.get((line.qualifier or "", line.party))
			if not party_type:
				raise _Unresolved("party_type")
		lines.append(
			{
				"role": line.role.value,
				"account": account,
				"account_type": context.account_types.get(account, ""),
				"debit": line.amount if line.side is Side.DEBIT else Decimal(0),
				"credit": line.amount if line.side is Side.CREDIT else Decimal(0),
				"party_type": party_type,
				"party": line.party,
				"bank_account": line.qualifier if line.role is Role.BANK else None,
			}
		)
	return lines


def _values(context: Context, rule: Mapping[str, object], posting_date: object, invoice: str | None) -> dict:
	amount = amount_of(context.row)
	return {
		"rule_key": rule["key"],
		"rule_version": rule["version"],
		"bank_transaction": context.row.key,
		"posting_date": posting_date,
		"amount": abs(amount) if isinstance(amount, Decimal) else None,
		"currency": normalise_currency(context.row.currency),
		"invoice": invoice,
	}


def _journal_entry(context: Context, posting: Posting, text: str) -> dict[str, object]:
	return {
		"doctype": JOURNAL_ENTRY,
		"voucher_type": "Bank Entry",
		"company": context.settings.company,
		"posting_date": posting.posting_date,
		"cheque_no": context.row.key,
		"cheque_date": posting.posting_date,
		"user_remark": text,
		"bank_transaction": context.row.key,
		"currency": posting.currency,
		"amount": sum((line.amount for line in posting.lines if line.side is Side.DEBIT), Decimal(0)),
		"lines": _lines(context, posting),
	}


def _preview(
	action: str,
	context: Context,
	parameters: Mapping[str, object],
	decide: Callable[[], tuple[Result, Callable[[Mapping[str, object]], dict[str, object] | None]]],
) -> dict[str, object]:
	rule = _rule(parameters)
	preview: dict[str, object] = {
		"action": action,
		"rule": dict(rule) if rule else None,
		"bank_transaction": context.row.key,
		"company": context.settings.company,
		"proposal_only": False,
		"voucher": None,
		"checks": guard_results(context, rule),
	}
	if rule is None:
		failed = not_certain(reason(Code.SETTING_INVALID, setting="rule"))
		return preview | {"status": failed.status.value, "reasons": _reasons(failed)}
	result, voucher_of = decide()
	preview |= {"status": result.status.value, "reasons": _reasons(result)}
	if not result.certain:
		return preview
	try:
		voucher = voucher_of(rule)
	except _Unresolved as error:
		failed = not_certain(*result.reasons, reason(Code.SETTING_INVALID, setting=error.setting))
		return preview | {"status": failed.status.value, "reasons": _reasons(failed)}
	if voucher is None:
		failed = not_certain(*result.reasons, reason(Code.SETTING_INVALID, setting="remark"))
		return preview | {"status": failed.status.value, "reasons": _reasons(failed)}
	return preview | {"voucher": voucher}


def _template(parameters: Mapping[str, object]) -> object:
	return parameters.get("remark", DEFAULT_REMARK)


def _journal(context: Context, parameters: Mapping[str, object], posting: Posting):
	def voucher_of(rule: Mapping[str, object]) -> dict[str, object] | None:
		text = remark(_template(parameters), _values(context, rule, posting.posting_date, None))
		return None if text is None else _journal_entry(context, posting, text)

	return voucher_of


def pair_leg(
	row: BankRow,
	own_accounts: tuple[OwnAccount, ...],
	candidates: tuple[BankRow, ...],
	settings: BankPostingSettings,
) -> Result[TransferPairing]:
	"""Whether a row is a leg of a transfer between own accounts, and which candidate is its other leg: a row of the
	payment service as a transfer of the service, any other row as a transfer between two bank accounts and, where
	that does not apply, as the bank side of a transfer of the service."""
	service = ServiceTransferSettings(
		settings.service_bank_account or "",
		settings.service_event_codes,
		settings.service_counterparty_ibans,
		settings.window_days,
	)
	if settings.service_bank_account and same(row.account, settings.service_bank_account):
		return pair_service_transfer(row, own_accounts, candidates, service)
	result = pair_own_transfer(row, own_accounts, candidates, settings.window_days)
	if result.status is Status.NOT_APPLICABLE and settings.service_bank_account:
		return pair_service_transfer(row, own_accounts, candidates, service)
	return result


def build_transfer_leg(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""One leg of a transfer between own accounts, bank to bank or a payment service to a bank: a Bank Entry on the
	leg's own date between the bank's ledger account and the transit account."""

	def decide():
		result = pair_leg(context.row, context.own_accounts, context.candidates, context.settings)
		if not result.certain:
			return result, None
		posting = transfer_leg_posting(result.value)
		if not posting.certain:
			return posting, None
		mirror = result.value.mirror
		combined = certain(posting.value, *result.reasons, *posting.reasons)
		voucher_of = _journal(context, parameters, posting.value)

		def with_mirror(rule):
			voucher = voucher_of(rule)
			if voucher is not None:
				voucher["mirror"] = mirror.key if mirror else None
			return voucher

		return combined, with_mirror

	return _preview(TRANSFER_LEG, context, parameters, decide)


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
		return result, lambda rule: _payment_entry(context, parameters, rule, invoice)

	return _preview(INVOICE_PAYMENT, context, parameters, decide)


def _payment_entry(
	context: Context, parameters: Mapping[str, object], rule: Mapping[str, object], invoice: SiteInvoice
) -> dict[str, object] | None:
	row, record = context.row, invoice.record
	amount = abs(amount_of(row))
	ledger = _ledger(context, Role.BANK, row.account)
	text = remark(_template(parameters), _values(context, rule, row.booking_date, invoice.name))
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
		"bank_ledger_account": ledger,
		"account_type": context.account_types.get(ledger, ""),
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


def _charge(action: str, kind: ChargeKind, context: Context, parameters: Mapping[str, object]):
	def decide():
		row = context.row
		own_bank = context.settings.own_bank(row.account)
		bound = normalise_amount(parameters.get("max_amount"))
		codes, phrases = _strings(parameters.get("codes")), _strings(parameters.get("phrases"))
		other = _strings(parameters.get("other_phrases"))
		fee = kind is ChargeKind.FEE
		settings = ChargeSettings(
			account=row.account,
			max_fee=bound if fee else Decimal(0),
			max_interest=Decimal(0) if fee else bound,
			fee_codes=codes if fee else (),
			fee_phrases=phrases if fee else other,
			interest_codes=() if fee else codes,
			interest_phrases=other if fee else phrases,
			bank_names=own_bank.names,
			bank_ibans=own_bank.ibans,
			accept_unknown_counterparty=parameters.get("accept_unknown_counterparty") is True,
		)
		result = classify_charge(row, settings)
		if not result.certain:
			return result, None
		return result, _journal(context, parameters, result.value.posting)

	preview = _preview(action, context, parameters, decide)
	preview["proposal_only"] = kind is ChargeKind.INTEREST
	return preview


def _strings(value: object) -> tuple[str, ...]:
	return tuple(item for item in value if isinstance(item, str)) if isinstance(value, list | tuple) else ()


def build_fee(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""A bank fee: a Bank Entry from the bank's ledger account to the fee expense account, without tax lines. The
	parameters give the bank transaction codes (`codes`), the phrases of the text (`phrases`), the phrases of interest
	that leave a row to a person (`other_phrases`), the largest fee (`max_amount`) and whether a row without a
	counterparty is the bank's own (`accept_unknown_counterparty`)."""
	return _charge(FEE, ChargeKind.FEE, context, parameters)


def build_interest(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""Interest: a Bank Entry from the interest income account to the bank's ledger account, without tax lines and
	only ever proposed. The parameters are those of a fee."""
	return _charge(INTEREST, ChargeKind.INTEREST, context, parameters)


def build_liability_payment(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""The payment of posted liabilities: a Bank Entry that debits each liability account, with its party where it
	has one, and credits the bank's ledger account. The preview names the liability accounts of the settings with
	root type Liability (`liability_accounts`), the only accounts of type Tax its voucher may debit."""

	def decide():
		result = match_liability_payment(context.row, context.liabilities, context.settings.payees)
		if not result.certain:
			return result, None
		return result, _journal(context, parameters, result.value.posting)

	preview = _preview(LIABILITY_PAYMENT, context, parameters, decide)
	preview["liability_accounts"] = sorted(
		{
			item.account
			for item in context.settings.liability_accounts
			if context.root_types.get(item.account) == "Liability"
		}
	)
	return preview


BUILDERS: Mapping[str, Callable[[Context, Mapping[str, object]], dict[str, object]]] = {
	TRANSFER_LEG: build_transfer_leg,
	INVOICE_PAYMENT: build_invoice_payment,
	FEE: build_fee,
	INTEREST: build_interest,
	LIABILITY_PAYMENT: build_liability_payment,
}
