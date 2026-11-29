"""Bank fees and interest: rows the account's own bank books on the account, recognised by the bank transaction code
or by configured phrases of the text. Neither carries tax; interest is only ever proposed."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from automatisierungsbote.packs.accounting.normalise import (
	is_unknown,
	normalise_amount,
	normalise_iban,
	normalise_identifier,
	normalise_text,
	reference_appears,
	same,
)
from automatisierungsbote.packs.accounting.records import BankRow
from automatisierungsbote.packs.accounting.results import (
	Code,
	Posting,
	PostingLine,
	Reason,
	Result,
	Role,
	Side,
	certain,
	not_applicable,
	not_certain,
	reason,
)
from automatisierungsbote.packs.accounting.shared import amount_of, booking_date_of, currency_of


class ChargeKind(StrEnum):
	FEE = "fee"
	INTEREST = "interest"


@dataclass(frozen=True)
class ChargeSettings:
	"""What marks a fee or interest on one own account: the most a row of each may be, the bank transaction codes and
	the phrases of the text (matched as whole tokens, ignoring case), and how the account's own bank appears as the
	counterparty. A row that names no counterparty is accepted only when `accept_unknown_counterparty` is set."""

	account: str
	max_fee: Decimal
	max_interest: Decimal
	fee_codes: tuple[str, ...] = ()
	interest_codes: tuple[str, ...] = ()
	fee_phrases: tuple[str, ...] = ()
	interest_phrases: tuple[str, ...] = ()
	bank_names: tuple[str, ...] = ()
	bank_ibans: tuple[str, ...] = ()
	accept_unknown_counterparty: bool = False


@dataclass(frozen=True)
class Charge:
	kind: ChargeKind
	posting: Posting


def _evidence(row: BankRow, codes: tuple[str, ...], phrases: tuple[str, ...]) -> tuple[str, ...]:
	code = normalise_identifier(row.bank_transaction_code)
	found = []
	if code is not None and code in {normalise_identifier(item) for item in codes}:
		found.append("code")
	if any(reference_appears(phrase, row.text) for phrase in phrases):
		found.append("text")
	return tuple(found)


def _counterparty(row: BankRow, settings: ChargeSettings) -> Reason:
	"""Why the counterparty is or is not the account's own bank."""
	if not is_unknown(row.counterparty_iban):
		iban = normalise_iban(row.counterparty_iban)
		if iban is None:
			return reason(Code.FIELD_INVALID, field="counterparty_iban")
		known = {normalise_iban(item) for item in settings.bank_ibans}
		return (
			reason(Code.COUNTERPARTY_IS_OWN_BANK, by="iban")
			if iban in known
			else reason(Code.COUNTERPARTY_NOT_OWN_BANK)
		)
	if not is_unknown(row.counterparty_name):
		name = (normalise_text(row.counterparty_name) or "").casefold()
		known_names = {(normalise_text(item) or "").casefold() for item in settings.bank_names} - {""}
		return (
			reason(Code.COUNTERPARTY_IS_OWN_BANK, by="name")
			if name in known_names
			else reason(Code.COUNTERPARTY_NOT_OWN_BANK)
		)
	if settings.accept_unknown_counterparty is True:
		return reason(Code.COUNTERPARTY_IS_OWN_BANK, by="no_counterparty")
	return reason(Code.FIELD_UNKNOWN, field="counterparty")


def classify_charge(row: BankRow, settings: ChargeSettings) -> Result[Charge]:
	"""Whether a row is a bank fee or interest, and the posting it needs.

	A fee is a withdrawal, interest a deposit. The kind follows from the bank transaction code or a phrase of the
	text; evidence for both kinds is not certain, evidence for neither is not applicable. The counterparty must be
	the account's own bank, and the amount at most the bound of its kind. A fee posts to the fee expense account,
	interest to the interest income account; an interest posting is marked as a proposal only."""
	if not same(row.account, settings.account):
		return not_certain(reason(Code.SETTING_INVALID, setting="account"))
	if is_unknown(row.bank_transaction_code) and is_unknown(row.text):
		return not_certain(reason(Code.FIELD_UNKNOWN, field="bank_transaction_code,text"))
	fee = _evidence(row, settings.fee_codes, settings.fee_phrases)
	interest = _evidence(row, settings.interest_codes, settings.interest_phrases)
	if fee and interest:
		return not_certain(reason(Code.FEE_AND_INTEREST))
	if not fee and not interest:
		return not_applicable(reason(Code.NOT_FEE_OR_INTEREST))
	kind = ChargeKind.FEE if fee else ChargeKind.INTEREST
	evidence = reason(Code.BANK_FEE if fee else Code.INTEREST, by=fee or interest)
	amount = amount_of(row)
	if isinstance(amount, Reason):
		return not_certain(evidence, amount)
	currency = currency_of(row)
	if isinstance(currency, Reason):
		return not_certain(evidence, currency)
	posting_date = booking_date_of(row)
	if isinstance(posting_date, Reason):
		return not_certain(evidence, posting_date)
	failed: list[Reason] = []
	counterparty = _counterparty(row, settings)
	if counterparty.code != Code.COUNTERPARTY_IS_OWN_BANK:
		failed.append(counterparty)
	if (kind == ChargeKind.FEE) != (amount < 0):
		failed.append(reason(Code.DIRECTION_DOES_NOT_FIT, kind=kind, amount=amount))
	bound = normalise_amount(settings.max_fee if kind == ChargeKind.FEE else settings.max_interest)
	if bound is None or bound <= 0:
		failed.append(reason(Code.SETTING_INVALID, setting=f"max_{kind}"))
	elif abs(amount) > bound:
		failed.append(reason(Code.AMOUNT_ABOVE_BOUND, amount=abs(amount), bound=bound))
	if failed:
		return not_certain(evidence, *failed)
	value = abs(amount)
	if kind == ChargeKind.FEE:
		lines = (
			PostingLine(Role.FEE_EXPENSE, Side.DEBIT, value),
			PostingLine(Role.BANK, Side.CREDIT, value, qualifier=row.account),
		)
		return certain(Charge(kind, Posting(posting_date, currency, lines)), evidence, counterparty)
	lines = (
		PostingLine(Role.BANK, Side.DEBIT, value, qualifier=row.account),
		PostingLine(Role.INTEREST_INCOME, Side.CREDIT, value),
	)
	posting = Posting(posting_date, currency, lines, proposal_only=True)
	return certain(Charge(kind, posting), evidence, counterparty, reason(Code.PROPOSAL_ONLY))
