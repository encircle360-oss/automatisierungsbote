"""Transfers between own accounts of one company: bank to bank, and a payment service's balance to and from a bank.

Each leg posts on its own date through the transit account, so the books of each account follow its statement; the
transit balance is what is in flight between the legs."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from automatisierungsbote.packs.accounting.normalise import (
	is_unknown,
	normalise_currency,
	normalise_date,
	normalise_iban,
	normalise_identifier,
	reference_appears,
	same,
)
from automatisierungsbote.packs.accounting.records import BankRow, OwnAccount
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
from automatisierungsbote.packs.accounting.shared import (
	amount_of,
	booking_date_of,
	currency_of,
	iban_of,
	own_account_of,
	window_of,
	within,
)


@dataclass(frozen=True)
class TransferPairing:
	"""A row that is one leg of a transfer, the own account on the other side, and the other leg if it was found."""

	leg: BankRow
	counterpart_account: str | None
	mirror: BankRow | None = None


@dataclass(frozen=True)
class ServiceTransferSettings:
	"""How the transfers of a payment service's balance are recognised: the own account of the service, the event
	codes of its deposit and withdrawal records, the IBANs the service shows on bank rows, and the window in days."""

	service_account: str
	event_codes: tuple[str, ...]
	counterparty_ibans: tuple[str, ...] = ()
	window_days: int = 5


@dataclass(frozen=True)
class _Leg:
	"""A row a search for the other leg starts from, with the IBAN of its own account if that is known."""

	row: BankRow
	amount: Decimal
	currency: str
	account_iban: str | None = None


def _leg(row: BankRow, accounts: Iterable[OwnAccount]) -> tuple[_Leg, OwnAccount] | Reason:
	amount = amount_of(row)
	if isinstance(amount, Reason):
		return amount
	account = own_account_of(row, accounts)
	if isinstance(account, Reason):
		return account
	currency = currency_of(row)
	if isinstance(currency, Reason):
		return currency
	if normalise_currency(account.currency) != currency:
		return reason(Code.CURRENCY_MISMATCH, row=currency, account=account.key)
	return _Leg(row, amount, currency, normalise_iban(account.iban)), account


def _counterpart(leg: _Leg, candidate: BankRow, account_key: str, days: int) -> bool | None:
	"""Whether a candidate can be the other leg on `account_key`, except for its references; `None` when it could
	be but its dates are unknown."""
	if (
		candidate is leg.row
		or same(candidate.key, leg.row.key)
		or not same(candidate.account, account_key)
		or not same(candidate.company, leg.row.company)
	):
		return False
	amount = amount_of(candidate)
	if isinstance(amount, Reason) or amount != -leg.amount:
		return False
	if normalise_currency(candidate.currency) != leg.currency:
		return False
	return within(leg.row, candidate, days)


def _split(matches: list[tuple[BankRow, bool | None]]) -> tuple[list[BankRow], list[BankRow]]:
	dated = [row for row, inside in matches if inside]
	undated = [row for row, inside in matches if inside is None]
	return dated, undated


def _bank_mirrors(
	leg: _Leg, other: OwnAccount, pool: list[BankRow], days: int
) -> tuple[list[BankRow], list[BankRow]]:
	own_iban = leg.account_iban
	matches = []
	for candidate in pool:
		inside = _counterpart(leg, candidate, other.key, days)
		if inside is False:
			continue
		if not is_unknown(candidate.counterparty_iban) and (
			own_iban is None or normalise_iban(candidate.counterparty_iban) != own_iban
		):
			continue
		matches.append((candidate, inside))
	return _split(matches)


def _unique(
	pairing: TransferPairing, evidence: Reason, dated: list[BankRow], undated: list[BankRow], reverse
) -> Result[TransferPairing]:
	"""The result of a search for the other leg: one dated match whose own search finds only this leg."""
	if undated:
		return not_certain(evidence, reason(Code.MIRROR_DATE_UNKNOWN, count=len(undated)))
	if len(dated) > 1:
		found = tuple(TransferPairing(pairing.leg, row.account, row) for row in dated)
		return not_certain(evidence, reason(Code.SEVERAL_MIRRORS, count=len(dated)), candidates=found)
	if not dated:
		return certain(pairing, evidence, reason(Code.TRANSFER_LEG_ALONE))
	mirror = dated[0]
	back_dated, back_undated = reverse(mirror)
	if back_undated or len(back_dated) != 1 or back_dated[0] is not pairing.leg:
		return not_certain(evidence, reason(Code.MIRROR_AMBIGUOUS, mirror=mirror.key))
	found = TransferPairing(pairing.leg, mirror.account, mirror)
	return certain(found, evidence, reason(Code.TRANSFER_PAIRED, mirror=mirror.key))


def pair_own_transfer(
	row: BankRow, own_accounts: Iterable[OwnAccount], candidates: Iterable[BankRow], window_days: int
) -> Result[TransferPairing]:
	"""Whether a row is a leg of a transfer between two bank accounts of its company, and which row is the other leg.

	The row is a leg when its counterparty IBAN is the IBAN of another own account of the same company. The other
	leg is a candidate on that account in the opposite direction, with the same amount and currency, at most
	`window_days` apart, and, if it names a counterparty IBAN, naming the IBAN of the row's account. Exactly one
	such candidate, whose own search finds only this row, pairs; none leaves the row a leg alone; several, or one
	with unknown dates, are not certain."""
	accounts = tuple(own_accounts)
	days = window_of(window_days)
	if isinstance(days, Reason):
		return not_certain(days)
	read = _leg(row, accounts)
	if isinstance(read, Reason):
		return not_certain(read)
	leg, account = read
	iban = iban_of(row)
	if isinstance(iban, Reason):
		return not_certain(iban)
	others = [
		candidate
		for candidate in accounts
		if same(candidate.company, row.company) and normalise_iban(candidate.iban) == iban
	]
	if not others:
		return not_applicable(reason(Code.COUNTERPARTY_NOT_OWN_ACCOUNT))
	if len(others) > 1:
		return not_certain(reason(Code.SEVERAL_OWN_ACCOUNTS_WITH_IBAN, count=len(others)))
	other = others[0]
	if same(other.key, account.key):
		return not_certain(reason(Code.COUNTERPARTY_IS_SAME_ACCOUNT, account=other.key))
	if normalise_currency(other.currency) != leg.currency:
		return not_certain(reason(Code.CURRENCY_MISMATCH, row=leg.currency, account=other.key))
	pool = [row, *(candidate for candidate in candidates if not same(candidate.key, row.key))]
	dated, undated = _bank_mirrors(leg, other, pool, days)

	def reverse(mirror: BankRow) -> tuple[list[BankRow], list[BankRow]]:
		return _bank_mirrors(
			_Leg(mirror, -leg.amount, leg.currency, normalise_iban(other.iban)), account, pool, days
		)

	evidence = reason(Code.COUNTERPARTY_IS_OWN_ACCOUNT, account=other.key)
	return _unique(TransferPairing(row, other.key), evidence, dated, undated, reverse)


def _is_transfer_event(row: BankRow, codes: tuple[str, ...]) -> bool:
	code = normalise_identifier(row.source_event_code)
	return code is not None and code in {normalise_identifier(item) for item in codes}


def _carries(bank_row: BankRow, service_row: BankRow) -> bool:
	"""Whether the bank row carries the service row's bank reference as its reference or as whole tokens of its text."""
	bank_reference = service_row.source_bank_reference
	return reference_appears(bank_reference, bank_row.reference) or reference_appears(
		bank_reference, bank_row.text
	)


def _service_side(
	leg: _Leg,
	pool: list[BankRow],
	accounts: tuple[OwnAccount, ...],
	settings: ServiceTransferSettings,
	days: int,
) -> tuple[list[BankRow], list[BankRow]]:
	banks = [
		account.key
		for account in accounts
		if same(account.company, leg.row.company) and not same(account.key, settings.service_account)
	]
	matches = []
	for candidate in pool:
		if not any(same(candidate.account, bank) for bank in banks) or not _carries(candidate, leg.row):
			continue
		inside = _counterpart(leg, candidate, candidate.account, days)
		if inside is not False:
			matches.append((candidate, inside))
	return _split(matches)


def _bank_side(
	leg: _Leg, pool: list[BankRow], settings: ServiceTransferSettings, days: int
) -> tuple[list[BankRow], list[BankRow]]:
	matches = []
	for candidate in pool:
		if not _is_transfer_event(candidate, settings.event_codes) or not _carries(leg.row, candidate):
			continue
		inside = _counterpart(leg, candidate, settings.service_account, days)
		if inside is not False:
			matches.append((candidate, inside))
	return _split(matches)


def pair_service_transfer(
	row: BankRow,
	own_accounts: Iterable[OwnAccount],
	candidates: Iterable[BankRow],
	settings: ServiceTransferSettings,
) -> Result[TransferPairing]:
	"""Whether a row is a leg of a transfer between a payment service's balance and an own bank account.

	A record of the service whose event code is one of the transfer codes is a leg; it pairs with the bank row that
	carries its bank reference as the reference or as whole tokens of the text, with the same amount and currency in
	the opposite direction, within the window. Without that bank row it is a leg alone. A bank row is a leg only
	once its service record is found: until then it is not certain when its counterparty IBAN is one the service
	shows, and not applicable otherwise."""
	accounts = tuple(own_accounts)
	days = window_of(settings.window_days)
	if isinstance(days, Reason):
		return not_certain(days)
	if not any(
		same(account.key, settings.service_account) and same(account.company, row.company)
		for account in accounts
	):
		return not_certain(reason(Code.SETTING_INVALID, setting="service_account"))
	read = _leg(row, accounts)
	if isinstance(read, Reason):
		return not_certain(read)
	leg = read[0]
	pool = [row, *(candidate for candidate in candidates if not same(candidate.key, row.key))]
	if same(row.account, settings.service_account):
		return _pair_service_record(leg, pool, accounts, settings, days)
	return _pair_bank_row(leg, pool, accounts, settings, days)


def _pair_service_record(
	leg: _Leg,
	pool: list[BankRow],
	accounts: tuple[OwnAccount, ...],
	settings: ServiceTransferSettings,
	days: int,
) -> Result[TransferPairing]:
	row = leg.row
	if is_unknown(row.source_event_code):
		return not_certain(reason(Code.FIELD_UNKNOWN, field="source_event_code"))
	if not _is_transfer_event(row, settings.event_codes):
		return not_applicable(reason(Code.NOT_A_SERVICE_TRANSFER))
	if is_unknown(row.source_bank_reference):
		return not_certain(reason(Code.FIELD_UNKNOWN, field="source_bank_reference"))
	dated, undated = _service_side(leg, pool, accounts, settings, days)

	def reverse(mirror: BankRow) -> tuple[list[BankRow], list[BankRow]]:
		return _bank_side(_Leg(mirror, -leg.amount, leg.currency), pool, settings, days)

	evidence = reason(Code.SERVICE_TRANSFER_EVENT, event=normalise_identifier(row.source_event_code))
	return _unique(TransferPairing(row, None), evidence, dated, undated, reverse)


def _pair_bank_row(
	leg: _Leg,
	pool: list[BankRow],
	accounts: tuple[OwnAccount, ...],
	settings: ServiceTransferSettings,
	days: int,
) -> Result[TransferPairing]:
	row = leg.row
	dated, undated = _bank_side(leg, pool, settings, days)
	if not dated and not undated:
		shown = {normalise_iban(iban) for iban in settings.counterparty_ibans} - {None}
		if normalise_iban(row.counterparty_iban) in shown:
			return not_certain(reason(Code.COUNTERPART_MISSING))
		if is_unknown(row.reference) and is_unknown(row.text):
			return not_certain(reason(Code.FIELD_UNKNOWN, field="reference,text"))
		return not_applicable(reason(Code.NOT_A_SERVICE_TRANSFER))

	def reverse(mirror: BankRow) -> tuple[list[BankRow], list[BankRow]]:
		return _service_side(_Leg(mirror, -leg.amount, leg.currency), pool, accounts, settings, days)

	evidence = reason(Code.SERVICE_TRANSFER_EVENT, account=settings.service_account)
	return _unique(TransferPairing(row, settings.service_account), evidence, dated, undated, reverse)


def transfer_leg_posting(pairing: TransferPairing) -> Result[Posting]:
	"""The posting of one leg on its own booking date: a withdrawal moves the amount from the bank account to the
	transit account, a deposit from the transit account to the bank account."""
	row = pairing.leg
	amount = amount_of(row)
	if isinstance(amount, Reason):
		return not_certain(amount)
	posting_date = booking_date_of(row)
	if isinstance(posting_date, Reason):
		return not_certain(posting_date)
	currency = currency_of(row)
	if isinstance(currency, Reason):
		return not_certain(currency)
	bank, transit = (Side.DEBIT, Side.CREDIT) if amount > 0 else (Side.CREDIT, Side.DEBIT)
	lines = (
		PostingLine(Role.BANK, bank, abs(amount), qualifier=row.account),
		PostingLine(Role.TRANSIT, transit, abs(amount)),
	)
	return certain(
		Posting(posting_date, currency, lines),
		reason(Code.TRANSFER_LEG_POSTING, date=posting_date, amount=abs(amount), direction=bank),
	)


def open_transit_balance(
	postings: Iterable[Posting], on: date | None = None
) -> Result[tuple[tuple[str, Decimal], ...]]:
	"""The balance of the transit account per currency, debit positive, from the postings dated on or before `on`
	(all of them when `on` is `None`). A balance other than zero is money in flight between two legs."""
	until = normalise_date(on)
	if on is not None and until is None:
		return not_certain(reason(Code.SETTING_INVALID, setting="on"))
	balances: dict[str, Decimal] = {}
	for posting in postings:
		posting_date = normalise_date(posting.posting_date)
		currency = normalise_currency(posting.currency)
		if posting_date is None or currency is None:
			return not_certain(reason(Code.FIELD_INVALID, field="posting"))
		if until is not None and posting_date > until:
			continue
		for line in posting.lines:
			if not same(line.role, Role.TRANSIT):
				continue
			if (
				not isinstance(line.amount, Decimal)
				or not line.amount.is_finite()
				or not any(same(line.side, side) for side in Side)
			):
				return not_certain(reason(Code.FIELD_INVALID, field="posting"))
			signed = line.amount if same(line.side, Side.DEBIT) else -line.amount
			balances[currency] = balances.get(currency, Decimal(0)) + signed
	value = tuple(sorted(balances.items()))
	return certain(
		value, reason(Code.TRANSIT_BALANCE, balances=tuple(f"{key} {amount}" for key, amount in value))
	)
