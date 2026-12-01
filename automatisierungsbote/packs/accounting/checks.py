"""The checks of the accounting pack: what must pass before an action of the pack runs without a person.

Each check reads the preview: the guards on the row, which the build has evaluated (`plans.guard_results`), the
decision of the pack, and the voucher. A check whose input is missing from the preview fails.

Every check is of one of two classes, named in `CLASSES` and nowhere else, those an action brings included:

- **It bars only automation** (`CheckClass.AUTOMATION`): it decides whether a voucher may be posted without a person,
  such as the cap of the amount or the stop list. Its failure turns a certain result into a proposal and says why; a
  person who confirms the proposal confirms despite it. It is declared `confirmation_only`.
- **It protects the books** (`CheckClass.BOOKS`): it decides whether the voucher may be posted at all, such as an open
  period or a balanced voucher. Its failure refuses also a person's confirmation, and `execute` requires it again
  (`REQUIRED_TO_EXECUTE`)."""

from collections.abc import Collection, Mapping
from decimal import Decimal
from enum import StrEnum

from automatisierungsbote.core.registry import Check
from automatisierungsbote.core.results import CheckResult
from automatisierungsbote.packs.accounting.actions import ACTIONS, DECLARED
from automatisierungsbote.packs.accounting.actions.invoice_payment import INVOICE_PAYMENT
from automatisierungsbote.packs.accounting.actions.liability_payment import LIABILITY_PAYMENT
from automatisierungsbote.packs.accounting.actions.parts import check_result, check_unknown, guard
from automatisierungsbote.packs.accounting.actions.tax_payment import TAX_PAYMENT
from automatisierungsbote.packs.accounting.plans import JOURNAL_ENTRY, PAYMENT_ENTRY
from automatisierungsbote.packs.accounting.results import Code, Status
from automatisierungsbote.packs.accounting.views import TITLES, explain_check

GUARDS = (
	"bank.stop_list",
	"bank.amount_cap",
	"bank.start_date",
	"bank.period_open",
	"bank.not_allocated",
	"bank.account_currency",
	"bank.transaction_submitted",
	"bank.company_of_rule",
	"bank.not_reconciled_elsewhere",
)
"""The checks whose result the build has evaluated from the guards of the pack."""
TAX = "Tax"


def decision_certain(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the pack's decision on the row is certain and the voucher is there; fails with the reason that
	speaks against it."""
	name = "bank.decision_certain"
	reasons = preview.get("reasons")
	if (
		not isinstance(reasons, list | tuple)
		or not reasons
		or not all(isinstance(item, Mapping) for item in reasons)
	):
		return check_unknown(name, "reasons")
	if preview.get("status") == Status.CERTAIN.value and isinstance(preview.get("voucher"), Mapping):
		first = reasons[0]
		return check_result(name, True, first.get("code"), first.get("params"))
	last = reasons[-1]
	return check_result(name, False, last.get("code"), last.get("params"))


CAUSES = {
	Code.SHARED_IDENTIFIER.value: Code.PROPOSED_SHARED_ACCOUNT,
	Code.NEAREST_LIABILITY.value: Code.PROPOSED_NEAREST_LIABILITY,
	Code.DIRECT_DEBIT_RETURN.value: Code.PROPOSED_RETURN,
	Code.INTEREST.value: Code.PROPOSED_INTEREST,
	Code.HISTORY_UNANIMOUS.value: Code.PROPOSED_FROM_HISTORY,
}
"""The reasons of a decision that make its voucher a proposal only, each with the reason the check gives for it."""


def _params(item: Mapping[str, object]) -> dict[str, object]:
	params = item.get("params")
	return dict(params) if isinstance(params, Mapping) else {}


def _why_proposed(preview: Mapping[str, object]) -> tuple[str, dict[str, object]]:
	"""Why a voucher may only be proposed, from the reasons of the decision: the invoice taken by the month of the row
	among several of the amount, with all of them; a shared account; the nearest liability; a return; interest; a
	booking from history; otherwise that the action only ever proposes."""
	reasons = preview.get("reasons")
	found = (
		[item for item in reasons if isinstance(item, Mapping)] if isinstance(reasons, list | tuple) else []
	)
	codes = {item.get("code"): _params(item) for item in found}
	if Code.INVOICE_OF_BOOKING_MONTH.value in codes:
		params = codes.get(Code.SEVERAL_INVOICES_FIT.value, {}) | codes[Code.INVOICE_OF_BOOKING_MONTH.value]
		return Code.PROPOSED_INVOICE_OF_ROW_MONTH.value, params
	for item in found:
		if item.get("code") in CAUSES:
			return CAUSES[item["code"]].value, _params(item)  # type: ignore[index]
	return Code.PROPOSAL_ONLY.value, {}


def automatic_allowed(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Fails for a voucher that may only be proposed, with the reason why: such as an invoice taken only by the month
	of the row, a shared account or interest."""
	name = "bank.automatic_allowed"
	if preview.get("proposal_only") is not False:
		code, params = _why_proposed(preview)
		return check_result(name, False, code, params or None)
	return check_result(name, True, Code.AUTOMATIC_ALLOWED.value)


def _amount(value: object) -> Decimal | None:
	return value if isinstance(value, Decimal) and value.is_finite() and value >= 0 else None


def voucher_balances(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the voucher balances: a Journal Entry's debits equal its credits, each line on one side, and the
	amount is the row's; a Payment Entry pays the row's amount and allocates more than nothing and at most that and
	the outstanding amount, or, with a list of references, as `_references_balance` says."""
	name = "bank.voucher_balances"
	voucher = preview.get("voucher")
	if not isinstance(voucher, Mapping):
		return check_unknown(name, "voucher")
	amount = _amount(voucher.get("amount"))
	if voucher.get("doctype") == JOURNAL_ENTRY:
		lines = voucher.get("lines")
		if (
			not isinstance(lines, list | tuple)
			or not lines
			or not all(isinstance(line, Mapping) for line in lines)
		):
			return check_unknown(name, "lines")
		sides = [(_amount(line.get("debit")), _amount(line.get("credit"))) for line in lines]
		if any(debit is None or credit is None or bool(debit) == bool(credit) for debit, credit in sides):
			return check_result(name, False, Code.VOUCHER_UNBALANCED.value)
		debit = sum((item[0] for item in sides), Decimal(0))
		credit = sum((item[1] for item in sides), Decimal(0))
		if debit != credit or amount is None or debit != amount:
			return check_result(
				name, False, Code.VOUCHER_UNBALANCED.value, {"debit": debit, "credit": credit}
			)
		return check_result(name, True, Code.VOUCHER_BALANCES.value, {"amount": debit})
	if voucher.get("doctype") == PAYMENT_ENTRY and "references" in voucher:
		return _references_balance(name, voucher, amount)
	if voucher.get("doctype") == PAYMENT_ENTRY:
		paid, allocated = _amount(voucher.get("paid_amount")), _amount(voucher.get("allocated_amount"))
		outstanding = _amount(voucher.get("outstanding"))
		if (
			amount is None
			or paid != amount
			or allocated is None
			or outstanding is None
			or not 0 < allocated <= min(paid, outstanding)
		):
			return check_result(name, False, Code.VOUCHER_UNBALANCED.value)
		return check_result(name, True, Code.VOUCHER_BALANCES.value, {"amount": paid})
	return check_unknown(name, "doctype")


def _references_balance(name: str, voucher: Mapping[str, object], amount: Decimal | None) -> CheckResult:
	"""A Payment Entry with a list of references: it pays the row's amount, allocates more than nothing and at most
	the outstanding amount to each invoice, and leaves exactly the rest unallocated, on account."""
	paid, unallocated = _amount(voucher.get("paid_amount")), _amount(voucher.get("unallocated_amount"))
	references = voucher.get("references")
	if not isinstance(references, list | tuple) or not all(isinstance(item, Mapping) for item in references):
		return check_unknown(name, "references")
	allocations = [
		(_amount(item.get("allocated_amount")), _amount(item.get("outstanding"))) for item in references
	]
	if (
		amount is None
		or paid != amount
		or unallocated is None
		or any(
			allocated is None or outstanding is None or not 0 < allocated <= outstanding
			for allocated, outstanding in allocations
		)
		or sum((allocated for allocated, _outstanding in allocations), Decimal(0)) + unallocated != paid
	):
		return check_result(name, False, Code.VOUCHER_UNBALANCED.value)
	return check_result(name, True, Code.VOUCHER_BALANCES.value, {"amount": paid})


def tax_line_allowed(action: object, line: Mapping[str, object], liability_accounts: Collection[str]) -> bool:
	"""Whether a voucher line may stand as it is with respect to tax accounts. A line on an account of another type
	may; a line on a tax account only when it is the debit of a liability payment to one of the liability accounts
	the settings name with root type Liability, or a line of a payment to or a refund from the tax office, on either
	side, on one of the accounts its rule names with root type Liability. Paying a posted liability or a tax to the
	tax office is no posting of value added tax, while a tax line on any other voucher would be one."""
	if line.get("account_type") != TAX:
		return True
	account, debit, credit = line.get("account"), _amount(line.get("debit")), _amount(line.get("credit"))
	if not isinstance(account, str) or account not in liability_accounts or debit is None or credit is None:
		return False
	if action == TAX_PAYMENT:
		return (debit > 0) != (credit > 0)
	return action == LIABILITY_PAYMENT and debit > 0 and credit == 0


NAMED_ACCOUNTS = {LIABILITY_PAYMENT: "liability_accounts", TAX_PAYMENT: "tax_accounts"}
"""Where the preview of each action that may post to a tax account names the accounts it may post to."""


def _liability_accounts(preview: Mapping[str, object]) -> frozenset[str]:
	"""The accounts of type Tax a preview names for its action, or none for another action or another form."""
	key = NAMED_ACCOUNTS.get(preview.get("action"))  # type: ignore[call-overload]
	found = preview.get(key) if key else None
	if not isinstance(found, list | tuple):
		return frozenset()
	return frozenset(item for item in found if isinstance(item, str))


def no_tax_line(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Fails when the voucher posts to a tax account, apart from the debit of a liability payment to a liability
	account the settings name and the lines of a tax payment on the accounts its rule names (`tax_line_allowed`)."""
	name = "bank.no_tax_line"
	voucher = preview.get("voucher")
	if not isinstance(voucher, Mapping):
		return check_unknown(name, "voucher")
	lines = voucher.get("lines")
	lines = [line for line in lines if isinstance(line, Mapping)] if isinstance(lines, list | tuple) else []
	action, named = preview.get("action"), _liability_accounts(preview)
	if voucher.get("account_type") == TAX or not all(tax_line_allowed(action, line, named) for line in lines):
		return check_result(name, False, Code.TAX_LINE.value)
	debited = sorted({line["account"] for line in lines if line.get("account_type") == TAX})
	if debited and action == TAX_PAYMENT:
		return check_result(name, True, Code.TAX_ACCOUNTS_OF_RULE.value, {"accounts": ", ".join(debited)})
	if debited:
		return check_result(name, True, Code.TAX_LIABILITY_DEBITED.value, {"accounts": ", ".join(debited)})
	return check_result(name, True, Code.NO_TAX_LINE.value)


class CheckClass(StrEnum):
	"""Whether a check bars only automation or protects the books."""

	AUTOMATION = "automation"
	BOOKS = "books"


CLASSES: Mapping[str, CheckClass] = {
	"bank.stop_list": CheckClass.AUTOMATION,
	"bank.amount_cap": CheckClass.AUTOMATION,
	"bank.start_date": CheckClass.AUTOMATION,
	"bank.automatic_allowed": CheckClass.AUTOMATION,
	"bank.counterparty_of_party": CheckClass.AUTOMATION,
	"bank.amount_bound": CheckClass.AUTOMATION,
	"bank.history_iban_known": CheckClass.AUTOMATION,
	"bank.period_open": CheckClass.BOOKS,
	"bank.not_allocated": CheckClass.BOOKS,
	"bank.account_currency": CheckClass.BOOKS,
	"bank.transaction_submitted": CheckClass.BOOKS,
	"bank.company_of_rule": CheckClass.BOOKS,
	"bank.not_reconciled_elsewhere": CheckClass.BOOKS,
	"bank.decision_certain": CheckClass.BOOKS,
	"bank.voucher_balances": CheckClass.BOOKS,
	"bank.no_tax_line": CheckClass.BOOKS,
	"bank.counterparty_not_other_party": CheckClass.BOOKS,
	"bank.party_active": CheckClass.BOOKS,
	"bank.party_of_master_data": CheckClass.BOOKS,
	"bank.invoice_window": CheckClass.BOOKS,
	"bank.account_allowed": CheckClass.BOOKS,
	"bank.history_target_allowed": CheckClass.BOOKS,
	"bank.candidate_target_allowed": CheckClass.BOOKS,
	"bank.candidate_not_other_party": CheckClass.BOOKS,
	"bank.candidate_iban_known": CheckClass.AUTOMATION,
}
"""The class of every check of the pack. A check that bars only automation: the stop list, the cap of the amount,
the start date of automatic posting, a voucher that may only be proposed (interest), a payer whose IBAN the books
do not know for the party of the invoice or of a proposal from history, and the largest amount of a posting to a
fixed account. A check that
protects the books: everything else, among it a payer whose IBAN is recorded for another party, the party, the
parties of the master data and the dates of the invoices of a payment to the party of the counterparty, the
account a posting to a fixed account posts to, and the party or account a proposal from history books."""

REQUIRED_TO_EXECUTE = frozenset(name for name, kind in CLASSES.items() if kind is CheckClass.BOOKS)
"""The checks `execute` itself requires, whoever confirmed the preview: those that protect the books."""


def declared_check(name: str, evaluate, actions: tuple[str, ...]) -> Check:
	"""The declaration of a check of the pack with its title, its sentences and its class; a check without a class
	in `CLASSES` is refused, so that none is declared without saying which it is."""
	if name not in CLASSES:
		raise ValueError(f"the check {name} has no class in CLASSES")
	return Check(name, evaluate, actions, TITLES[name], explain_check, CLASSES[name] is CheckClass.AUTOMATION)


CHECKS = (
	*(declared_check(name, guard(name), ACTIONS) for name in GUARDS),
	declared_check("bank.decision_certain", decision_certain, ACTIONS),
	declared_check("bank.automatic_allowed", automatic_allowed, ACTIONS),
	declared_check("bank.voucher_balances", voucher_balances, ACTIONS),
	declared_check("bank.no_tax_line", no_tax_line, ACTIONS),
)
"""The checks of the pack that apply to every action of the pack."""

ACTION_CHECKS = tuple(
	declared_check(check.name, check.evaluate, (action.name,))
	for action in DECLARED
	for check in action.checks
)
"""The checks an action brings in its module, each applying to that action only."""
INVOICE_CHECKS = tuple(check for check in ACTION_CHECKS if check.actions == (INVOICE_PAYMENT,))
"""The checks that apply to the payment of an invoice only."""
