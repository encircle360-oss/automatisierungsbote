"""The action `bank.interest`: interest credited by the bank, as a Bank Entry from the interest income account to the
bank's ledger account, only ever proposed."""

from collections.abc import Mapping

from automatisierungsbote.packs.accounting.actions.charge import (
	CHARGE_PARAMETERS,
	build_charge,
	charge_starter,
)
from automatisierungsbote.packs.accounting.actions.parts import SOURCE, PackAction, StarterEntry
from automatisierungsbote.packs.accounting.charges import ChargeKind
from automatisierungsbote.packs.accounting.plans import Context
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

INTEREST = "bank.interest"
INTEREST_PHRASES = ("Zinsen", "Habenzinsen", "Zinsgutschrift", "Interest")
MAX_INTEREST = 1000
"""The bound of interest in the starter rule, in the currency of the row: a parameter a manager reviews before
release."""
INTEREST_PATTERN = "zins|interest"
"""What the description must contain for the starter rule to match; the action then reads the phrases as whole
tokens."""


def build_interest(context: Context, parameters: Mapping[str, object]) -> dict[str, object]:
	"""Interest: a Bank Entry from the interest income account to the bank's ledger account, without tax lines and
	only ever proposed. The parameters are those of a fee."""
	return build_charge(INTEREST, ChargeKind.INTEREST, context, parameters)


def _suggests(
	voucher: Mapping[str, object], settings: BankPostingSettings, others: frozenset[str] | None
) -> bool:
	return bool(settings.interest_income_account) and others == {settings.interest_income_account}


ACTION = PackAction(
	INTEREST,
	build_interest,
	CHARGE_PARAMETERS,
	title="Interest",
	summary="Interest: a Bank Entry on the date of the row that debits the bank account and credits the interest "
	"income account, reconciled with the row; only ever proposed.",
	what="interest, {debit} against {credit}",
	starter=(
		StarterEntry(
			"interest",
			"Interest, proposed only",
			f"Interest, {SOURCE}",
			charge_starter(
				INTEREST,
				"interest_income_account",
				"deposit",
				INTEREST_PATTERN,
				INTEREST_PHRASES,
				MAX_INTEREST,
			),
		),
	),
	suggests=_suggests,
)
