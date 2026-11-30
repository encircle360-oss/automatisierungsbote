"""What a row says for a rule made from its decision: which facts identify such a row, and which action of the pack a
voucher a person posted for it suggests.

Pure: the site reads the voucher in the form of a preview's voucher, the settings of its company and the ledger
account of the row's Bank Account (`site.suggest`)."""

from collections.abc import Mapping

from automatisierungsbote.core.registry import Identity
from automatisierungsbote.packs.accounting.plans import (
	FEE,
	INTEREST,
	INVOICE_PAYMENT,
	JOURNAL_ENTRY,
	LIABILITY_PAYMENT,
	PAYMENT_ENTRY,
	TRANSFER_LEG,
)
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

INVOICE_PAYMENTS = {("Sales Invoice", "Receive"), ("Purchase Invoice", "Pay")}


def _accounts(voucher: Mapping[str, object]) -> list[str]:
	lines = voucher.get("lines")
	if not isinstance(lines, list | tuple):
		return []
	return [
		line["account"]
		for line in lines
		if isinstance(line, Mapping) and isinstance(line.get("account"), str)
	]


def suggested_action(
	voucher: object, settings: BankPostingSettings | None, bank_ledger: str | None
) -> str | None:
	"""The action whose voucher has the form of this one: a Payment Entry received for a sales invoice or paid for a
	purchase invoice, or a Journal Entry between the ledger account of the bank and only the transit account, the fee
	expense account, the interest income account or liability accounts of the settings; None for anything else."""
	if not isinstance(voucher, Mapping) or settings is None:
		return None
	if voucher.get("doctype") == PAYMENT_ENTRY:
		kind = (voucher.get("invoice_doctype"), voucher.get("payment_type"))
		return INVOICE_PAYMENT if voucher.get("invoice") and kind in INVOICE_PAYMENTS else None
	if voucher.get("doctype") != JOURNAL_ENTRY or not bank_ledger:
		return None
	accounts = _accounts(voucher)
	others = {account for account in accounts if account != bank_ledger}
	if bank_ledger not in accounts or not others:
		return None
	for action, account in (
		(TRANSFER_LEG, settings.transit_account),
		(FEE, settings.fee_expense_account),
		(INTEREST, settings.interest_income_account),
	):
		if account and others == {account}:
			return action
	liabilities = {item.account for item in settings.liability_accounts}
	return LIABILITY_PAYMENT if others <= liabilities else None
