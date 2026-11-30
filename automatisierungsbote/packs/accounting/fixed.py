"""Postings to a fixed account: a row posted between the ledger account of its bank and one account the rule names,
such as the fee expense account for the fees of a payment service or a clearing account for money passed through.

The account must be one the rule may post to (`account_allowed`): an account of the rule's company, no group, not
disabled, and of none of the kinds that other vouchers keep (`FORBIDDEN_ACCOUNT_TYPES`): a bank or cash account is
counted in the clearance of a voucher, a receivable or payable account needs a party and its open items, a tax account
feeds the return of value added tax, and the stock, asset and received-but-not-billed accounts belong to the vouchers
of stock, assets and purchases. The rule says which directions it posts; the largest amount it posts without a person
is a bound of the rule (`amount_within_bound`)."""

from collections.abc import Mapping
from decimal import Decimal

from automatisierungsbote.packs.accounting.normalise import is_unknown, normalise_amount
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
	not_certain,
	reason,
)
from automatisierungsbote.packs.accounting.settings import AccountInfo
from automatisierungsbote.packs.accounting.shared import amount_of, booking_date_of, currency_of

DEPOSIT, WITHDRAWAL = "deposit", "withdrawal"
FORBIDDEN_ACCOUNT_TYPES = (
	"Bank",
	"Cash",
	"Receivable",
	"Payable",
	"Tax",
	"Stock",
	"Stock Adjustment",
	"Stock Received But Not Billed",
	"Asset Received But Not Billed",
	"Service Received But Not Billed",
	"Fixed Asset",
	"Capital Work in Progress",
	"Accumulated Depreciation",
)
"""The account types a posting to a fixed account never names."""


def directions(deposits: object, withdrawals: object) -> frozenset[str]:
	"""The directions a rule posts, from its two checks; only a check that is set counts."""
	return frozenset(
		direction for direction, chosen in ((DEPOSIT, deposits), (WITHDRAWAL, withdrawals)) if chosen is True
	)


def account_allowed(
	account: object, info: AccountInfo | None, company: object, bank_ledger: object = None
) -> Result[bool]:
	"""Whether the rule may post to the account: it exists, belongs to the company, is no group, is not disabled, is of
	no forbidden type and is not the ledger account of the row's bank."""
	if is_unknown(account) or not isinstance(account, str):
		return not_certain(reason(Code.SETTING_INVALID, setting="fixed_account"))
	why = None
	if info is None:
		why = "missing"
	elif info.company != company:
		why = "company"
	elif info.is_group:
		why = "group"
	elif info.disabled:
		why = "disabled"
	elif info.account_type in FORBIDDEN_ACCOUNT_TYPES:
		return not_certain(
			reason(Code.ACCOUNT_NOT_ALLOWED, account=account, why="type", account_type=info.account_type)
		)
	elif account == bank_ledger:
		why = "bank_ledger"
	if why:
		return not_certain(reason(Code.ACCOUNT_NOT_ALLOWED, account=account, why=why))
	return certain(True, reason(Code.ACCOUNT_ALLOWED, account=account))


def amount_within_bound(row: BankRow, bound: object) -> Result[bool]:
	"""Whether the amount of the row, without its sign, is at most the rule's bound; without a positive bound nothing
	is within it."""
	limit = normalise_amount(bound)
	if limit is None or limit <= 0:
		return not_certain(reason(Code.SETTING_INVALID, setting="max_amount"))
	amount = amount_of(row)
	if isinstance(amount, Reason):
		return not_certain(amount)
	if abs(amount) > limit:
		return not_certain(reason(Code.AMOUNT_ABOVE_BOUND, amount=abs(amount), bound=limit))
	return certain(True, reason(Code.AMOUNT_WITHIN_BOUND, amount=abs(amount), bound=limit))


def basics(row: BankRow) -> tuple[Decimal, str, object] | Reason:
	"""The signed amount, the currency and the booking date of a row, or why one is missing."""
	amount = amount_of(row)
	if isinstance(amount, Reason):
		return amount
	currency = currency_of(row)
	if isinstance(currency, Reason):
		return currency
	posting_date = booking_date_of(row)
	if isinstance(posting_date, Reason):
		return posting_date
	return amount, currency, posting_date


def classify_fixed_posting(
	row: BankRow,
	account: object,
	accounts: Mapping[str, AccountInfo],
	company: object,
	allowed: frozenset[str],
	bank_ledger: object = None,
) -> Result[Posting]:
	"""The posting of a row to a fixed account: a withdrawal debits the account and credits the bank, a deposit debits
	the bank and credits the account. Not certain for a direction the rule does not post, for an account it may not
	post to (`account_allowed`), and for a row whose amount, currency or date is not known."""
	if not allowed:
		return not_certain(reason(Code.SETTING_INVALID, setting="directions"))
	found = basics(row)
	if isinstance(found, Reason):
		return not_certain(found)
	amount, currency, posting_date = found
	direction = DEPOSIT if amount > 0 else WITHDRAWAL
	if direction not in allowed:
		return not_certain(reason(Code.DIRECTION_NOT_ALLOWED, direction=direction))
	name = account if isinstance(account, str) else None
	permitted = account_allowed(account, accounts.get(name) if name else None, company, bank_ledger)
	if not permitted.certain:
		return not_certain(*permitted.reasons)
	value = abs(amount)
	other, bank = (Side.CREDIT, Side.DEBIT) if direction == DEPOSIT else (Side.DEBIT, Side.CREDIT)
	lines = (
		PostingLine(Role.ACCOUNT, other, value, qualifier=name),
		PostingLine(Role.BANK, bank, value, qualifier=row.account),
	)
	return certain(
		Posting(posting_date, currency, lines),  # type: ignore[arg-type]
		reason(Code.FIXED_ACCOUNT_POSTING, account=name, direction=direction),
		*permitted.reasons,
	)
