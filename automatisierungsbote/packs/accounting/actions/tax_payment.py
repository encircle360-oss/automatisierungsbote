"""The action `bank.tax_payment`: a debit of the tax office or the municipality, or a refund from it, split by its text
over the accounts of its taxes as one Bank Entry."""

from collections.abc import Mapping

from automatisierungsbote.core.registry import RULE_COMPANY, LinkFilter, Parameter, ParameterType
from automatisierungsbote.packs.accounting.actions.parts import (
	ONE_OF,
	SOURCE,
	Built,
	PackAction,
	StarterCondition,
	StarterContent,
	StarterEntry,
	unique_lines,
)
from automatisierungsbote.packs.accounting.plans import REMARK, Context, build_preview, journal_voucher
from automatisierungsbote.packs.accounting.settings import AccountInfo, BankPostingSettings
from automatisierungsbote.packs.accounting.taxes import (
	PeriodKind,
	TaxAccountRole,
	TaxKind,
	TaxSplit,
	match_tax_payment,
)

TAX_PAYMENT = "bank.tax_payment"
WAGE_TAX_ROLE = "wage_tax"
"""The role of the wage tax in the liabilities of the settings, whose payees are the tax office."""

COMPANY = LinkFilter("company", "=", RULE_COMPANY, "accounts of the company of the rule")
NO_GROUP = LinkFilter("is_group", "=", False, "accounts that are no group")
NO_BANK = LinkFilter("account_type", "not in", ("Bank", "Cash"), "accounts that are no bank or cash account")
LIABILITY = LinkFilter("root_type", "=", "Liability", "liability accounts")
LIABILITY_OR_EXPENSE = LinkFilter(
	"root_type", "in", ("Liability", "Expense"), "liability or expense accounts"
)
EXPENSE = LinkFilter("root_type", "=", "Expense", "expense accounts")


def _account(role: TaxAccountRole, label: str, help: str, root: LinkFilter) -> Parameter:
	return Parameter(
		role.value,
		ParameterType.LINK,
		label,
		help,
		document_type="Account",
		filters=(COMPANY, NO_GROUP, NO_BANK, root),
	)


PARAMETERS = (
	_account(
		TaxAccountRole.WAGE_TAX,
		"Wage Tax Account",
		"Wage tax, church tax and the solidarity surcharge on wage tax. Where the liabilities of the settings name this "
		"account, the payment must clear the wage tax posted for its period exactly.",
		LIABILITY,
	),
	_account(
		TaxAccountRole.VAT_PREPAYMENT,
		"VAT Prepayment Account",
		"Value added tax of a month or a quarter of the year of the row.",
		LIABILITY,
	),
	_account(
		TaxAccountRole.VAT_SPECIAL_PREPAYMENT,
		"VAT Special Prepayment Account",
		"The special prepayment of value added tax for the year of the row.",
		LIABILITY,
	),
	_account(
		TaxAccountRole.VAT_PRIOR_YEAR,
		"VAT Prior Year Account",
		"Value added tax of a month or a quarter of the year before the row.",
		LIABILITY,
	),
	_account(
		TaxAccountRole.VAT_EARLIER_YEARS,
		"VAT Earlier Years Account",
		"Value added tax of older years, and the annual return of any year before the row.",
		LIABILITY,
	),
	_account(
		TaxAccountRole.CORPORATE_TAX,
		"Corporation Tax Account",
		"The prepayments of corporation tax for a quarter of the year of the row.",
		LIABILITY_OR_EXPENSE,
	),
	_account(
		TaxAccountRole.SOLIDARITY_SURCHARGE,
		"Solidarity Surcharge Account",
		"The prepayments of the solidarity surcharge on corporation tax for a quarter of the year of the row.",
		LIABILITY_OR_EXPENSE,
	),
	_account(
		TaxAccountRole.INCOME_TAX_EARLIER_YEARS,
		"Income Taxes of Earlier Years Account",
		"Corporation tax and its solidarity surcharge for the years before the row.",
		LIABILITY_OR_EXPENSE,
	),
	_account(
		TaxAccountRole.TRADE_TAX,
		"Trade Tax Account",
		"The trade tax the municipality collects.",
		LIABILITY_OR_EXPENSE,
	),
	_account(
		TaxAccountRole.LATE_PAYMENT_CHARGE,
		"Late Payment Charges Account",
		"The late payment charges of the tax office.",
		EXPENSE,
	),
	REMARK,
)

ACCOUNT_KEYS = frozenset(role.value for role in TaxAccountRole)


def _holds(item: LinkFilter, account: AccountInfo, company: str) -> bool:
	found = getattr(account, item.field)
	value = company if item.value is RULE_COMPANY else item.value
	matches = found == value if item.operator in ("=", "!=") else found in value
	return matches if item.operator in ("=", "in") else not matches


def parameter_fits(parameter: Parameter, account: AccountInfo | None, company: str) -> bool:
	"""Whether an account meets the filters of an account parameter of the action and is not disabled, so that a rule
	could name it there."""
	return (
		account is not None
		and not account.disabled
		and all(_holds(item, account, company) for item in parameter.filters)
	)


def account_fits(account: AccountInfo | None, company: str) -> bool:
	"""Whether an account meets the filters of one of the action's account parameters and is not disabled, so that a
	rule could name it."""
	return any(
		parameter_fits(parameter, account, company)
		for parameter in PARAMETERS
		if parameter.key in ACCOUNT_KEYS
	)


TAX_NAMES = {
	TaxKind.WAGE_TAX: "Wage tax",
	TaxKind.CHURCH_TAX: "Church tax",
	TaxKind.WAGE_SOLIDARITY_SURCHARGE: "Solidarity surcharge on wage tax",
	TaxKind.VAT: "VAT",
	TaxKind.CORPORATE_TAX: "Corporation tax",
	TaxKind.CORPORATE_SOLIDARITY_SURCHARGE: "Solidarity surcharge on corporation tax",
	TaxKind.LATE_PAYMENT_CHARGE: "Late payment charges",
	TaxKind.TRADE_TAX: "Trade tax",
}
"""The plain names of the taxes, for the remark of the voucher and the reasons of a decision."""
PERIOD_WORDS = {PeriodKind.SPECIAL_PREPAYMENT: "special prepayment {}", PeriodKind.DUE_DATE: "due {}"}


def describe_split(split: TaxSplit) -> str:
	"""The parts of a split as the remark of its voucher ends: each tax with its period and amount."""
	described = []
	for part, _role, amount in split.parts:
		period = part.period
		words = [TAX_NAMES[part.kind]]
		if period is not None:
			words.append(PERIOD_WORDS.get(period.kind, "{}").format(period.label))
		described.append(f"{' '.join(words)} {amount}")
	return ", ".join(described)


def accounts_of(parameters: Mapping[str, object]) -> dict[str, str]:
	"""The accounts the rule names, by the key of their parameter."""
	return {
		key: value
		for key in sorted(ACCOUNT_KEYS)
		if isinstance(value := parameters.get(key), str) and value.strip()
	}


def build_tax_payment(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""A debit of the tax office or the municipality, or a refund from it: a Bank Entry that debits, for a refund
	credits, the account of each tax its text names with that tax's amount, and the bank account with the whole. The
	preview names the accounts of the rule with root type Liability (`tax_accounts`), the only accounts of type Tax
	its voucher may post to."""
	accounts = accounts_of(parameters)

	def decide():
		result = match_tax_payment(
			context.row, accounts, context.settings.liability_accounts, context.liabilities
		)
		if not result.certain:
			return result, None
		split = result.value
		voucher_of = journal_voucher(context, parameters, split.posting)

		def with_parts(rule: Mapping[str, object]) -> dict[str, object] | None:
			voucher = voucher_of(rule)
			if voucher is not None:
				voucher["user_remark"] = f"{voucher['user_remark']}: {describe_split(split)}"
			return voucher

		return result, with_parts

	preview = build_preview(TAX_PAYMENT, context, parameters, decide)
	preview["tax_accounts"] = sorted(
		{account for account in accounts.values() if context.root_types.get(account) == "Liability"}
	)
	return preview


def _tax_office(settings: BankPostingSettings) -> Built:
	"""The rule of the tax office, recognised by the IBANs of the payees of the wage tax; the IBANs of the
	municipality and of the tax office's refunds are added to its condition and the accounts chosen before it is
	released."""
	ibans = tuple(
		iban for payee in settings.payees if WAGE_TAX_ROLE in payee.account_roles for iban in payee.ibans
	)
	if settings.liability_account(WAGE_TAX_ROLE) is None or not ibans:
		return ("liabilities",)
	return StarterContent(TAX_PAYMENT, (StarterCondition("counterparty_iban", ONE_OF, unique_lines(ibans)),))


def _suggests(
	voucher: Mapping[str, object], settings: BankPostingSettings, others: frozenset[str] | None
) -> bool:
	lines = voucher.get("lines")
	parties = isinstance(lines, list | tuple) and any(
		isinstance(line, Mapping) and line.get("party") for line in lines
	)
	roles = {
		settings.transit_account,
		settings.fee_expense_account,
		settings.interest_income_account,
		*(item.account for item in settings.liability_accounts),
	}
	infos = voucher.get("account_infos")
	return (
		others is not None
		and len(others) > 1
		and not parties
		and not others & roles
		and isinstance(infos, Mapping)
		and all(account_fits(infos.get(account), settings.company) for account in others)
	)


ACTION = PackAction(
	TAX_PAYMENT,
	build_tax_payment,
	PARAMETERS,
	title="Tax office and municipality",
	summary="A debit of the tax office or the municipality, or a refund from it: a Bank Entry on the date of the row "
	"that splits the amount over the accounts of the taxes its text names, by tax and period, reconciled with the "
	"row.",
	what="taxes, {debit} against {credit}",
	starter=(
		StarterEntry(
			"tax_office",
			"Tax office and municipality",
			f"Taxes, {SOURCE}",
			_tax_office,
			replaces=("wage_tax",),
		),
	),
	suggests=_suggests,
)
"""Payments to and refunds from the tax office and the municipality, split by the taxes, periods and amounts their
text names: the tax office collects several taxes in one debit."""
