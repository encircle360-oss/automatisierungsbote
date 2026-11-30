"""The action `bank.liability_payment`: the payment of posted liabilities, such as wage tax, social security
contributions and net wages, as a Bank Entry that debits each liability account it pays."""

from collections.abc import Mapping

from automatisierungsbote.packs.accounting.actions.parts import (
	EQUALS,
	ONE_OF,
	SOURCE,
	Built,
	PackAction,
	StarterCondition,
	StarterContent,
	StarterEntry,
	unique_lines,
)
from automatisierungsbote.packs.accounting.liabilities import match_liability_payment
from automatisierungsbote.packs.accounting.plans import REMARK, Context, build_preview, journal_voucher
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

LIABILITY_PAYMENT = "bank.liability_payment"


def build_liability_payment(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""The payment of posted liabilities: a Bank Entry that debits each liability account, with its party where it
	has one, and credits the bank's ledger account. The preview names the liability accounts of the settings with
	root type Liability (`liability_accounts`), the only accounts of type Tax its voucher may debit."""

	def decide():
		result = match_liability_payment(context.row, context.liabilities, context.settings.payees)
		if not result.certain:
			return result, None
		return result, journal_voucher(context, parameters, result.value.posting)

	preview = build_preview(LIABILITY_PAYMENT, context, parameters, decide)
	preview["liability_accounts"] = sorted(
		{
			item.account
			for item in context.settings.liability_accounts
			if context.root_types.get(item.account) == "Liability"
		}
	)
	return preview


def _liability(role: str):
	def build(settings: BankPostingSettings) -> Built:
		ibans = tuple(
			iban for payee in settings.payees if role in payee.account_roles for iban in payee.ibans
		)
		if settings.liability_account(role) is None or not ibans:
			return ("liabilities",)
		return StarterContent(
			LIABILITY_PAYMENT,
			(
				StarterCondition("direction", EQUALS, "withdrawal"),
				StarterCondition("counterparty_iban", ONE_OF, unique_lines(ibans)),
			),
		)

	return build


def _starter(case: str, title: str, remark: str) -> StarterEntry:
	"""The starter rule of the liabilities whose role is the case."""
	return StarterEntry(case, title, f"{remark}, {SOURCE}", _liability(case), role=case)


def _suggests(
	voucher: Mapping[str, object], settings: BankPostingSettings, others: frozenset[str] | None
) -> bool:
	return others is not None and others <= {item.account for item in settings.liability_accounts}


ACTION = PackAction(
	LIABILITY_PAYMENT,
	build_liability_payment,
	(REMARK,),
	title="Payment of liabilities",
	summary="The payment of posted liabilities: a Bank Entry on the date of the row that debits each liability "
	"account it pays, with its party where it has one, and credits the bank account, reconciled with the row.",
	what="payment of liabilities, {debit} against {credit}",
	starter=(
		_starter("wage_tax", "Wage tax", "Wage tax"),
		_starter("social_security", "Social security contributions", "Social security contributions"),
		_starter("net_wages", "Net wages", "Net wages"),
	),
	suggests=_suggests,
)
