"""What a tax office or a municipality writes into the purpose of a debit or a credit, and how a payment to it or a
refund from it is split over the accounts of the taxes it covers.

A tax office collects several taxes in one debit and names each in the purpose: the tax, the period and the amount,
such as `Lohnsteuer Okt.26 412,50 Umsatzsteuer Sep.26 1.190,00`. A municipality collects the trade tax and names the
due date. `read_tax_text` reads the parts of such a text; `tax_account_role` says which account of the rule each part
goes to, by the tax and by how its period lies to the date of the row; `match_tax_payment` makes the posting.

Strict: a text with a part the reader does not understand, a word that names a tax or a charge it does not know, an
amount that belongs to no part, parts that do not add up to the row's amount, or a period that cannot be paid on the
row's date is not certain and never a guess."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from automatisierungsbote.packs.accounting.normalise import normalise_amount, normalise_period, same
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
	not_certain,
	reason,
)
from automatisierungsbote.packs.accounting.settings import LiabilityAccount
from automatisierungsbote.packs.accounting.shared import amount_of, booking_date_of, currency_of


class TaxKind(StrEnum):
	"""A tax or a charge a tax office or a municipality collects."""

	WAGE_TAX = "wage_tax"
	CHURCH_TAX = "church_tax"
	WAGE_SOLIDARITY_SURCHARGE = "wage_solidarity_surcharge"
	VAT = "vat"
	CORPORATE_TAX = "corporate_tax"
	CORPORATE_SOLIDARITY_SURCHARGE = "corporate_solidarity_surcharge"
	LATE_PAYMENT_CHARGE = "late_payment_charge"
	TRADE_TAX = "trade_tax"


class PeriodKind(StrEnum):
	MONTH = "month"
	QUARTER = "quarter"
	YEAR = "year"
	SPECIAL_PREPAYMENT = "special_prepayment"
	DUE_DATE = "due_date"


class TaxAccountRole(StrEnum):
	"""The accounts of a rule for the tax office, by the key of the parameter that names each."""

	WAGE_TAX = "wage_tax_account"
	VAT_PREPAYMENT = "vat_prepayment_account"
	VAT_SPECIAL_PREPAYMENT = "vat_special_prepayment_account"
	VAT_PRIOR_YEAR = "vat_prior_year_account"
	VAT_EARLIER_YEARS = "vat_earlier_years_account"
	CORPORATE_TAX = "corporate_tax_account"
	SOLIDARITY_SURCHARGE = "solidarity_surcharge_account"
	INCOME_TAX_EARLIER_YEARS = "income_tax_earlier_years_account"
	TRADE_TAX = "trade_tax_account"
	LATE_PAYMENT_CHARGE = "late_payment_charge_account"


@dataclass(frozen=True)
class TaxPeriod:
	"""The period a part belongs to: a month (`number` 1 to 12), a quarter (1 to 4), a year, the special prepayment
	of a year, or the due date of a municipality's demand (`due`)."""

	kind: PeriodKind
	year: int
	number: int | None = None
	due: date | None = None

	@property
	def label(self) -> str:
		"""The period as the remark and the reasons write it: `2026-10`, `2026-Q4`, `2026` or a date."""
		if self.kind is PeriodKind.MONTH:
			return f"{self.year}-{self.number:02d}"
		if self.kind is PeriodKind.QUARTER:
			return f"{self.year}-Q{self.number}"
		if self.kind is PeriodKind.DUE_DATE:
			return self.due.isoformat()  # type: ignore[union-attr]
		return str(self.year)


@dataclass(frozen=True)
class TaxPart:
	"""One tax of a text with its period and amount; `amount` is None where the text names one tax only and no
	amount, so that the part is the whole row."""

	kind: TaxKind
	period: TaxPeriod | None
	amount: Decimal | None


@dataclass(frozen=True)
class TaxSplit:
	"""The posting of a payment to or a refund from the tax office, with its parts and the account role of each."""

	parts: tuple[tuple[TaxPart, TaxAccountRole, Decimal], ...]
	posting: Posting


KEYWORDS: tuple[tuple[str, TaxKind], ...] = (
	(r"solid\.\s?zuschl\.\s?lst\.?", TaxKind.WAGE_SOLIDARITY_SURCHARGE),
	(r"solid\.\s?zuschl\.\s?kst\.?", TaxKind.CORPORATE_SOLIDARITY_SURCHARGE),
	(r"lohnsteuer", TaxKind.WAGE_TAX),
	(r"kirchensteuer", TaxKind.CHURCH_TAX),
	(r"umsatzsteuer", TaxKind.VAT),
	(r"(?:koerperschaft|körperschaft)(?:steuer|st\.)", TaxKind.CORPORATE_TAX),
	(r"(?:saeumniszuschl|säumniszuschl)(?:aege|äge|ag|\.)", TaxKind.LATE_PAYMENT_CHARGE),
	(r"gewerbesteuer", TaxKind.TRADE_TAX),
)
"""The words of each tax, as tax offices and municipalities write them, ignoring case."""
KEYWORD = "|".join(f"(?P<k{index}>{pattern})" for index, (pattern, _kind) in enumerate(KEYWORDS))

MONTHS = (
	("januar", 1),
	("jan", 1),
	("februar", 2),
	("feb", 2),
	("märz", 3),
	("maerz", 3),
	("mär", 3),
	("maer", 3),
	("mrz", 3),
	("april", 4),
	("apr", 4),
	("mai", 5),
	("juni", 6),
	("jun", 6),
	("juli", 7),
	("jul", 7),
	("august", 8),
	("aug", 8),
	("september", 9),
	("sept", 9),
	("sep", 9),
	("oktober", 10),
	("okt", 10),
	("november", 11),
	("nov", 11),
	("dezember", 12),
	("dez", 12),
)
"""The months as tax offices write them, each name before its abbreviation, so that the longer one is read."""
MONTH_NUMBERS = dict(MONTHS)
YEAR = r"(?:\d{4}|\d{2})"
PERIOD = (
	r"(?P<period>"
	rf"svz\s?(?P<special>{YEAR})"
	rf"|(?P<quarter>[1-4]|iv|iii|ii|i)\.\s?vj\.?\s?(?P<quarter_year>{YEAR})"
	rf"|(?P<month_name>{'|'.join(name for name, _number in MONTHS)})\.?\s?(?P<month_name_year>{YEAR})"
	rf"|(?P<month>0?[1-9]|1[0-2])/(?P<month_year>{YEAR})"
	r"|(?P<month_dot>0[1-9]|1[0-2])\.(?P<month_dot_year>\d{4})"
	rf"|(?P<year>{YEAR})"
	r")"
)
AMOUNT = r"(?P<sign>-\s?)?(?P<amount>\d{1,3}(?:\.\d{3})+,\d{2}|\d+,\d{2})(?P<after>-)?"
# A tax may follow a number without a blank, as the number of a demand, which statements glue to the next word; a
# letter before it makes it part of another word.
NO_LETTER_BEFORE = r"(?<![^\W\d])"
PART = re.compile(
	rf"{NO_LETTER_BEFORE}(?<!\.)(?:{KEYWORD})\s+{PERIOD}\s+{AMOUNT}(?![\d,.]\d)(?!\w)",
	re.IGNORECASE,
)
ANY_KEYWORD = re.compile(rf"{NO_LETTER_BEFORE}(?:{KEYWORD})", re.IGNORECASE)
ANY_AMOUNT = re.compile(r"\d,\d{2}")
DUE_DATE = re.compile(r"(?<![\d.])(?P<day>\d{1,2})\.(?P<month>\d{1,2})\.(?P<year>\d{4}|\d{2})(?![\d.]\d)")
SEPA_TAGS = re.compile(r"(?<!\S)(?:EREF|MREF|CRED|KREF|IBAN|BIC|ABWA|ABWE|DEBT)[:+]")
SEPA_PURPOSE = re.compile(r"(?<!\S)SVWZ[:+]\s?")
TAX_WORD = re.compile(r"steuer|zuschl|zins|säumnis|saeumnis|verspät|verspaet|vollstreck|mahn")
NEUTRAL_WORDS = frozenset(
	{"steuernummer", "steuernr", "steuernr.", "steuer-nr", "steuer-nr.", "steuerverwaltung", "steuerkasse"}
)
"""The words with a tax in them that name the payer or the tax office rather than a tax."""
TRADE_TAX_WORD = re.compile(r"\S*gewerbesteuer\S*", re.IGNORECASE)
SEVERAL = re.compile(r"mehrere|div\.|diverse", re.IGNORECASE)
ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4}
OLDEST_YEARS = 10
"""How many years before the row a period may lie: an older one is more likely a misread number than a tax."""


def _year(text: str) -> int:
	return int(text) + 2000 if len(text) == 2 else int(text)


def _kind(match: re.Match) -> TaxKind:
	return next(kind for index, (_pattern, kind) in enumerate(KEYWORDS) if match.group(f"k{index}"))


def _period(match: re.Match) -> TaxPeriod | None:
	found = match.groupdict()
	if found["special"]:
		return TaxPeriod(PeriodKind.SPECIAL_PREPAYMENT, _year(found["special"]))
	if found["quarter"]:
		quarter = found["quarter"].lower()
		number = ROMAN[quarter] if quarter in ROMAN else int(quarter)
		return TaxPeriod(PeriodKind.QUARTER, _year(found["quarter_year"]), number)
	if found["month_name"]:
		return TaxPeriod(
			PeriodKind.MONTH,
			_year(found["month_name_year"]),
			MONTH_NUMBERS[found["month_name"].lower()],
		)
	if found["month"]:
		return TaxPeriod(PeriodKind.MONTH, _year(found["month_year"]), int(found["month"]))
	if found["month_dot"]:
		return TaxPeriod(PeriodKind.MONTH, int(found["month_dot_year"]), int(found["month_dot"]))
	return TaxPeriod(PeriodKind.YEAR, _year(found["year"]))


def _amount(text: str) -> Decimal:
	return Decimal(text.replace(".", "").replace(",", "."))


def purpose_of(text: object) -> str | None:
	"""The purpose of a text: what stands before the first SEPA tag, without the tag of the purpose itself."""
	if not isinstance(text, str):
		return None
	purpose = SEPA_PURPOSE.sub(" ", SEPA_TAGS.split(text, maxsplit=1)[0])
	return " ".join(purpose.split()) or None


def _unknown_word(rest: str) -> str | None:
	"""The first word of what is left of a text that names a tax or a charge."""
	for word in rest.split():
		plain = word.strip(",;:()").lower()
		if plain not in NEUTRAL_WORDS and TAX_WORD.search(plain):
			return word.strip(",;:()")
	return None


def _whole_trade_tax(rest: str) -> Result[tuple[TaxPart, ...]]:
	"""A municipality's demand of trade tax that names no amount: the whole row, with its one due date if it names
	one. A demand of several due dates is left to a person, since each may belong to another year."""
	if SEVERAL.search(rest):
		return not_certain(reason(Code.TRADE_TAX_SEVERAL_DUE_DATES))
	dates = set()
	for match in DUE_DATE.finditer(rest):
		try:
			dates.add(date(_year(match["year"]), int(match["month"]), int(match["day"])))
		except ValueError:
			return not_certain(reason(Code.TAX_TEXT_NOT_UNDERSTOOD))
	if len(dates) > 1:
		return not_certain(reason(Code.TRADE_TAX_SEVERAL_DUE_DATES))
	if unknown := _unknown_word(TRADE_TAX_WORD.sub(" ", rest)):
		return not_certain(reason(Code.TAX_TYPE_UNKNOWN, word=unknown))
	due = next(iter(dates), None)
	period = TaxPeriod(PeriodKind.DUE_DATE, due.year, due=due) if due else None
	return certain((TaxPart(TaxKind.TRADE_TAX, period, None),), reason(Code.TAX_TEXT_READ, parts=1))


def read_tax_text(text: object) -> Result[tuple[TaxPart, ...]]:
	"""The parts of the purpose of a row of a tax office or a municipality, in the order of the text.

	Certain when every word of the text that names a tax is part of a tax, its period and its amount, no other word
	names a tax or a charge and no amount is left over; or when the text names the trade tax once and nothing else,
	with at most one due date, for the whole row. Not certain with the reason otherwise."""
	purpose = purpose_of(text)
	if purpose is None:
		return not_certain(reason(Code.FIELD_UNKNOWN, field="text"))
	parts, rest, position = [], [], 0
	for match in PART.finditer(purpose):
		if match["sign"] or match["after"]:
			return not_certain(reason(Code.TAX_AMOUNT_NOT_ASSIGNED, amount=match["amount"]))
		parts.append(TaxPart(_kind(match), _period(match), _amount(match["amount"])))
		rest.append(purpose[position : match.start()])
		position = match.end()
	rest.append(purpose[position:])
	left = " ".join(rest)
	keywords = [_kind(match) for match in ANY_KEYWORD.finditer(left)]
	if not parts and keywords == [TaxKind.TRADE_TAX] and not ANY_AMOUNT.search(left):
		return _whole_trade_tax(left)
	if keywords:
		return not_certain(reason(Code.TAX_TEXT_NOT_UNDERSTOOD, tax=keywords[0].value))
	if unknown := _unknown_word(left):
		return not_certain(reason(Code.TAX_TYPE_UNKNOWN, word=unknown))
	if amount := ANY_AMOUNT.search(left):
		return not_certain(reason(Code.TAX_AMOUNT_NOT_ASSIGNED, amount=amount.group(0)))
	if not parts:
		return not_certain(reason(Code.TAX_TEXT_NOT_UNDERSTOOD))
	return certain(tuple(parts), reason(Code.TAX_TEXT_READ, parts=len(parts)))


def _position(period: TaxPeriod) -> tuple[int, int]:
	"""Where a period begins, as a year and a month, to tell whether it can have been paid on a date; the trade tax,
	the only tax with a due date, is not asked."""
	if period.kind is PeriodKind.MONTH:
		return period.year, period.number  # type: ignore[return-value]
	if period.kind is PeriodKind.QUARTER:
		return period.year, 3 * period.number - 2  # type: ignore[operator]
	return period.year, 1


def tax_account_role(part: TaxPart, on: date) -> TaxAccountRole | Reason:
	"""The account a part goes to, for a row booked on `on`: wage tax, church tax and the surcharge on wage tax to
	the wage tax account; value added tax of a month or a quarter of the year of the row to the prepayment account, of
	the year before to the account of the prior year, of older years and every annual return to the account of earlier
	years, and the special prepayment of the row's year to its account; corporation tax and its surcharge of a
	quarter of the row's year to their accounts, of earlier years to the account of earlier years' income taxes; late
	payment charges to theirs; trade tax to the trade tax account. A period that begins after the row, or one that a
	tax cannot have, is a reason instead."""
	period = part.period
	refused = reason(Code.TAX_PERIOD_NOT_ALLOWED, tax=part.kind.value, period=period.label if period else "")
	if part.kind is TaxKind.TRADE_TAX:
		return TaxAccountRole.TRADE_TAX
	if period is None or _position(period) > (on.year, on.month) or period.year < on.year - OLDEST_YEARS:
		return refused
	if part.kind in (TaxKind.WAGE_TAX, TaxKind.CHURCH_TAX, TaxKind.WAGE_SOLIDARITY_SURCHARGE):
		return refused if period.kind is PeriodKind.SPECIAL_PREPAYMENT else TaxAccountRole.WAGE_TAX
	if part.kind is TaxKind.LATE_PAYMENT_CHARGE:
		return TaxAccountRole.LATE_PAYMENT_CHARGE
	if part.kind is TaxKind.VAT:
		return _vat_role(period, on.year) or refused
	if period.year < on.year and period.kind is not PeriodKind.SPECIAL_PREPAYMENT:
		return TaxAccountRole.INCOME_TAX_EARLIER_YEARS
	if period.kind is PeriodKind.QUARTER:
		if part.kind is TaxKind.CORPORATE_TAX:
			return TaxAccountRole.CORPORATE_TAX
		return TaxAccountRole.SOLIDARITY_SURCHARGE
	return refused


def _vat_role(period: TaxPeriod, year: int) -> TaxAccountRole | None:
	if period.kind is PeriodKind.SPECIAL_PREPAYMENT:
		return TaxAccountRole.VAT_SPECIAL_PREPAYMENT if period.year == year else None
	if period.kind is PeriodKind.YEAR:
		return TaxAccountRole.VAT_EARLIER_YEARS if period.year < year else None
	if period.year == year:
		return TaxAccountRole.VAT_PREPAYMENT
	if period.year == year - 1:
		return TaxAccountRole.VAT_PRIOR_YEAR
	return TaxAccountRole.VAT_EARLIER_YEARS


def _liability_period(period: TaxPeriod | None, granularity: str) -> str | None:
	"""The period of a part as the reader of the general ledger counts the liabilities of an account."""
	if period is None:
		return None
	if period.kind is PeriodKind.MONTH and granularity == "month":
		return period.label
	if period.kind is PeriodKind.QUARTER and granularity == "quarter":
		return period.label
	return None


def _open(liabilities: list[OpenLiability], company: str, role: str) -> list[OpenLiability]:
	return [
		liability
		for liability in liabilities
		if same(liability.company, company)
		and same(liability.account_role, role)
		and (normalise_amount(liability.amount) or 0) > 0
		and normalise_period(liability.period) is not None
	]


def _cleared(
	row: BankRow,
	account: LiabilityAccount,
	period: str | None,
	amount: Decimal,
	liabilities: list[OpenLiability],
) -> list[OpenLiability] | Reason:
	"""The open liabilities of one period of a liability account that the parts of that period clear exactly, while
	no liability of an older period of the account is open; the reader of the general ledger counts a payment against
	the oldest open period, so that paying a younger one first would leave the wrong period open."""
	own = _open(liabilities, row.company, account.role)
	if period is None:
		return reason(Code.TAX_LIABILITY_NOT_OPEN, role=account.role, period="", amount=amount)
	older = sorted({item.period for item in own if normalise_period(item.period) < period})  # type: ignore[operator]
	if older:
		return reason(Code.OLDER_TAX_LIABILITY_OPEN, role=account.role, period=older[0])
	found = [item for item in own if normalise_period(item.period) == period]
	if sum((normalise_amount(item.amount) for item in found), Decimal(0)) != amount or not found:
		return reason(Code.TAX_LIABILITY_NOT_OPEN, role=account.role, period=period, amount=amount)
	return found


def match_tax_payment(
	row: BankRow,
	accounts: Mapping[str, str],
	liability_accounts: Iterable[LiabilityAccount] = (),
	liabilities: Iterable[OpenLiability] = (),
) -> Result[TaxSplit]:
	"""The posting of a row of the tax office or the municipality, split by its text over the accounts of the rule.

	`accounts` names the account of each `TaxAccountRole` the rule sets. A payment debits each account with its parts
	and credits the bank; a refund credits them and debits the bank. Where the account of a part is one the settings
	keep liabilities on, the company posts that liability before it pays it, such as the wage tax from the payroll
	journal: the parts of each period must then clear exactly the open liabilities of that period of the account,
	with no older period of it open, and the posting debits these liabilities with their parties. A refund of such an
	account is left to a person. Certain only when the text is read, every part has its account, the parts add up to
	the amount exactly and every posted liability is cleared exactly."""
	amount = amount_of(row)
	if isinstance(amount, Reason):
		return not_certain(amount)
	currency = currency_of(row)
	if isinstance(currency, Reason):
		return not_certain(currency)
	posting_date = booking_date_of(row)
	if isinstance(posting_date, Reason):
		return not_certain(posting_date)
	read = read_tax_text(row.text)
	if not read.certain:
		return not_certain(*read.reasons)
	parts = read.value or ()
	total = abs(amount)
	named = sum((part.amount or Decimal(0) for part in parts), Decimal(0))
	if parts[0].amount is not None and named != total:
		return not_certain(reason(Code.TAX_PARTS_DO_NOT_ADD_UP, amount=total, total=named))
	split = []
	for part in parts:
		role = tax_account_role(part, posting_date)
		if isinstance(role, Reason):
			return not_certain(role)
		if not accounts.get(role.value):
			return not_certain(reason(Code.SETTING_INVALID, setting=role.value))
		split.append((part, role, part.amount if part.amount is not None else total))
	return _posting(row, amount, currency, posting_date, split, accounts, liability_accounts, liabilities)


def _part_reason(part: TaxPart, value: Decimal, account: str) -> Reason:
	period = part.period
	return reason(
		Code.TAX_PART,
		tax=part.kind.value,
		period=period.label if period else "",
		period_kind=period.kind.value if period else "",
		amount=value,
		account=account,
	)


def _posting(row, amount, currency, posting_date, split, accounts, liability_accounts, liabilities):
	payment = amount < 0
	side = Side.DEBIT if payment else Side.CREDIT
	kept = {item.account: item for item in liability_accounts}
	pool = list(liabilities)
	lines, evidence, groups = [], [], {}
	for part, role, value in split:
		account = accounts[role.value]
		evidence.append(_part_reason(part, value, account))
		if account in kept:
			key = (account, _liability_period(part.period, kept[account].period))
			groups[key] = groups.get(key, Decimal(0)) + value
		else:
			lines.append(PostingLine(Role.ACCOUNT, side, value, qualifier=account))
	for (account, period), value in groups.items():
		liability = kept[account]
		if not payment:
			return not_certain(*evidence, reason(Code.TAX_REFUND_OF_POSTED_LIABILITY, role=liability.role))
		cleared = _cleared(row, liability, period, value, pool)
		if isinstance(cleared, Reason):
			return not_certain(*evidence, cleared)
		evidence.append(reason(Code.TAX_LIABILITY_CLEARED, role=liability.role, period=period, amount=value))
		lines += [
			PostingLine(Role.LIABILITY, side, normalise_amount(item.amount), liability.role, item.party)
			for item in cleared
		]
	lines.append(
		PostingLine(Role.BANK, Side.CREDIT if payment else Side.DEBIT, abs(amount), qualifier=row.account)
	)
	posting = Posting(posting_date, currency, tuple(lines))
	return certain(TaxSplit(tuple(split), posting), *evidence)
