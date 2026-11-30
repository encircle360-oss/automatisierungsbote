"""What a row says for a rule made from its decision: which facts identify such a row, and which action of the pack a
voucher a person posted for it suggests.

Pure: the site reads the voucher in the form of a preview's voucher, the settings of its company and the ledger
account of the row's Bank Account (`site.suggest`)."""

from collections.abc import Mapping

from automatisierungsbote.core.registry import Identity, Suggestion
from automatisierungsbote.packs.accounting.actions import DECLARED
from automatisierungsbote.packs.accounting.plans import JOURNAL_ENTRY
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

IDENTITY = Identity(
	always=("direction", "counterparty_party_type"),
	first_of=(
		"counterparty_party",
		"counterparty_iban",
		"creditor_id",
		"mandate_reference",
		"counterparty_name",
	),
	suggested=("description",),
	name_from=("counterparty_name",),
)
"""A row is identified by its direction and its counterparty: the party whose Bank Account carries the counterparty's
IBAN or account number, with its party type, so that the rule still holds when the party's IBAN changes; else the
IBAN, else the creditor id, else the mandate reference, else the name. The party type is also tested where several
parties of one type share the IBAN. Its text changes from row to row and is only a suggestion; its amount, date and
references never identify it."""


def _accounts(voucher: Mapping[str, object]) -> list[str]:
	lines = voucher.get("lines")
	if not isinstance(lines, list | tuple):
		return []
	return [
		line["account"]
		for line in lines
		if isinstance(line, Mapping) and isinstance(line.get("account"), str)
	]


def _others(voucher: Mapping[str, object], bank_ledger: str | None) -> frozenset[str] | None:
	"""The accounts of a Journal Entry besides the ledger account of the bank, when it has both; None otherwise."""
	if voucher.get("doctype") != JOURNAL_ENTRY or not bank_ledger:
		return None
	accounts = _accounts(voucher)
	others = frozenset(account for account in accounts if account != bank_ledger)
	return others if bank_ledger in accounts and others else None


def suggestion(
	voucher: object, settings: BankPostingSettings | None, bank_ledger: str | None
) -> Suggestion | None:
	"""The first action, in the order of the actions, whose voucher has the form of this one, with the parameters it
	suggests: a Payment Entry received for a sales invoice or paid for a purchase invoice, a Journal Entry between the
	ledger account of the bank and only the transit account, the fee expense account, the interest income account or
	liability accounts of the settings, or one other account without a party, posted to that account; None for
	anything else."""
	if not isinstance(voucher, Mapping) or settings is None:
		return None
	others = _others(voucher, bank_ledger)
	action = next(
		(action for action in DECLARED if action.suggests and action.suggests(voucher, settings, others)),
		None,
	)
	if action is None:
		return None
	parameters = action.suggested_parameters(voucher, settings, others) if action.suggested_parameters else {}
	return Suggestion(action.name, dict(parameters))


def suggested_action(
	voucher: object, settings: BankPostingSettings | None, bank_ledger: str | None
) -> str | None:
	"""The name of the action of the `suggestion`."""
	found = suggestion(voucher, settings, bank_ledger)
	return found.action if found else None
