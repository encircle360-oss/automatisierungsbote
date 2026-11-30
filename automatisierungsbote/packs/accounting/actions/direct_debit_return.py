"""The action `bank.direct_debit_return`: a returned direct debit, recognised and only ever proposed. With a clearing
account in the rule and a text that names the collection and the fee, the proposal debits the collection to the
clearing account and the fee to the fee expense account; otherwise it proposes no voucher and says why
(`returns.classify_return`)."""

from collections.abc import Mapping

from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.packs.accounting.actions.account_posting import ACCOUNT_FILTERS
from automatisierungsbote.packs.accounting.actions.parts import (
	EQUALS,
	PATTERN,
	SOURCE,
	Built,
	PackAction,
	StarterCondition,
	StarterContent,
	StarterEntry,
)
from automatisierungsbote.packs.accounting.plans import (
	REMARK,
	Context,
	Unresolved,
	build_preview,
	journal_voucher,
	ledger,
)
from automatisierungsbote.packs.accounting.results import Role
from automatisierungsbote.packs.accounting.returns import classify_return
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

DIRECT_DEBIT_RETURN = "bank.direct_debit_return"
RETURN_PATTERN = "retoure|rücklast|ruecklast|rückbelast|rueckbelast|returned direct debit"
"""What the transaction type or the description of a returned direct debit contains."""
PARAMETERS = (
	Parameter(
		"account",
		ParameterType.LINK,
		"Clearing Account",
		"The account the returned collection is proposed on, such as an account of items passed through; empty, the "
		"row is recognised as a return and left to a person without a voucher.",
		document_type="Account",
		filters=ACCOUNT_FILTERS,
	),
	REMARK,
)


def build_direct_debit_return(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""The proposal for a returned direct debit: a Bank Entry that debits the collection to the clearing account and
	the fee to the fee expense account and credits the bank, never posted without a person."""
	row = context.row
	try:
		bank_ledger = ledger(context, Role.BANK, row.account)
	except Unresolved:
		bank_ledger = None

	def decide():
		result = classify_return(
			row, parameters.get("account"), context.linked_accounts, context.settings.company, bank_ledger
		)
		if not result.certain:
			return result, None
		return result, journal_voucher(context, parameters, result.value)

	preview = build_preview(DIRECT_DEBIT_RETURN, context, parameters, decide)
	preview["proposal_only"] = True
	return preview


def _returns(settings: BankPostingSettings) -> Built:
	return StarterContent(
		DIRECT_DEBIT_RETURN,
		(
			StarterCondition("direction", EQUALS, "withdrawal"),
			StarterCondition("transaction_type", PATTERN, RETURN_PATTERN),
			StarterCondition("direction", EQUALS, "withdrawal", group=2),
			StarterCondition("description", PATTERN, RETURN_PATTERN, group=2),
		),
	)


ACTION = PackAction(
	DIRECT_DEBIT_RETURN,
	build_direct_debit_return,
	PARAMETERS,
	title="Returned direct debit, proposed only",
	summary="A returned direct debit: recognised and only ever proposed, as a Bank Entry on the date of the row that "
	"debits the returned collection to the clearing account and the return fee to the fee expense account and "
	"credits the bank account, when the text names both amounts.",
	what="returned direct debit, {debit} against {credit}",
	starter=(
		StarterEntry(
			"direct_debit_return",
			"Returned direct debits, proposed only",
			f"Returned direct debit, {SOURCE}",
			_returns,
		),
	),
)
