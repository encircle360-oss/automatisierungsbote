"""The checks of the accounting pack: what must pass before an action of the pack runs without a person.

Each check reads the preview: the guards on the row, which the build has evaluated (`plans.guard_results`), the
decision of the pack, and the voucher. A check whose input is missing from the preview fails."""

from collections.abc import Collection, Mapping
from decimal import Decimal

from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.registry import Check
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.packs.accounting.plans import (
	ACTIONS,
	INVOICE_PAYMENT,
	JOURNAL_ENTRY,
	LIABILITY_PAYMENT,
	PAYMENT_ENTRY,
)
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


def _detail(params: object) -> str:
	if not isinstance(params, Mapping):
		return ""
	return "; ".join(f"{key}={value}" for key, value in sorted(params.items()))


def _result(name: str, passed: bool, code: object, params: object = None) -> CheckResult:
	if not is_name(code):
		return CheckResult(name, False, Reason(Code.FIELD_INVALID.value, _detail({"field": "code"})))
	return CheckResult(name, passed, Reason(code, _detail(params)))


def _unknown(name: str, field: str) -> CheckResult:
	return _result(name, False, Code.FIELD_UNKNOWN.value, {"field": field})


def guard(name: str):
	"""The check that reports the guard of that name from the preview."""

	def evaluate(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
		checks = preview.get("checks")
		found = checks.get(name) if isinstance(checks, Mapping) else None
		if not isinstance(found, Mapping) or not isinstance(found.get("passed"), bool):
			return _unknown(name, name)
		return _result(name, found["passed"], found["code"], found.get("params"))

	return evaluate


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
		return _unknown(name, "reasons")
	if preview.get("status") == Status.CERTAIN.value and isinstance(preview.get("voucher"), Mapping):
		first = reasons[0]
		return _result(name, True, first.get("code"), first.get("params"))
	last = reasons[-1]
	return _result(name, False, last.get("code"), last.get("params"))


def automatic_allowed(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Fails for a voucher that may only be proposed, such as interest."""
	name = "bank.automatic_allowed"
	if preview.get("proposal_only") is not False:
		return _result(name, False, Code.PROPOSAL_ONLY.value)
	return _result(name, True, Code.AUTOMATIC_ALLOWED.value)


def _amount(value: object) -> Decimal | None:
	return value if isinstance(value, Decimal) and value.is_finite() and value >= 0 else None


def voucher_balances(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the voucher balances: a Journal Entry's debits equal its credits, each line on one side, and the
	amount is the row's; a Payment Entry pays the row's amount and allocates more than nothing and at most that and
	the outstanding amount."""
	name = "bank.voucher_balances"
	voucher = preview.get("voucher")
	if not isinstance(voucher, Mapping):
		return _unknown(name, "voucher")
	amount = _amount(voucher.get("amount"))
	if voucher.get("doctype") == JOURNAL_ENTRY:
		lines = voucher.get("lines")
		if (
			not isinstance(lines, list | tuple)
			or not lines
			or not all(isinstance(line, Mapping) for line in lines)
		):
			return _unknown(name, "lines")
		sides = [(_amount(line.get("debit")), _amount(line.get("credit"))) for line in lines]
		if any(debit is None or credit is None or bool(debit) == bool(credit) for debit, credit in sides):
			return _result(name, False, Code.VOUCHER_UNBALANCED.value)
		debit = sum((item[0] for item in sides), Decimal(0))
		credit = sum((item[1] for item in sides), Decimal(0))
		if debit != credit or amount is None or debit != amount:
			return _result(name, False, Code.VOUCHER_UNBALANCED.value, {"debit": debit, "credit": credit})
		return _result(name, True, Code.VOUCHER_BALANCES.value, {"amount": debit})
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
			return _result(name, False, Code.VOUCHER_UNBALANCED.value)
		return _result(name, True, Code.VOUCHER_BALANCES.value, {"amount": paid})
	return _unknown(name, "doctype")


def tax_line_allowed(action: object, line: Mapping[str, object], liability_accounts: Collection[str]) -> bool:
	"""Whether a voucher line may stand as it is with respect to tax accounts. A line on an account of another type
	may; a line on a tax account only when it is the debit of a liability payment to one of the liability accounts
	the settings name with root type Liability. Paying a posted liability is no posting of value added tax, while a
	tax line on any other voucher, or on the credit side, would be one."""
	if line.get("account_type") != TAX:
		return True
	account, debit, credit = line.get("account"), _amount(line.get("debit")), _amount(line.get("credit"))
	return (
		action == LIABILITY_PAYMENT
		and isinstance(account, str)
		and account in liability_accounts
		and debit is not None
		and debit > 0
		and credit == 0
	)


def _liability_accounts(preview: Mapping[str, object]) -> frozenset[str]:
	"""The liability accounts a liability payment's preview names, or none for another action or another form."""
	found = preview.get("liability_accounts")
	if preview.get("action") != LIABILITY_PAYMENT or not isinstance(found, list | tuple):
		return frozenset()
	return frozenset(item for item in found if isinstance(item, str))


def no_tax_line(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Fails when the voucher posts to a tax account, apart from the debit of a liability payment to a liability
	account the settings name (`tax_line_allowed`)."""
	name = "bank.no_tax_line"
	voucher = preview.get("voucher")
	if not isinstance(voucher, Mapping):
		return _unknown(name, "voucher")
	lines = voucher.get("lines")
	lines = [line for line in lines if isinstance(line, Mapping)] if isinstance(lines, list | tuple) else []
	action, named = preview.get("action"), _liability_accounts(preview)
	if voucher.get("account_type") == TAX or not all(tax_line_allowed(action, line, named) for line in lines):
		return _result(name, False, Code.TAX_LINE.value)
	debited = sorted({line["account"] for line in lines if line.get("account_type") == TAX})
	if debited:
		return _result(name, True, Code.TAX_LIABILITY_DEBITED.value, {"accounts": ", ".join(debited)})
	return _result(name, True, Code.NO_TAX_LINE.value)


IBAN_CODES = (
	Code.COUNTERPARTY_IBAN_OF_PARTY.value,
	Code.COUNTERPARTY_IBAN_NOT_OF_PARTY.value,
	Code.COUNTERPARTY_IBAN_NOT_CHECKED.value,
)


def counterparty_of_party(facts: Mapping[str, object], preview: Mapping[str, object]) -> CheckResult:
	"""Passes when the row's counterparty IBAN is an IBAN of the invoice's party; fails when the decision could not
	check it, because the row or the party has no IBAN, or when it is another IBAN. A payer that the books do not
	know is never taken for the party without a person."""
	name = "bank.counterparty_of_party"
	reasons = preview.get("reasons")
	found = [
		item
		for item in (reasons if isinstance(reasons, list | tuple) else ())
		if isinstance(item, Mapping) and item.get("code") in IBAN_CODES
	]
	if not found:
		return _unknown(name, "counterparty_iban")
	first = min(found, key=lambda item: IBAN_CODES.index(item["code"]))
	return _result(name, first["code"] == IBAN_CODES[0], first["code"], first.get("params"))


REQUIRED_TO_EXECUTE = frozenset(
	{
		"bank.period_open",
		"bank.not_allocated",
		"bank.account_currency",
		"bank.transaction_submitted",
		"bank.company_of_rule",
		"bank.not_reconciled_elsewhere",
		"bank.decision_certain",
		"bank.voucher_balances",
		"bank.no_tax_line",
	}
)
"""The checks `execute` itself requires, whoever confirmed the preview: they say whether the voucher is right and
may be posted at all. The others of `CHECKS` (stop list, amount cap, start date, automatic execution) decide whether
a person must confirm it, which is the engine's part, and are declared `confirmation_only`. Whether the payer is the
party of the invoice is not required by `execute`, because a person may confirm a payer the books do not know, but it
says whether the voucher is right, so it is no such check."""


def _check(name: str, evaluate, actions: tuple[str, ...]) -> Check:
	confirmation_only = name not in REQUIRED_TO_EXECUTE and name != "bank.counterparty_of_party"
	return Check(name, evaluate, actions, TITLES[name], explain_check, confirmation_only)


CHECKS = (
	*(_check(name, guard(name), ACTIONS) for name in GUARDS),
	_check("bank.decision_certain", decision_certain, ACTIONS),
	_check("bank.automatic_allowed", automatic_allowed, ACTIONS),
	_check("bank.voucher_balances", voucher_balances, ACTIONS),
	_check("bank.no_tax_line", no_tax_line, ACTIONS),
)
"""The checks of the pack that apply to every action of the pack."""

INVOICE_CHECKS = (_check("bank.counterparty_of_party", counterparty_of_party, (INVOICE_PAYMENT,)),)
"""The checks of the pack that apply to the payment of an invoice only."""
