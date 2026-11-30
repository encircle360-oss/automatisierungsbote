"""Open money in transit: the legs of transfers between own accounts that the app posted through the transit account
and whose other leg is not posted, beside the balance of the transit account in the general ledger.

The site reads the legs of the executed decisions of the action `bank.transfer_leg`, each with its row and the lines
its voucher left on the transit account (`PostedLeg`), and the sums of the transit account up to each date asked
about: of all its lines, and of the lines of vouchers that a decision of the app made (`Balance`). Everything else is
decided here, without Frappe:

- A leg is **posted** on a day when the lines of its voucher on the transit account up to that day do not add up to
  zero: a voucher that was cancelled has no lines left, or lines that take it back on the day of the cancellation.
- A posted leg is **open** unless the pack's own pairing (`actions.transfer_leg.pair_leg`) finds its other leg among the other legs
  posted on that day: a leg alone, a leg whose other leg was posted by hand, and a leg the pairing cannot settle stay
  open.
- Per day and currency the rows say: the open legs (their lines added up with `transfers.open_transit_balance`), what
  was posted to the transit account by hand or by something else than a decision of the app, the balance of the
  transit account in the general ledger, and the difference that neither explains. A difference is shown as such."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from automatisierungsbote.packs.accounting.actions.transfer_leg import pair_leg
from automatisierungsbote.packs.accounting.records import BankRow, OwnAccount
from automatisierungsbote.packs.accounting.results import Posting, PostingLine, Role, Side
from automatisierungsbote.packs.accounting.settings import BankPostingSettings
from automatisierungsbote.packs.accounting.shared import window_of, within
from automatisierungsbote.packs.accounting.transfers import open_transit_balance

OPEN_LEG = "Open leg"
OPEN_LEGS = "Open legs"
BY_HAND = "Posted by hand or by something else"
LEDGER = "Balance in the general ledger"
DIFFERENCE = "Difference"
WITHDRAWAL, DEPOSIT = "Withdrawal", "Deposit"
TEXTS = (OPEN_LEG, OPEN_LEGS, BY_HAND, LEDGER, DIFFERENCE, WITHDRAWAL, DEPOSIT)
"""Every English text of the rows, for the test of the translations."""


class TransitError(ValueError):
	"""A line of the transit account that cannot be added up exactly."""


@dataclass(frozen=True)
class LedgerEntry:
	"""One line of the general ledger on the transit account: its date, its currency, its debit and its credit."""

	posting_date: date
	currency: str
	debit: Decimal
	credit: Decimal


@dataclass(frozen=True)
class PostedLeg:
	"""A leg of a transfer that a decision of the app posted: the decision, the row, the voucher and the lines the
	voucher left on the transit account, a take-back of a cancellation included."""

	decision: str
	row: BankRow
	voucher_type: str
	voucher: str
	entries: tuple[LedgerEntry, ...]


@dataclass(frozen=True)
class Balance:
	"""The sums of the transit account up to a day in one currency, debit positive: of all its lines in the general
	ledger, and of those of vouchers that a decision of the app made."""

	on: date
	currency: str
	ledger: Decimal
	by_decisions: Decimal


@dataclass(frozen=True)
class OpenLeg:
	"""A posted leg whose other leg is not posted on the day asked about: its amount on the transit account, debit
	positive, the day its first line was posted, and how many days it has been open."""

	leg: PostedLeg
	currency: str
	amount: Decimal
	posted_on: date
	days_open: int


def postings(entries: Iterable[LedgerEntry]) -> tuple[Posting, ...]:
	"""The lines of the transit account as postings of the pack, one line per side, so that the pack adds them up."""
	return tuple(
		Posting(
			entry.posting_date,
			entry.currency,
			(
				PostingLine(Role.TRANSIT, Side.DEBIT, entry.debit),
				PostingLine(Role.TRANSIT, Side.CREDIT, entry.credit),
			),
		)
		for entry in entries
	)


def transit_sums(entries: Iterable[LedgerEntry], on: date) -> dict[str, Decimal]:
	"""The lines of the transit account up to a day added up per currency by the pack, debit positive."""
	result = open_transit_balance(postings(entries), on)
	if not result.certain:
		raise TransitError("a line of the transit account cannot be read exactly")
	return dict(result.value)


def _posted(legs: Sequence[PostedLeg], on: date) -> list[tuple[PostedLeg, dict[str, Decimal]]]:
	found = []
	for leg in legs:
		sums = {currency: amount for currency, amount in transit_sums(leg.entries, on).items() if amount}
		if sums:
			found.append((leg, sums))
	return found


def open_legs(
	legs: Sequence[PostedLeg], own_accounts: tuple[OwnAccount, ...], settings: BankPostingSettings, on: date
) -> tuple[OpenLeg, ...]:
	"""The legs posted on a day whose other leg the pack's pairing does not find among the other legs posted on that
	day, by the day they were posted and the name of their row."""
	posted = _posted(legs, on)
	window = window_of(settings.window_days)
	found = []
	for leg, sums in posted:
		pool = tuple(
			other.row
			for other, _sums in posted
			if other is not leg
			and (not isinstance(window, int) or within(leg.row, other.row, window) is not False)
		)
		result = pair_leg(leg.row, own_accounts, pool, settings)
		if result.certain and result.value.mirror is not None:
			continue
		first = min(entry.posting_date for entry in leg.entries if entry.posting_date <= on)
		found += [
			OpenLeg(leg, currency, amount, first, (on - first).days)
			for currency, amount in sorted(sums.items())
		]
	return tuple(sorted(found, key=lambda item: (item.posted_on, item.leg.row.key, item.currency)))


def _leg_row(item: OpenLeg, translate: Callable[[str], str]) -> dict[str, object]:
	return {
		"line": translate(OPEN_LEG),
		"date": item.posted_on,
		"bank_transaction": item.leg.row.key,
		"bank_account": item.leg.row.account,
		"direction": translate(WITHDRAWAL if item.amount > 0 else DEPOSIT),
		"amount": item.amount,
		"currency": item.currency,
		"days_open": item.days_open,
		"voucher_type": item.leg.voucher_type,
		"voucher": item.leg.voucher,
		"decision": item.leg.decision,
	}


def _summary(
	on: date,
	open_items: Sequence[OpenLeg],
	balances: Mapping[str, Balance],
	translate: Callable[[str], str],
) -> list[dict[str, object]]:
	opened = transit_sums((entry for item in open_items for entry in item.leg.entries), on)
	rows = []
	for currency in sorted(set(opened) | set(balances)):
		balance = balances.get(currency, Balance(on, currency, Decimal(0), Decimal(0)))
		legs = opened.get(currency, Decimal(0))
		by_hand = balance.ledger - balance.by_decisions
		for label, amount in (
			(OPEN_LEGS, legs),
			(BY_HAND, by_hand),
			(LEDGER, balance.ledger),
			(DIFFERENCE, balance.ledger - legs - by_hand),
		):
			rows.append({"line": translate(label), "date": on, "amount": amount, "currency": currency})
	return rows


def transit_rows(
	key_date: date,
	month_ends: Iterable[date],
	legs: Sequence[PostedLeg],
	balances: Iterable[Balance],
	own_accounts: tuple[OwnAccount, ...],
	settings: BankPostingSettings,
	translate: Callable[[str], str],
) -> list[dict[str, object]]:
	"""The rows of the report: each leg open on the key date, then for the key date and each month end the open legs,
	what was posted by hand or otherwise, the balance of the general ledger and the difference, per currency."""
	by_day: dict[date, dict[str, Balance]] = {}
	for balance in balances:
		by_day.setdefault(balance.on, {})[balance.currency] = balance
	at_key = open_legs(legs, own_accounts, settings, key_date)
	rows = [_leg_row(item, translate) for item in at_key]
	rows += _summary(key_date, at_key, by_day.get(key_date, {}), translate)
	for day in sorted(set(month_ends) - {key_date}):
		rows += _summary(day, open_legs(legs, own_accounts, settings, day), by_day.get(day, {}), translate)
	return rows
