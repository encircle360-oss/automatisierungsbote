"""The action `bank.liability_payment`: the payment of posted liabilities, such as wage tax, social security
contributions and net wages, as a Bank Entry that debits each liability account it pays."""

from collections.abc import Mapping
from dataclasses import replace

from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.packs.accounting.actions.parts import (
	EQUALS,
	ONE_OF,
	PATTERN,
	SOURCE,
	Built,
	PackAction,
	StarterCondition,
	StarterContent,
	StarterEntry,
	unique_lines,
)
from automatisierungsbote.packs.accounting.liabilities import match_liability_payment
from automatisierungsbote.packs.accounting.normalise import is_unknown
from automatisierungsbote.packs.accounting.plans import REMARK, Context, build_preview, journal_voucher
from automatisierungsbote.packs.accounting.reading import sepa_identifier
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

LIABILITY_PAYMENT = "bank.liability_payment"
PARAMETERS = (
	Parameter(
		"propose_nearest",
		ParameterType.CHECK,
		"Propose the Nearest Liability",
		"A payment that matches no open liability exactly is proposed against the nearest open liability of its "
		"payee, with the difference, for a person to confirm; it is never posted automatically.",
	),
	Parameter(
		"creditor_id_from_description",
		ParameterType.CHECK,
		"Creditor ID From the Description",
		"A row without a creditor ID of its own is matched to the payees by the creditor ID after CRED in its "
		"description.",
	),
	REMARK,
)


def build_liability_payment(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""The payment of posted liabilities: a Bank Entry that debits each liability account, with its party where it
	has one, and credits the bank's ledger account. The preview names the liability accounts of the settings with
	root type Liability (`liability_accounts`), the only accounts of type Tax its voucher may debit.

	`propose_nearest` has a payment that matches no liability exactly proposed against the nearest one, as a voucher
	that is only ever proposed; `creditor_id_from_description` reads the creditor id of a row without one from the tag
	`CRED` of its description, as the fact `creditor_id` does."""

	row = context.row
	if parameters.get("creditor_id_from_description") is True and is_unknown(row.creditor_id):
		row = replace(row, creditor_id=sepa_identifier("CRED", row.text))
	proposal_only = False

	def decide():
		nonlocal proposal_only
		result = match_liability_payment(
			row,
			context.liabilities,
			context.settings.payees,
			propose_nearest=parameters.get("propose_nearest") is True,
		)
		if not result.certain:
			return result, None
		proposal_only = result.value.posting.proposal_only
		return result, journal_voucher(context, parameters, result.value.posting)

	preview = build_preview(LIABILITY_PAYMENT, context, parameters, decide)
	preview["proposal_only"] = proposal_only
	preview["liability_accounts"] = sorted(
		{
			item.account
			for item in context.settings.liability_accounts
			if context.root_types.get(item.account) == "Liability"
		}
	)
	return preview


WAGE_MARKER = "gehalt|lohn"
"""What the description of a payout of net wages must contain, so that a reimbursement of expenses to the same
person is never taken for the salary."""
NEAREST = {"propose_nearest": True}
"""The parameters of the starter rules of net wages and social security: a payout that differs from the posted
liability is proposed against the nearest one."""


def _liability(role: str, marker: str | None = None, parameters: Mapping[str, object] | None = None):
	def build(settings: BankPostingSettings) -> Built:
		mine = [payee for payee in settings.payees if role in payee.account_roles]
		ibans = tuple(iban for payee in mine for iban in payee.ibans)
		if settings.liability_account(role) is None or not ibans:
			return ("liabilities",)
		first = [
			StarterCondition("direction", EQUALS, "withdrawal"),
			StarterCondition("counterparty_iban", ONE_OF, unique_lines(ibans)),
		]
		if marker:
			first.append(StarterCondition("description", PATTERN, marker))
		conditions = tuple(first)
		creditor_ids = tuple(item for payee in mine for item in payee.creditor_ids)
		if parameters and parameters.get("creditor_id_from_description") and creditor_ids:
			conditions += (
				StarterCondition("direction", EQUALS, "withdrawal", 2),
				StarterCondition("creditor_id", ONE_OF, unique_lines(creditor_ids), 2),
			)
		return StarterContent(LIABILITY_PAYMENT, conditions, dict(parameters) if parameters else None)

	return build


def _starter(
	case: str,
	title: str,
	remark: str,
	marker: str | None = None,
	parameters: Mapping[str, object] | None = None,
) -> StarterEntry:
	"""The starter rule of the liabilities whose role is the case."""
	return StarterEntry(case, title, f"{remark}, {SOURCE}", _liability(case, marker, parameters), role=case)


def _suggests(
	voucher: Mapping[str, object], settings: BankPostingSettings, others: frozenset[str] | None
) -> bool:
	return others is not None and others <= {item.account for item in settings.liability_accounts}


ACTION = PackAction(
	LIABILITY_PAYMENT,
	build_liability_payment,
	PARAMETERS,
	title="Payment of liabilities",
	summary="The payment of posted liabilities: a Bank Entry on the date of the row that debits each liability "
	"account it pays, with its party where it has one, and credits the bank account, reconciled with the row.",
	what="payment of liabilities, {debit} against {credit}",
	starter=(
		_starter("wage_tax", "Wage tax", "Wage tax"),
		_starter(
			"social_security",
			"Social security contributions",
			"Social security contributions",
			parameters=NEAREST | {"creditor_id_from_description": True},
		),
		_starter("net_wages", "Net wages", "Net wages", WAGE_MARKER, NEAREST),
	),
	suggests=_suggests,
)
