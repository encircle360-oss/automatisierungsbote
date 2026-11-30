"""The action `bank.fee`: a fee the bank charges, as a Bank Entry from the bank's ledger account to the fee expense
account."""

from collections.abc import Mapping

from automatisierungsbote.packs.accounting.actions.charge import (
	CHARGE_PARAMETERS,
	build_charge,
	charge_starter,
)
from automatisierungsbote.packs.accounting.actions.interest import INTEREST_PHRASES
from automatisierungsbote.packs.accounting.actions.parts import (
	EQUALS,
	SOURCE,
	PackAction,
	StarterCondition,
	StarterEntry,
)
from automatisierungsbote.packs.accounting.charges import ChargeKind
from automatisierungsbote.packs.accounting.plans import Context
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

FEE = "bank.fee"
FEE_PHRASES = (
	"Kontoführung",
	"Kontoführungsentgelt",
	"Kontoführungsentgelte",
	"Kontoführungsgebühr",
	"Kontoführungsgebühren",
	"Entgelt",
	"Entgelte",
	"Postenentgelt",
	"Postenentgelte",
	"Gebühr",
	"Gebühren",
	"Abschluss",
	"Rechnungsabschluss",
	"Abschlussposten",
	"Kontoabschluss",
	"Account fee",
)
"""The words of a fee. German banks book their periodic fees as the closing of the account ("Abschluss",
"Rechnungsabschluss"); such a closing can hold debit interest as well, which the manager checks before the release
(see the documentation of the starter rules)."""
DEBIT_INTEREST_PHRASES = ("Sollzinsen", "Überziehungszinsen", "Zins")
"""The words of interest that leave a row of the fee rule to a person, with those of interest: a closing that names its
interest is no fee alone."""
MAX_FEE = 100
"""The bound of a fee in the starter rule, in the currency of the row: a parameter a manager reviews before release."""
FEE_PATTERN = "kontoführung|entgelt|gebühr|account fee|abschluss[^a-zäöüß]|abschluss$|abschlussposten"
"""What the description must contain for the starter rule to match; the action then reads the phrases as whole
tokens. A closing ends its word, so that a final payment ("Abschlusszahlung") is no fee."""


def build_fee(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""A bank fee: a Bank Entry from the bank's ledger account to the fee expense account, without tax lines. The
	parameters give the bank transaction codes (`codes`), the phrases of the text (`phrases`), the phrases of interest
	that leave a row to a person (`other_phrases`), the largest fee (`max_amount`) and whether a row without a
	counterparty is the bank's own (`accept_unknown_counterparty`)."""
	return build_charge(FEE, ChargeKind.FEE, context, parameters)


def _suggests(
	voucher: Mapping[str, object], settings: BankPostingSettings, others: frozenset[str] | None
) -> bool:
	return bool(settings.fee_expense_account) and others == {settings.fee_expense_account}


ACTION = PackAction(
	FEE,
	build_fee,
	CHARGE_PARAMETERS,
	title="Bank fee",
	summary="A bank fee: a Bank Entry on the date of the row that debits the fee expense account and credits the bank "
	"account, reconciled with the row.",
	what="bank fee, {debit} against {credit}",
	starter=(
		StarterEntry(
			"fee",
			"Bank fees",
			f"Bank fee, {SOURCE}",
			charge_starter(
				FEE,
				"fee_expense_account",
				"withdrawal",
				FEE_PATTERN,
				FEE_PHRASES,
				MAX_FEE,
				INTEREST_PHRASES + DEBIT_INTEREST_PHRASES,
				(StarterCondition("direct_debit_return", EQUALS, "no"),),
			),
		),
	),
	suggests=_suggests,
)
