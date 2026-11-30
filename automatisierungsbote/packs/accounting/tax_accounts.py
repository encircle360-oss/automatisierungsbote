"""Suggestions for the accounts of the rule of the tax office (`bank.tax_payment`), without Frappe.

For each account parameter (`taxes.TaxAccountRole`), in this order:

1. **History** (`booked_accounts`): the accounts a person posted earlier rows of the tax office or the municipality
   to. Each part of a text the rule reads completely (`taxes.read_tax_text`) gets the role the rule would give it on
   the row's date (`taxes.tax_account_role`), and the role is matched to the one account of the Journal Entry whose
   lines, apart from the bank's, add up to the part's amount; a role whose amount another role shares, or that no
   single account carries, teaches nothing. The most bookings first, then the latest.
2. **Settings**: for the wage tax, the account of the role `wage_tax` in the liabilities of the settings, which the
   rule clears posted liabilities on.
3. **Chart**: the accounts with the number the German charts SKR03 and SKR04 give that tax (`CHART_NUMBERS`), then
   those whose name names it (`NAME_PATTERNS`).

Only accounts of the company's chart that the rule could name for the parameter are suggested
(`tax_payment.parameter_fits`), and no account of type Tax with another root type than Liability, which the check
`bank.no_tax_line` would refuse. Each account once per parameter, with why, at most `MAX_SUGGESTIONS`. Nothing is
chosen here: the form of the rule shows the suggestions, and the manager confirms them."""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from automatisierungsbote.core.registry import ParameterSuggestion
from automatisierungsbote.packs.accounting.actions.parts import EQUALS, ONE_OF
from automatisierungsbote.packs.accounting.actions.tax_payment import PARAMETERS, parameter_fits
from automatisierungsbote.packs.accounting.normalise import normalise_amount, normalise_iban
from automatisierungsbote.packs.accounting.settings import TAX_TYPE, AccountInfo, lines
from automatisierungsbote.packs.accounting.taxes import TaxAccountRole, read_tax_text, tax_account_role

MAX_SUGGESTIONS = 5
WHY = {
	"history": "Posted to for {0} earlier rows of the tax office or the municipality, the latest on {1}.",
	"settings": "The account of the wage tax in the liabilities of the Bank Posting Settings.",
	"number": "Its number {0} is that of this tax in {1}.",
	"name": "Its name names this tax.",
}
"""Why an account is suggested, as English sentences the user interface translates."""

CHART_NUMBERS: Mapping[TaxAccountRole, tuple[tuple[str, str], ...]] = {
	TaxAccountRole.WAGE_TAX: (("SKR03", "1741"), ("SKR04", "3730")),
	TaxAccountRole.VAT_PREPAYMENT: (("SKR03", "1780"), ("SKR04", "3820")),
	TaxAccountRole.VAT_SPECIAL_PREPAYMENT: (("SKR03", "1781"), ("SKR04", "3830")),
	TaxAccountRole.VAT_PRIOR_YEAR: (("SKR03", "1790"), ("SKR04", "3841")),
	TaxAccountRole.VAT_EARLIER_YEARS: (("SKR03", "1791"), ("SKR04", "3845")),
	TaxAccountRole.CORPORATE_TAX: (("SKR03", "2200"), ("SKR04", "7600")),
	TaxAccountRole.SOLIDARITY_SURCHARGE: (("SKR03", "2208"), ("SKR04", "7608")),
	TaxAccountRole.INCOME_TAX_EARLIER_YEARS: (
		("SKR03", "2203"),
		("SKR03", "2209"),
		("SKR04", "7603"),
		("SKR04", "7609"),
	),
	TaxAccountRole.TRADE_TAX: (("SKR03", "4320"), ("SKR04", "7610")),
	TaxAccountRole.LATE_PAYMENT_CHARGE: (
		("SKR03", "2103"),
		("SKR03", "2104"),
		("SKR04", "7303"),
		("SKR04", "7304"),
	),
}
"""The numbers of the accounts of each tax in the charts SKR03 and SKR04: the wage and church tax liability, the VAT
prepayment and its special prepayment, the VAT liabilities of the prior and earlier years, corporation tax and the
solidarity surcharge and those of earlier years, trade tax, and the other ancillary charges on taxes, deductible
first, which the late payment charges belong to. A number of the one chart may be another account in the other; the
root types the parameter allows tell them apart."""

NAME_PATTERNS: Mapping[TaxAccountRole, re.Pattern[str]] = {
	TaxAccountRole.WAGE_TAX: re.compile(r"lohn- ?und kirchensteuer|lohnsteuer"),
	TaxAccountRole.VAT_PREPAYMENT: re.compile(r"umsatzsteuer-? ?vorauszahlung(?!.*1/11)"),
	TaxAccountRole.VAT_SPECIAL_PREPAYMENT: re.compile(r"vorauszahlung.*1/11|sondervorauszahlung"),
	TaxAccountRole.VAT_PRIOR_YEAR: re.compile(r"umsatzsteuer.*vorjahr"),
	TaxAccountRole.VAT_EARLIER_YEARS: re.compile(r"umsatzsteuer.*fruehere jahre"),
	TaxAccountRole.CORPORATE_TAX: re.compile(r"^koerperschaftsteuer$"),
	TaxAccountRole.SOLIDARITY_SURCHARGE: re.compile(r"^solidaritaetszuschlag$"),
	TaxAccountRole.INCOME_TAX_EARLIER_YEARS: re.compile(
		r"(koerperschaftsteuer|solidaritaetszuschlag).*vorjahr"
	),
	TaxAccountRole.TRADE_TAX: re.compile(r"^gewerbesteuer$"),
	TaxAccountRole.LATE_PAYMENT_CHARGE: re.compile(r"saeumniszuschl|nebenleistungen zu steuern"),
}
"""What the name of an account of each tax reads like, in lower case with umlauts written out."""
UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


@dataclass(frozen=True)
class ChartAccount:
	"""A ledger account of the company: its name, its name without number and company, its number and what the site
	knows of it."""

	name: str
	account_name: str
	account_number: str | None
	info: AccountInfo


@dataclass(frozen=True)
class TaxBooking:
	"""An earlier row of the tax office or the municipality with the one voucher a person posted for it, in the form
	of a preview's voucher, and the ledger account of the row's bank."""

	booking_date: date | None
	text: str | None
	voucher: Mapping[str, object] | None
	bank_ledger: str | None


def condition_ibans(conditions: object) -> tuple[str, ...]:
	"""The valid IBANs a condition names with equals or is one of on the counterparty's IBAN, each once."""
	found: list[str] = []
	for row in conditions if isinstance(conditions, list | tuple) else ():
		if (
			isinstance(row, Mapping)
			and row.get("fact") == "counterparty_iban"
			and row.get("operator") in (EQUALS, ONE_OF)
		):
			found += [
				iban
				for iban in (normalise_iban(line) for line in lines(row.get("value")))
				if iban is not None
			]
	return tuple(dict.fromkeys(found))


def _sums(voucher: Mapping[str, object] | None, bank_ledger: str | None) -> dict[str, Decimal] | None:
	"""What a Journal Entry posts to each account besides the bank's, as an amount without sign; None for any other
	voucher and for one without a line of the bank."""
	if not isinstance(voucher, Mapping) or voucher.get("doctype") != "Journal Entry" or not bank_ledger:
		return None
	items = voucher.get("lines")
	sums: dict[str, Decimal] = {}
	bank = False
	for line in items if isinstance(items, list | tuple) else ():
		if not isinstance(line, Mapping) or not isinstance(line.get("account"), str):
			continue
		if line["account"] == bank_ledger:
			bank = True
			continue
		debit = normalise_amount(line.get("debit")) or Decimal(0)
		credit = normalise_amount(line.get("credit")) or Decimal(0)
		sums[line["account"]] = sums.get(line["account"], Decimal(0)) + debit - credit
	return {account: abs(value) for account, value in sums.items()} if bank else None


def _roles(booking: TaxBooking) -> dict[TaxAccountRole, Decimal | None] | None:
	"""The amount of each role of the parts of a booking's text, None for the whole row; None when the text is not
	read completely or a part has no role on the booking's date."""
	read = read_tax_text(booking.text)
	if not read.certain or booking.booking_date is None:
		return None
	roles: dict[TaxAccountRole, Decimal | None] = {}
	for part in read.value or ():
		role = tax_account_role(part, booking.booking_date)
		if not isinstance(role, TaxAccountRole):
			return None
		roles[role] = None if part.amount is None else (roles.get(role) or Decimal(0)) + part.amount
	return roles


def _matched(booking: TaxBooking) -> dict[TaxAccountRole, str]:
	"""The account of each role of a booking that its voucher tells without doubt."""
	roles, sums = _roles(booking), _sums(booking.voucher, booking.bank_ledger)
	if not roles or not sums:
		return {}
	if len(roles) == 1 and len(sums) == 1:
		return {next(iter(roles)): next(iter(sums))}
	totals = list(roles.values())
	matched = {}
	for role, total in roles.items():
		accounts = [account for account, value in sums.items() if value == total]
		if total is not None and totals.count(total) == 1 and len(accounts) == 1:
			matched[role] = accounts[0]
	return matched


def booked_accounts(bookings: Iterable[TaxBooking]) -> dict[TaxAccountRole, list[tuple[str, int, date]]]:
	"""Per role, the accounts earlier bookings matched it to (`_matched`), each with the number of its bookings and the
	date of the latest: the most bookings first, then the latest, then by name."""
	counted: dict[TaxAccountRole, dict[str, tuple[int, date]]] = {}
	for booking in bookings:
		for role, account in _matched(booking).items():
			count, latest = counted.setdefault(role, {}).get(account, (0, date.min))
			counted[role][account] = (count + 1, max(latest, booking.booking_date))  # type: ignore[type-var]
	return {
		role: sorted(
			((account, count, latest) for account, (count, latest) in accounts.items()),
			key=lambda item: (-item[1], -item[2].toordinal(), item[0]),
		)
		for role, accounts in counted.items()
	}


def _number(account: ChartAccount) -> str | None:
	if account.account_number:
		return account.account_number.strip()
	found = re.match(r"(\d+) - ", account.name)
	return found[1] if found else None


def _allowed(role: TaxAccountRole, account: ChartAccount, company: str) -> bool:
	parameter = next(item for item in PARAMETERS if item.key == role.value)
	refused_tax = account.info.account_type == TAX_TYPE and account.info.root_type != "Liability"
	return not refused_tax and parameter_fits(parameter, account.info, company)


def _candidates(
	role: TaxAccountRole,
	chart: Sequence[ChartAccount],
	booked: Sequence[tuple[str, int, date]],
	wage_tax_account: str | None,
) -> Iterable[ParameterSuggestion]:
	for account, count, latest in booked:
		yield ParameterSuggestion(account, WHY["history"], (count, latest))
	if role is TaxAccountRole.WAGE_TAX and wage_tax_account:
		yield ParameterSuggestion(wage_tax_account, WHY["settings"])
	for chart_name, number in CHART_NUMBERS[role]:
		for account in chart:
			if _number(account) == number:
				yield ParameterSuggestion(account.name, WHY["number"], (number, chart_name))
	for account in chart:
		if NAME_PATTERNS[role].search(account.account_name.casefold().translate(UMLAUTS)):
			yield ParameterSuggestion(account.name, WHY["name"])


def suggest_tax_accounts(
	chart: Sequence[ChartAccount],
	company: str,
	bookings: Iterable[TaxBooking],
	wage_tax_account: str | None = None,
) -> dict[str, tuple[ParameterSuggestion, ...]]:
	"""The suggestions for each account parameter of the rule of the tax office that has any, by its key: from
	history, then the settings, then the chart, each account of the company's chart that the parameter allows once,
	at most `MAX_SUGGESTIONS`."""
	booked = booked_accounts(bookings)
	accounts = {account.name: account for account in chart}
	found: dict[str, tuple[ParameterSuggestion, ...]] = {}
	for role in TaxAccountRole:
		unique: dict[str, ParameterSuggestion] = {}
		for item in _candidates(role, chart, booked.get(role, ()), wage_tax_account):
			account = accounts.get(item.value)
			if account is not None and _allowed(role, account, company):
				unique.setdefault(item.value, item)
		if unique:
			found[role.value] = tuple(unique.values())[:MAX_SUGGESTIONS]
	return found
