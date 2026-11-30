"""The action `bank.account_posting`: a row posted as a Bank Entry between the ledger account of its bank and one
account the rule names, for the directions the rule posts, with the checks it brings: whether the rule may post to
the account (`bank.account_allowed`) and whether the amount is within the rule's bound (`bank.amount_bound`)."""

from collections.abc import Mapping

from automatisierungsbote.core.registry import RULE_COMPANY, LinkFilter, Parameter, ParameterType
from automatisierungsbote.packs.accounting.actions.parts import (
	EQUALS,
	SOURCE,
	ActionCheck,
	Built,
	PackAction,
	StarterCondition,
	StarterContent,
	StarterEntry,
	guard,
)
from automatisierungsbote.packs.accounting.fixed import (
	FORBIDDEN_ACCOUNT_TYPES,
	account_allowed,
	amount_within_bound,
	classify_fixed_posting,
	directions,
)
from automatisierungsbote.packs.accounting.plans import (
	REMARK,
	Context,
	Unresolved,
	build_preview,
	guard_entry,
	journal_voucher,
	ledger,
)
from automatisierungsbote.packs.accounting.results import Role
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

ACCOUNT_POSTING = "bank.account_posting"
ACCOUNT_ALLOWED = "bank.account_allowed"
AMOUNT_BOUND = "bank.amount_bound"
ACCOUNT_FILTERS = (
	LinkFilter("company", "=", RULE_COMPANY, "accounts of the company of the rule"),
	LinkFilter("is_group", "=", False, "accounts that are no group"),
	LinkFilter(
		"account_type",
		"not in",
		FORBIDDEN_ACCOUNT_TYPES,
		"accounts that are no bank, cash, receivable, payable, tax, stock or asset account",
	),
)
"""What an account a rule posts to must be; the build checks the same again (`fixed.account_allowed`)."""
ACCOUNT = Parameter(
	"account",
	ParameterType.LINK,
	"Account",
	"The account the row is posted to, against the bank account.",
	document_type="Account",
	filters=ACCOUNT_FILTERS,
)
PARAMETERS = (
	ACCOUNT,
	Parameter(
		"deposits", ParameterType.CHECK, "Post Deposits", "Rows that come in are posted to the account."
	),
	Parameter(
		"withdrawals", ParameterType.CHECK, "Post Withdrawals", "Rows that go out are posted to the account."
	),
	Parameter(
		"max_amount",
		ParameterType.NUMBER,
		"Largest Amount Without a Person",
		"The most a row may be, in the currency of the row, to be posted without a person; a larger row, and every "
		"row while this is empty, waits for a person to confirm it.",
	),
	REMARK,
)
SERVICE_FEE_BOUND = 100
THIRD_PARTY_BOUND = 1000
"""The bounds of the starter rules, in the currency of the row: parameters a manager reviews before release."""
CASHBACK_CODE = "T0801"
"""The event code of a cashback of the payment service, which the starter rule of its fees posts to the fee expense
account like a fee returned."""
RECEIVED_CODE, REFUNDED_CODE = "T0006", "T1107"
"""The event codes of a payment received through the payment service and of its refund."""
THIRD_PARTY_WARNING = (
	"Every payment received with the event code T0006 and every refund with T1107 on the payment service's Bank "
	"Account is then posted to the account chosen, also the payment of a real customer, which so never reaches the "
	"customer's invoice. Load this rule only for a company that passes money of others through its payment service "
	"account and is not paid by its customers through the service."
)


def build_account_posting(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""The posting to the account of the rule: a Bank Entry between the bank's ledger account and that account, a
	withdrawal in debit of the account, a deposit in credit, without tax lines. The preview holds the results of the
	checks the action brings."""
	row, company = context.row, context.settings.company
	account = parameters.get("account")
	try:
		bank_ledger = ledger(context, Role.BANK, row.account)
	except Unresolved:
		bank_ledger = None
	name = account if isinstance(account, str) else ""

	def decide():
		allowed = directions(parameters.get("deposits"), parameters.get("withdrawals"))
		result = classify_fixed_posting(row, account, context.linked_accounts, company, allowed, bank_ledger)
		if not result.certain:
			return result, None
		return result, journal_voucher(context, parameters, result.value)

	preview = build_preview(ACCOUNT_POSTING, context, parameters, decide)
	preview["checks"] |= {
		ACCOUNT_ALLOWED: guard_entry(
			account_allowed(account, context.linked_accounts.get(name), company, bank_ledger)
		),
		AMOUNT_BOUND: guard_entry(amount_within_bound(row, parameters.get("max_amount"))),
	}
	return preview


def _service_fees(settings: BankPostingSettings) -> Built:
	missing = tuple(
		field for field in ("fee_expense_account", "service_bank_account") if not getattr(settings, field)
	)
	if missing:
		return missing
	return StarterContent(
		ACCOUNT_POSTING,
		(
			StarterCondition("service_fee_row", EQUALS, "yes"),
			StarterCondition("service_event_code", EQUALS, CASHBACK_CODE, group=2),
			StarterCondition("direction", EQUALS, "deposit", group=2),
		),
		{
			"account": settings.fee_expense_account,
			"deposits": True,
			"withdrawals": True,
			"max_amount": SERVICE_FEE_BOUND,
		},
	)


def _third_party_money(settings: BankPostingSettings) -> Built:
	if not settings.service_bank_account:
		return ("service_bank_account",)
	return StarterContent(
		ACCOUNT_POSTING,
		(
			StarterCondition("service_event_code", EQUALS, RECEIVED_CODE),
			StarterCondition("direction", EQUALS, "deposit"),
			StarterCondition("service_event_code", EQUALS, REFUNDED_CODE, group=2),
			StarterCondition("direction", EQUALS, "withdrawal", group=2),
		),
		{"deposits": True, "withdrawals": True, "max_amount": THIRD_PARTY_BOUND},
	)


def _line_of(voucher: Mapping[str, object], others: frozenset[str] | None) -> Mapping[str, object] | None:
	lines = voucher.get("lines")
	found = [
		line
		for line in (lines if isinstance(lines, list | tuple) else ())
		if isinstance(line, Mapping) and others and line.get("account") in others
	]
	return found[0] if len(found) == 1 else None


def _suggests(
	voucher: Mapping[str, object], settings: BankPostingSettings, others: frozenset[str] | None
) -> bool:
	line = _line_of(voucher, others)
	return line is not None and not line.get("party")


def _suggested_parameters(
	voucher: Mapping[str, object], settings: BankPostingSettings, others: frozenset[str] | None
) -> Mapping[str, object]:
	line = _line_of(voucher, others)
	withdrawal = bool(line and line.get("debit"))
	return {
		"account": line["account"] if line else None,
		"deposits": not withdrawal,
		"withdrawals": withdrawal,
	}


ACTION = PackAction(
	ACCOUNT_POSTING,
	build_account_posting,
	PARAMETERS,
	title="Posting to a fixed account",
	summary="A posting to the account of the rule: a Bank Entry on the date of the row between the bank account and "
	"that account, a withdrawal in its debit and a deposit in its credit, reconciled with the row.",
	what="posting to a fixed account, {debit} against {credit}",
	checks=(
		ActionCheck(ACCOUNT_ALLOWED, guard(ACCOUNT_ALLOWED), "Account the rule may post to"),
		ActionCheck(
			AMOUNT_BOUND, guard(AMOUNT_BOUND), "Within the largest amount of the rule", confirmation_only=True
		),
	),
	starter=(
		StarterEntry(
			"service_fees",
			"Fees of the payment service",
			f"Fee of the payment service, {SOURCE}",
			_service_fees,
		),
		StarterEntry(
			"third_party_money",
			"Money of others passed through the payment service",
			f"Money of others passed through, {SOURCE}",
			_third_party_money,
			optional=True,
			warning=THIRD_PARTY_WARNING,
			asks=("account",),
		),
	),
	suggests=_suggests,
	suggested_parameters=_suggested_parameters,
)
