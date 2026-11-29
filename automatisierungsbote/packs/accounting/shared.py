"""Readings of a row that several decisions of the pack share. Each returns the value or the reason it is missing."""

from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from automatisierungsbote.packs.accounting.normalise import (
	is_unknown,
	normalise_currency,
	normalise_date,
	normalise_iban,
	same,
	signed_amount,
)
from automatisierungsbote.packs.accounting.records import BankRow, OwnAccount
from automatisierungsbote.packs.accounting.results import Code, Reason, reason


def amount_of(row: BankRow) -> Decimal | Reason:
	result = signed_amount(row)
	return result.value if result.value is not None else result.reasons[0]


def currency_of(row: BankRow) -> str | Reason:
	if is_unknown(row.currency):
		return reason(Code.FIELD_UNKNOWN, field="currency")
	return normalise_currency(row.currency) or reason(Code.FIELD_INVALID, field="currency")


def iban_of(row: BankRow) -> str | Reason:
	if is_unknown(row.counterparty_iban):
		return reason(Code.FIELD_UNKNOWN, field="counterparty_iban")
	return normalise_iban(row.counterparty_iban) or reason(Code.FIELD_INVALID, field="counterparty_iban")


def booking_date_of(row: BankRow) -> date | Reason:
	if is_unknown(row.booking_date):
		return reason(Code.FIELD_UNKNOWN, field="booking_date")
	return normalise_date(row.booking_date) or reason(Code.FIELD_INVALID, field="booking_date")


def own_account_of(row: BankRow, accounts: Iterable[OwnAccount]) -> OwnAccount | Reason:
	"""The own account the row belongs to: the one account of the row's company with the row's account key."""
	found = [
		account
		for account in accounts
		if same(account.key, row.account) and same(account.company, row.company)
	]
	if not found:
		return reason(Code.OWN_ACCOUNT_UNKNOWN, account=row.account)
	if len(found) > 1:
		return reason(Code.SETTING_INVALID, setting="own_accounts")
	return found[0]


def window_of(value: object) -> int | Reason:
	if isinstance(value, bool) or not isinstance(value, int) or value < 0:
		return reason(Code.SETTING_INVALID, setting="window_days")
	return value


def within(first: BankRow, second: BankRow, days: int) -> bool | None:
	"""Whether two rows are at most `days` apart: by their booking dates, or by their value dates when a booking date
	is unknown. `None` when neither pair of dates is known."""
	for name in ("booking_date", "value_date"):
		one, other = normalise_date(getattr(first, name)), normalise_date(getattr(second, name))
		if one is not None and other is not None:
			return abs((one - other).days) <= days
	return None
