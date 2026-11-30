"""Guards that must pass before a row may be posted automatically. Each is a predicate with its reason: certain
when it passes, not certain when it fails or cannot be decided."""

from collections.abc import Iterable

from automatisierungsbote.packs.accounting.normalise import (
	is_unknown,
	normalise_amount,
	normalise_currency,
	normalise_date,
	normalise_iban,
)
from automatisierungsbote.packs.accounting.records import BankRow, OwnAccount
from automatisierungsbote.packs.accounting.results import (
	Code,
	Reason,
	Result,
	certain,
	not_certain,
	reason,
)
from automatisierungsbote.packs.accounting.shared import (
	amount_of,
	booking_date_of,
	currency_of,
	own_account_of,
)


def check_stop_list(row: BankRow, stopped_ibans: Iterable[str]) -> Result[bool]:
	"""Fails when the counterparty IBAN is on the stop list. A row that names no counterparty IBAN passes with that
	reason, because no IBAN can be on the list; an IBAN that is not valid fails."""
	if is_unknown(row.counterparty_iban):
		return certain(True, reason(Code.COUNTERPARTY_NOT_STOPPED, iban="unknown"))
	iban = normalise_iban(row.counterparty_iban)
	if iban is None:
		return not_certain(reason(Code.FIELD_INVALID, field="counterparty_iban"))
	stopped = {normalise_iban(item) for item in stopped_ibans}
	if None in stopped:
		return not_certain(reason(Code.SETTING_INVALID, setting="stopped_ibans"))
	if iban in stopped:
		return not_certain(reason(Code.COUNTERPARTY_STOPPED))
	return certain(True, reason(Code.COUNTERPARTY_NOT_STOPPED, iban="known"))


def check_amount_cap(row: BankRow, cap: object) -> Result[bool]:
	"""Passes when the amount, without its sign, is at most the cap. Without a cap nothing passes: a cap that is not
	set fails with its own reason, a cap that is not a positive exact amount as an invalid setting."""
	if cap is None:
		return not_certain(reason(Code.AMOUNT_CAP_NOT_SET))
	limit = normalise_amount(cap)
	if limit is None or limit <= 0:
		return not_certain(reason(Code.SETTING_INVALID, setting="amount_cap"))
	amount = amount_of(row)
	if isinstance(amount, Reason):
		return not_certain(amount)
	if abs(amount) > limit:
		return not_certain(reason(Code.AMOUNT_ABOVE_CAP, amount=abs(amount), cap=limit))
	return certain(True, reason(Code.AMOUNT_WITHIN_CAP, amount=abs(amount), cap=limit))


def check_start_date(row: BankRow, start: object) -> Result[bool]:
	"""Passes when the booking date is on or after the date the automation starts."""
	start_date = normalise_date(start)
	if start_date is None:
		return not_certain(reason(Code.SETTING_INVALID, setting="start_date"))
	booking = booking_date_of(row)
	if isinstance(booking, Reason):
		return not_certain(booking)
	if booking < start_date:
		return not_certain(reason(Code.DATE_BEFORE_START, date=booking, start=start_date))
	return certain(True, reason(Code.DATE_ON_OR_AFTER_START, date=booking, start=start_date))


def _flag(value: object, field: str, yes: Reason, no: Reason) -> Result[bool]:
	if value is None:
		return not_certain(reason(Code.FIELD_UNKNOWN, field=field))
	if not isinstance(value, bool):
		return not_certain(reason(Code.FIELD_INVALID, field=field))
	return certain(True, yes) if value else not_certain(no)


def check_period_open(period_open: object) -> Result[bool]:
	"""Passes when the period of the booking date is open, as the site reports it; unknown fails."""
	return _flag(period_open, "period_open", reason(Code.PERIOD_OPEN), reason(Code.PERIOD_CLOSED))


def check_not_allocated(allocated: object) -> Result[bool]:
	"""Passes when nothing of the row is allocated yet, as the site reports it; unknown fails."""
	if isinstance(allocated, bool):
		allocated = not allocated
	return _flag(allocated, "allocated", reason(Code.ROW_NOT_ALLOCATED), reason(Code.ROW_ALREADY_ALLOCATED))


def check_account_currency(row: BankRow, own_accounts: Iterable[OwnAccount]) -> Result[bool]:
	"""Passes when the row's currency is the currency of its own account."""
	currency = currency_of(row)
	if isinstance(currency, Reason):
		return not_certain(currency)
	account = own_account_of(row, own_accounts)
	if isinstance(account, Reason):
		return not_certain(account)
	account_currency = normalise_currency(account.currency)
	if account_currency != currency:
		return not_certain(reason(Code.CURRENCY_MISMATCH, row=currency, account=account.key))
	return certain(True, reason(Code.CURRENCY_OF_ACCOUNT, currency=currency))
