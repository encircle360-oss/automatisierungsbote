"""Proposals from history, pure: which earlier rows are of the same counterparty, what shape each of their bookings
had, and whether they agree enough to propose that shape for a row no other rule takes.

The same counterparty is the same direction on the same Bank Account of the same company, with the first known of
its IBAN, its account number and its name (`history_key`), never a mix, so that a name never stands in for an IBAN
the row names. The shape of a booking (`shape_of`) is a payment to or from one customer or supplier, or a Bank Entry
between the bank and one other account; a split, several vouchers or anything else has no shape and so is never
unanimous. The site reads the earlier rows and their vouchers (`site.load_context`); a voucher that was cancelled,
as an undone booking is, is not read.

`propose` takes the earlier bookings dated before the row and at most `max_age_days` before it, the latest `window`
of them, and proposes their shape when there are at least `min_history` and all have the same shape."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from automatisierungsbote.packs.accounting.normalise import is_unknown, normalise_amount, normalise_text
from automatisierungsbote.packs.accounting.reading import counterparty_identifier
from automatisierungsbote.packs.accounting.results import Code, Reason, Result, certain, not_certain, reason

PARTY, ACCOUNT = "party", "account"
NAME_IDENTIFIER = "name"
PARTY_TYPES = ("Customer", "Supplier")
"""The party types a payment from history is proposed for, as the payment to the party of an IBAN pays them."""
JOURNAL_ENTRY, PAYMENT_ENTRY = "Journal Entry", "Payment Entry"
MIN_HISTORY, WINDOW, MAX_AGE_DAYS = 2, 5, 400
"""The default thresholds: at least two earlier bookings, unanimous over the last five, none older than 400 days."""
LIMITS = {"min_history": (1, 20), "window": (1, 20), "max_age_days": (1, 3660)}
"""The values each threshold may take, both included."""


@dataclass(frozen=True)
class Shape:
	"""What an earlier booking was: a payment to or from a party (`party`), or a posting to one account (`account`)."""

	kind: str
	party_type: str | None = None
	party: str | None = None
	account: str | None = None


@dataclass(frozen=True)
class EarlierBooking:
	"""An earlier row of the counterparty that is reconciled: its name, its date, the submitted vouchers it is
	reconciled with, and their shape, None where they have none."""

	bank_transaction: str
	booking_date: date
	vouchers: tuple[tuple[str, str], ...]
	shape: Shape | None


@dataclass(frozen=True)
class Thresholds:
	min_history: int = MIN_HISTORY
	window: int = WINDOW
	max_age_days: int = MAX_AGE_DAYS


@dataclass(frozen=True)
class HistoryContext:
	"""What the site read for a row: the key of its counterparty (None where the row names none), the latest earlier
	bookings of that key, what the company knows the counterparty as (`reading.known_as`), whether it is on the stop
	list (None when not known), and the parties whose Bank Accounts carry its IBAN or account number."""

	key: tuple[str, str] | None
	bookings: tuple[EarlierBooking, ...]
	known_as: str | None = None
	stopped: bool | None = None
	master_parties: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Proposal:
	shape: Shape
	bookings: tuple[EarlierBooking, ...]


def history_key(values: Mapping[str, object]) -> tuple[str, str] | None:
	"""The counterparty of a row as the history knows it: its IBAN, else its account number (`reading.
	counterparty_identifier`), else its name without regard to case and runs of blanks; None for a row that names none
	of them, and for a row whose IBAN cannot be read, whose name then does not stand for the account it names."""
	identifier = counterparty_identifier(values)
	if identifier is not None:
		return identifier
	if not is_unknown(values.get("bank_party_iban")):
		return None
	name = normalise_text(values.get("bank_party_name"))
	return (NAME_IDENTIFIER, name.casefold()) if name else None


def _party_shape(party_type: object, party: object) -> Shape | None:
	if party_type in PARTY_TYPES and isinstance(party, str) and party:
		return Shape(PARTY, party_type, party)  # type: ignore[arg-type]
	return None


def shape_of(vouchers: Sequence[object], bank_ledger: str | None) -> Shape | None:
	"""The shape of the booking of an earlier row from its vouchers, in the form of a preview's voucher: exactly one,
	either a Payment Entry with a customer or supplier, or a Journal Entry of two lines, one on the ledger account of
	the row's bank and one on another account, with a customer or supplier as its party or without a party."""
	if len(vouchers) != 1 or not isinstance(vouchers[0], Mapping):
		return None
	voucher = vouchers[0]
	if voucher.get("doctype") == PAYMENT_ENTRY:
		return _party_shape(voucher.get("party_type"), voucher.get("party"))
	lines = voucher.get("lines")
	if voucher.get("doctype") != JOURNAL_ENTRY or not bank_ledger or not isinstance(lines, list | tuple):
		return None
	others = [line for line in lines if isinstance(line, Mapping) and line.get("account") != bank_ledger]
	if len(lines) != 2 or len(others) != 1 or not isinstance(others[0].get("account"), str):
		return None
	other = others[0]
	if other.get("party_type") or other.get("party"):
		return _party_shape(other.get("party_type"), other.get("party"))
	return Shape(ACCOUNT, account=other["account"])


def _whole(value: object) -> int | None:
	if isinstance(value, bool):
		return None
	number = normalise_amount(value) if isinstance(value, str | int | Decimal) else None
	return int(number) if number is not None and number == number.to_integral_value() else None


def thresholds(parameters: Mapping[str, object]) -> Thresholds | Reason:
	"""The thresholds a rule gives, each a whole number within its limits; a missing one takes its default; the
	least number of bookings is at most the window."""
	found = {}
	for key, default in (("min_history", MIN_HISTORY), ("window", WINDOW), ("max_age_days", MAX_AGE_DAYS)):
		value = parameters.get(key)
		number = default if value is None else _whole(value)
		low, high = LIMITS[key]
		if number is None or not low <= number <= high:
			return reason(Code.SETTING_INVALID, setting=key)
		found[key] = number
	if found["min_history"] > found["window"]:
		return reason(Code.SETTING_INVALID, setting="min_history")
	return Thresholds(**found)


def propose(day: date | None, bookings: Sequence[EarlierBooking], limits: Thresholds) -> Result[Proposal]:
	"""The shape the latest earlier bookings agree on: those dated before `day` and at most `max_age_days` before it,
	the latest `window` of them, at least `min_history`, all of the same shape. The reasons name how many agree and the
	latest, then each booking it rests on."""
	if day is None:
		return not_certain(reason(Code.FIELD_UNKNOWN, field="booking_date"))
	since = day - timedelta(days=limits.max_age_days)
	recent = sorted(
		(item for item in bookings if since <= item.booking_date < day),
		key=lambda item: (item.booking_date, item.bank_transaction),
		reverse=True,
	)[: limits.window]
	if len(recent) < limits.min_history:
		return not_certain(reason(Code.HISTORY_TOO_SHORT, count=len(recent), needed=limits.min_history))
	shapes = {item.shape for item in recent}
	if len(shapes) != 1 or None in shapes:
		return not_certain(reason(Code.HISTORY_NOT_UNANIMOUS, count=len(recent)))
	return certain(
		Proposal(recent[0].shape, tuple(recent)),  # type: ignore[arg-type]
		reason(Code.HISTORY_UNANIMOUS, count=len(recent), date=recent[0].booking_date),
		*(
			reason(
				Code.HISTORY_BOOKING,
				date=item.booking_date,
				voucher=item.vouchers[0][1],
				voucher_type=item.vouchers[0][0],
				row=item.bank_transaction,
			)
			for item in recent
		),
	)
