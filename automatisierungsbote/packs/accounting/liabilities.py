"""Payments against posted liabilities, such as wage tax, social security, a VAT prepayment or net wages: the row
pays a configured payee exactly what one liability, or one period's set of the payee's liabilities, leaves open. A
rule may ask for a payment that matches nothing exactly to be proposed against the nearest open liability, which a
person then confirms."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from automatisierungsbote.packs.accounting.normalise import (
	is_unknown,
	months_of_phrases,
	normalise_amount,
	normalise_iban,
	normalise_identifier,
	normalise_period,
	periods,
	same,
)
from automatisierungsbote.packs.accounting.records import BankRow, OpenLiability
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


@dataclass(frozen=True)
class LiabilityPayee:
	"""Who is paid for which liabilities: an authority, a fund or an employee, recognised by an IBAN or a creditor
	id, for the liabilities of the given account roles, and only those of `party` when it is set."""

	account_roles: tuple[str, ...]
	ibans: tuple[str, ...] = ()
	creditor_ids: tuple[str, ...] = ()
	party: str | None = None


@dataclass(frozen=True)
class LiabilityPayment:
	liabilities: tuple[OpenLiability, ...]
	posting: Posting


def _payees(row: BankRow, payees: Iterable[LiabilityPayee]) -> list[LiabilityPayee] | Reason:
	iban = normalise_iban(row.counterparty_iban)
	if not is_unknown(row.counterparty_iban) and iban is None:
		return reason(Code.FIELD_INVALID, field="counterparty_iban")
	creditor = normalise_identifier(row.creditor_id)
	if iban is None and creditor is None:
		return reason(Code.FIELD_UNKNOWN, field="counterparty_iban,creditor_id")
	return [
		payee
		for payee in payees
		if (iban is not None and iban in {normalise_iban(item) for item in payee.ibans})
		or (creditor is not None and creditor in {normalise_identifier(item) for item in payee.creditor_ids})
	]


def _explanations(row: BankRow, payee: LiabilityPayee, pool: list[OpenLiability]) -> list[tuple[int, ...]]:
	"""Each open liability of the payee alone, and per period the set of all of them when it has more than one, by
	their positions in the pool: two equal liabilities are still two."""
	own = [
		index
		for index, liability in enumerate(pool)
		if same(liability.company, row.company)
		and any(same(liability.account_role, role) for role in payee.account_roles)
		and (payee.party is None or same(liability.party, payee.party))
		and (normalise_amount(liability.amount) or 0) > 0
		and normalise_period(liability.period) is not None
	]
	found = [(index,) for index in own]
	for period in sorted({normalise_period(pool[index].period) for index in own}):
		group = tuple(index for index in own if normalise_period(pool[index].period) == period)
		if len(group) > 1:
			found.append(group)
	return found


def _total(explanation: tuple[OpenLiability, ...]) -> Decimal:
	return sum((normalise_amount(liability.amount) for liability in explanation), Decimal(0))


def _payment(row: BankRow, posting_date: date, currency: str, explanation) -> LiabilityPayment:
	lines = [
		PostingLine(
			Role.LIABILITY,
			Side.DEBIT,
			normalise_amount(liability.amount),
			qualifier=liability.account_role,
			party=liability.party,
		)
		for liability in explanation
	]
	lines.append(PostingLine(Role.BANK, Side.CREDIT, _total(explanation), qualifier=row.account))
	return LiabilityPayment(tuple(explanation), Posting(posting_date, currency, tuple(lines)))


def _distance(explanation: tuple[OpenLiability, ...], paid: Decimal) -> Decimal:
	return abs(_total(explanation) - paid)


def _nearest(
	row: BankRow,
	posting_date: date,
	currency: str,
	explanations: list[tuple[OpenLiability, ...]],
	quoted: frozenset[str],
	paid: Decimal,
	hinted: frozenset[str] = frozenset(),
) -> Result[LiabilityPayment]:
	"""The payment against the one open liability nearest to the amount, only ever proposed: it pays the row's amount
	and leaves the difference open on the liability account, or puts it there. Not certain when the text quotes a
	period that has no open liability; when the nearest is further from the amount than its own amount, which is no
	explanation of the payment, such as what an earlier month left open while the liability of this one is not
	posted yet; or when no single liability is the nearest."""
	if quoted:
		in_period = [item for item in explanations if normalise_period(item[0].period) in quoted]
		if explanations and not in_period:
			return not_certain(
				reason(Code.PERIOD_MISMATCH, quoted=tuple(sorted(quoted))),
				candidates=tuple(_payment(row, posting_date, currency, item) for item in explanations),
			)
		explanations = in_period
	if not explanations:
		return not_certain(reason(Code.NO_LIABILITY_NEAR_AMOUNT, amount=paid))
	distance = min(_distance(item, paid) for item in explanations)
	tied = [item for item in explanations if _distance(item, paid) == distance]
	nearest = _told_apart(tied, hinted)
	candidates = tuple(_payment(row, posting_date, currency, item) for item in nearest)
	if all(distance >= _total(item) for item in nearest):
		return not_certain(reason(Code.NO_LIABILITY_NEAR_AMOUNT, amount=paid), candidates=candidates)
	equal = _oldest_of_equal(nearest) if all(len(item) == 1 for item in nearest) else None
	if equal is not None:
		nearest = [equal[0]]
	if len(nearest) > 1 or len(nearest[0]) > 1:
		return not_certain(reason(Code.NEAREST_LIABILITY_UNCLEAR, amount=paid), candidates=candidates)
	(liability,) = nearest[0]
	outstanding = normalise_amount(liability.amount)
	lines = (
		PostingLine(
			Role.LIABILITY, Side.DEBIT, paid, qualifier=liability.account_role, party=liability.party
		),
		PostingLine(Role.BANK, Side.CREDIT, paid, qualifier=row.account),
	)
	period = normalise_period(liability.period)
	return certain(
		LiabilityPayment((liability,), Posting(posting_date, currency, lines, proposal_only=True)),
		reason(
			Code.NEAREST_LIABILITY,
			amount=paid,
			outstanding=outstanding,
			difference=distance,
			period=period,
		),
		reason(Code.PROPOSAL_ONLY),
		*((equal[1],) if equal is not None else ()),
		reason(Code.PERIOD_MATCHES_REFERENCE, period=period)
		if quoted or (len(tied) > 1 and equal is None)
		else reason(Code.PERIOD_NOT_IN_REFERENCE),
	)


def _signature(explanation: tuple[OpenLiability, ...]) -> tuple[tuple[str, str, Decimal], ...]:
	"""What the voucher of an explanation posts: each liability's account role, party and amount."""
	return tuple(
		sorted(
			(str(item.account_role), item.party or "", normalise_amount(item.amount) or Decimal(0))
			for item in explanation
		)
	)


def _oldest_of_equal(
	explanations: list[tuple[OpenLiability, ...]],
) -> tuple[tuple[OpenLiability, ...], Reason] | None:
	"""The oldest of several explanations of different periods that post the same voucher, with the reason; None when
	they differ or two are of one period, which may be a liability posted twice. The voucher debits the liability
	account with the party and no period, and the general ledger counts a payment against the oldest open period of
	the party anyway, so paying identical liabilities in date order changes no balance and only says which period is
	settled."""
	periods_of = {normalise_period(item[0].period) for item in explanations}
	if (
		len(explanations) < 2
		or len(periods_of) != len(explanations)
		or len({_signature(item) for item in explanations}) != 1
	):
		return None
	oldest = min(explanations, key=lambda item: normalise_period(item[0].period) or "")
	period = normalise_period(oldest[0].period)
	return oldest, reason(Code.OLDEST_OF_EQUAL_LIABILITIES, count=len(explanations), period=period)


def _told_apart(
	explanations: list[tuple[OpenLiability, ...]], hinted: frozenset[str]
) -> list[tuple[OpenLiability, ...]]:
	"""Several explanations told apart by the month a phrase of the text names, where exactly one is of it; otherwise
	they stay as they are. A phrase only tells apart and never refuses: the month a liability is posted in may differ
	from the month the payer means, as for a payroll journal posted on the first day of the next month."""
	chosen = [item for item in explanations if normalise_period(item[0].period) in hinted]
	return chosen if len(explanations) > 1 and len(chosen) == 1 else explanations


def match_liability_payment(
	row: BankRow,
	liabilities: Iterable[OpenLiability],
	payees: Iterable[LiabilityPayee],
	*,
	propose_nearest: bool = False,
) -> Result[LiabilityPayment]:
	"""Whether a withdrawal pays exactly one posted liability, or one period's set of liabilities of one payee.

	The payee is recognised by the counterparty IBAN or the creditor id. The explanations are each open liability of
	the payee alone and, per period, the sum of all of the payee's open liabilities of that period. Certain when
	exactly one explanation equals the amount exactly and, if the text or a reference quotes a period, its period
	is one of them. The posting debits each liability account and credits the bank.

	With `propose_nearest`, a payment that no explanation matches exactly is proposed against the nearest open
	liability of its payees (`_nearest`); an exact match is certain as without it."""
	amount = amount_of(row)
	if isinstance(amount, Reason):
		return not_certain(amount)
	if amount > 0:
		return not_applicable(reason(Code.DIRECTION_DOES_NOT_FIT, amount=amount))
	currency = currency_of(row)
	if isinstance(currency, Reason):
		return not_certain(currency)
	posting_date = booking_date_of(row)
	if isinstance(posting_date, Reason):
		return not_certain(posting_date)
	matching = _payees(row, payees)
	if isinstance(matching, Reason):
		return not_certain(matching)
	if not matching:
		return not_applicable(reason(Code.COUNTERPARTY_NOT_A_PAYEE))
	pool = list(liabilities)
	positions: list[tuple[int, ...]] = []
	for payee in matching:
		positions += [item for item in _explanations(row, payee, pool) if item not in positions]
	explanations = [tuple(pool[index] for index in item) for item in positions]
	by_amount = [item for item in explanations if _total(item) == -amount]
	quoted = periods(row.text, row.reference, row.end_to_end_reference)
	hinted = frozenset() if quoted else months_of_phrases(posting_date, row.text)
	fitting = [item for item in by_amount if not quoted or normalise_period(item[0].period) in quoted]
	if by_amount and not fitting:
		return not_certain(
			reason(Code.PERIOD_MISMATCH, quoted=tuple(sorted(quoted))),
			candidates=tuple(_payment(row, posting_date, currency, item) for item in by_amount),
		)
	if not fitting and propose_nearest:
		return _nearest(row, posting_date, currency, explanations, quoted, -amount, hinted)
	fitting = _told_apart(fitting, hinted)
	if not fitting:
		return not_certain(
			reason(Code.NO_LIABILITY_MATCHES_AMOUNT, amount=-amount),
			candidates=tuple(_payment(row, posting_date, currency, item) for item in explanations),
		)
	equal = _oldest_of_equal(fitting)
	if equal is not None:
		fitting = [equal[0]]
	if len(fitting) > 1:
		return not_certain(
			reason(Code.SEVERAL_LIABILITIES_MATCH, count=len(fitting)),
			candidates=tuple(_payment(row, posting_date, currency, item) for item in fitting),
		)
	explanation = fitting[0]
	period = normalise_period(explanation[0].period)
	return certain(
		_payment(row, posting_date, currency, explanation),
		reason(
			Code.LIABILITY_MATCHED,
			roles=tuple(liability.account_role for liability in explanation),
			period=period,
			amount=-amount,
		),
		*((equal[1],) if equal is not None else ()),
		reason(Code.PERIOD_MATCHES_REFERENCE, period=period)
		if quoted or (len(by_amount) > 1 and equal is None and period in hinted)
		else reason(Code.PERIOD_NOT_IN_REFERENCE),
	)
