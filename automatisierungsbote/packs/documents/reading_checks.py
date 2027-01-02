"""The checks of one reading of a document, pure: what a reading must satisfy by itself, without a second reading and
without the document.

A reading is the structure of `schema.py`. Each check answers one of three things (`Status`): the reading satisfies
it, it fails it, or it does not carry what the check needs (`NOT_CHECKABLE`). A result names the check, a reason code
and the places the check is about (`where`, such as `lines[2].quantity`); nothing of a value is in a result. The
checks that guard the core of a document (`CORE_CHECKS`) decide whether a reading may take part in a consensus:
`Checked.usable` is true when none of them fails and the totals could be added up at all. `INFO_CHECKS` only warn.

Which values a check reads comes from the kinds the definition gives them: every IBAN, every VAT ID, every date and
every amount of the structure is checked, so a field added to the definition is checked without a change here.
Amounts are compared without their sign, because a credit note prints its amounts either way, and with the
rounding tolerance of one cent per line."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from automatisierungsbote.packs.documents import credit_notes, fixed_rules, schema
from automatisierungsbote.packs.documents.schema import Kind


class Status(StrEnum):
	OK = "ok"
	FAILED = "failed"
	NOT_CHECKABLE = "not_checkable"


OK = "ok"
NOT_CHECKABLE = "not_checkable"

CORE_CHECKS = (
	"amounts_numeric",
	"lines_sum_eq_sum_of_line_net",
	"lines_sum_eq_total_net",
	"vat_base_x_rate",
	"vat_sum_eq_total_vat",
	"vat_base_eq_total_net",
	"net_plus_vat_eq_gross",
	"due_eq_gross_minus_prepaid",
	"iban_checksum",
	"debited_account_not_payee",
	"vat_id_format",
	"dates_plausible",
	"due_not_before_issue",
	"currency_code",
	"documents_counted",
)
"""The checks whose failure makes a reading unusable."""
TOTALS_CHECK = "net_plus_vat_eq_gross"
"""The check a reading must pass, not only not fail, to be usable: its totals must add up."""
SMALL_AMOUNT_LIMIT = Decimal(250)
SMALL_AMOUNT_CURRENCY = "EUR"
"""An invoice of a small amount may print its gross total and the rate alone (§ 33 UStDV): up to 250 EUR gross."""
INFO_CHECKS = ("line_arithmetic",)
"""The checks that only warn."""
FAIL_CODES: dict[str, tuple[str, ...]] = {
	"amounts_numeric": ("amount_not_a_number",),
	"lines_sum_eq_sum_of_line_net": ("lines_differ_from_sum_of_line_net",),
	"lines_sum_eq_total_net": ("lines_differ_from_total_net",),
	"vat_base_x_rate": ("vat_row_differs_from_rate",),
	"vat_sum_eq_total_vat": ("vat_rows_differ_from_total_vat",),
	"vat_base_eq_total_net": ("vat_bases_differ_from_total_net",),
	"net_plus_vat_eq_gross": ("net_plus_vat_differs_from_gross",),
	"due_eq_gross_minus_prepaid": ("due_differs_from_gross_minus_prepaid",),
	"iban_checksum": ("iban_checksum_wrong",),
	"debited_account_not_payee": ("debited_account_is_payee",),
	"vat_id_format": ("vat_id_format_wrong",),
	"dates_plausible": ("date_not_iso", "date_implausible", "period_reversed"),
	"due_not_before_issue": ("due_before_issue",),
	"currency_code": ("currency_not_iso",),
	"documents_counted": ("documents_count_differs",),
	"line_arithmetic": ("line_differs_from_price_times_quantity",),
}
"""The reason codes each check can fail with, which are part of the public contract and never renamed. A check that
passes has the code `ok`, one that has nothing to check `not_checkable`."""
AMOUNT_KINDS = (Kind.AMOUNT, Kind.QUANTITY, Kind.RATE)
"""The kinds of value that are numbers."""

VAT_ID_FORMATS = {
	"AT": r"ATU\d{8}",
	"BE": r"BE[01]\d{9}",
	"BG": r"BG\d{9,10}",
	"CHE": r"CHE\d{9}(?:MWST|TVA|IVA)?",
	"CY": r"CY\d{8}[A-Z]",
	"CZ": r"CZ\d{8,10}",
	"DE": r"DE\d{9}",
	"DK": r"DK\d{8}",
	"EE": r"EE\d{9}",
	"EL": r"EL\d{9}",
	"ES": r"ES[A-Z0-9]\d{7}[A-Z0-9]",
	"EU": r"EU\d{9}",
	"FI": r"FI\d{8}",
	"FR": r"FR[A-Z0-9]{2}\d{9}",
	"GB": r"GB(?:\d{9}|\d{12}|GD\d{3}|HA\d{3})",
	"GR": r"GR\d{9}",
	"HR": r"HR\d{11}",
	"HU": r"HU\d{8}",
	"IE": r"IE(?:\d{7}[A-Z]{1,2}|\d[A-Z0-9+*]\d{5}[A-Z])",
	"IT": r"IT\d{11}",
	"LT": r"LT(?:\d{9}|\d{12})",
	"LU": r"LU\d{8}",
	"LV": r"LV\d{11}",
	"MT": r"MT\d{8}",
	"NL": r"NL\d{9}B\d{2}",
	"NO": r"NO\d{9}MVA",
	"PL": r"PL\d{10}",
	"PT": r"PT\d{9}",
	"RO": r"RO\d{2,10}",
	"SE": r"SE\d{12}",
	"SI": r"SI\d{8}",
	"SK": r"SK\d{10}",
	"XI": r"XI\d{9,12}",
}
"""The shape of a VAT ID by its prefix (the longest prefix that matches decides); a prefix that is not here cannot be
checked."""

IBAN = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")
MASKED = re.compile(r"[X*•]{3}")
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
CURRENCY = re.compile(r"[A-Z]{3}")
NOT_ALPHANUMERIC = re.compile(r"[^0-9A-Z]")
WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class Tolerances:
	"""What the checks allow: the rounding difference of one amount (per line where sums run over lines), the years
	a date may lie in, and how many days after the reference date a document may be issued."""

	cent: Decimal = Decimal("0.01")
	earliest: date = date(2015, 1, 1)
	latest: date = date(2030, 12, 31)
	future_days: int = 31


DEFAULT = Tolerances()


@dataclass(frozen=True)
class CheckResult:
	"""The result of one check: which, whether it holds, why not, and the places it is about."""

	check: str
	status: Status
	code: str
	where: tuple[str, ...] = ()


@dataclass(frozen=True)
class Checked:
	"""All results of a reading, in the order of `CORE_CHECKS` and `INFO_CHECKS`."""

	results: tuple[CheckResult, ...]

	def result(self, check: str) -> CheckResult:
		for result in self.results:
			if result.check == check:
				return result
		raise KeyError(check)

	@property
	def failed(self) -> tuple[CheckResult, ...]:
		"""The core checks that failed."""
		return tuple(r for r in self.results if r.check in CORE_CHECKS and r.status == Status.FAILED)

	@property
	def warnings(self) -> tuple[CheckResult, ...]:
		"""The informing checks that failed."""
		return tuple(r for r in self.results if r.check in INFO_CHECKS and r.status == Status.FAILED)

	@property
	def codes(self) -> tuple[str, ...]:
		"""The reason codes of the failed core checks."""
		return tuple(result.code for result in self.failed)

	@property
	def usable(self) -> bool:
		"""Whether the reading may take part in a consensus: no core check failed, and net plus VAT could be
		compared with the gross total."""
		return not self.failed and self.result(TOTALS_CHECK).status == Status.OK

	@property
	def blocking(self) -> tuple[str, ...]:
		"""Why the reading is not usable: the reason codes of the failed core checks, and
		`not_checkable.net_plus_vat_eq_gross` where the totals could not be compared; none for a usable reading."""
		unchecked = self.result(TOTALS_CHECK).status == Status.NOT_CHECKABLE
		return self.codes + ((f"{NOT_CHECKABLE}.{TOTALS_CHECK}",) if unchecked else ())


def amount(text: str) -> Decimal | None:
	"""A number as the structure writes it; None for what is no finite number."""
	try:
		number = Decimal(text.strip())
	except InvalidOperation:
		return None
	return number if number.is_finite() else None


def valid_iban(text: str) -> bool:
	"""Whether an IBAN has the shape of one and the checksum of ISO 7064 mod 97-10; blanks and case are ignored."""
	iban = WHITESPACE.sub("", text).upper()
	if IBAN.fullmatch(iban) is None:
		return False
	return int("".join(str(int(character, 36)) for character in iban[4:] + iban[:4])) % 97 == 1


def vat_id_status(text: str) -> Status:
	"""Whether a VAT ID has the shape its country prefix says; `NOT_CHECKABLE` for none or a prefix without a shape."""
	vat_id = NOT_ALPHANUMERIC.sub("", text.upper())
	for prefix in sorted(VAT_ID_FORMATS, key=len, reverse=True):
		if vat_id.startswith(prefix):
			return Status.OK if re.fullmatch(VAT_ID_FORMATS[prefix], vat_id) else Status.FAILED
	return Status.NOT_CHECKABLE


def _entries(structure: Mapping[str, object], path: str) -> list[tuple[str, str]]:
	"""The filled values at a path of the definition, each with the place it stands, such as `lines[2].quantity`."""
	found: list[tuple[str, object]] = [("", structure)]
	for part in path.split("."):
		step: list[tuple[str, object]] = []
		for where, node in found:
			child = node.get(part) if isinstance(node, Mapping) else None
			here = f"{where}.{part}" if where else part
			if isinstance(child, list):
				step += [(f"{here}[{index}]", entry) for index, entry in enumerate(child, 1)]
			else:
				step.append((here, child))
		found = step
	return [(where, value) for where, value in found if isinstance(value, str) and value.strip()]


@dataclass
class _Reading:
	"""The reading with what the checks share: the amounts parsed once, the tolerances and the reference date."""

	data: Mapping[str, object]
	reference: date
	tolerances: Tolerances
	totals: dict[str, Decimal | None] = field(init=False)
	lines: list[Mapping[str, str]] = field(init=False)
	rows: list[Mapping[str, str]] = field(init=False)

	def __post_init__(self) -> None:
		self.totals = {
			name: abs(number) if (number := amount(text)) is not None else None
			for name, text in self.data["totals"].items()  # type: ignore[attr-defined]
		}
		self.lines = self.data["lines"]  # type: ignore[assignment]
		self.rows = self.data["vat_breakdown"]  # type: ignore[assignment]

	def number(self, values: Mapping[str, str], key: str) -> Decimal | None:
		found = amount(values[key])
		return abs(found) if found is not None else None

	def line_nets(self, total: str = "total_net") -> Decimal | None:
		"""The sum of the net amounts of the lines with their signs, as the total `total` it is compared with is held
		(without sign). A discount line of an invoice reduces it. Where the type of the document gives the sign, the sign
		counts: the lines of an invoice or a receipt add up to a positive sum, and those of a credit note to a sum of the
		sign it prints its total with, whichever way it prints them; a reading whose lines are all printed the other way
		does not add up. Only a type that gives no sign is compared without sign."""
		nets = [amount(line["line_net_amount"]) for line in self.lines]
		if not nets or any(net is None for net in nets):
			return None
		found = sum(nets, Decimal(0))  # type: ignore[arg-type]
		sign = credit_notes.document_sign(str(self.data["document"].get("type") or ""))  # type: ignore[attr-defined]
		if sign is None:
			return abs(found)
		if sign < 0 and (amount(self.data["totals"][total]) or Decimal(0)) < 0:  # type: ignore[index]
			return -found
		return found

	def row_sum(self, key: str) -> Decimal | None:
		values = [self.number(row, key) for row in self.rows]
		return sum(values, Decimal(0)) if values and all(v is not None for v in values) else None  # type: ignore[arg-type]

	def near(self, one: Decimal | None, other: Decimal | None, tolerance: Decimal) -> bool | None:
		return None if one is None or other is None else abs(one - other) <= tolerance

	@property
	def line_tolerance(self) -> Decimal:
		return self.tolerances.cent * max(1, len(self.lines))

	def prints_no_vat(self) -> bool:
		"""Whether the reading prints no VAT: no VAT total or one of 0, no VAT row with a rate or a tax amount, and no
		line with a rate, other than 0. A rate or an amount that is no number counts as printed."""
		vat = [self.data["totals"]["total_vat"]]  # type: ignore[index]
		vat += [row[key] for row in self.rows for key in ("rate", "tax_amount")]
		vat += [line["vat_rate"] for line in self.lines]
		return all(not text.strip() or amount(text) == 0 for text in vat)

	def small_amount_rate(self) -> Decimal | None:
		"""The one rate of an invoice of a small amount of a domestic seller (§ 33 UStDV): it prints its gross total in
		EUR, above 0 and up to 250, and one rate above 0, on at most one VAT row and on its lines, and no net total, no
		VAT total, no base and no tax. None for any other reading."""
		totals, document = self.data["totals"], self.data["document"]
		if any(totals[name].strip() for name in ("total_net", "total_vat")):  # type: ignore[index]
			return None
		if len(self.rows) > 1 or any(
			row[key].strip() for row in self.rows for key in ("taxable_amount", "tax_amount")
		):
			return None
		gross = self.totals["total_gross"]
		if gross is None or not 0 < gross <= SMALL_AMOUNT_LIMIT:
			return None
		if document["currency"].strip().upper() != SMALL_AMOUNT_CURRENCY:  # type: ignore[index]
			return None
		seat = fixed_rules.seat_of(self.data)
		if seat.conflict or seat.country != fixed_rules.HOME_COUNTRY:
			return None
		printed = [row["rate"] for row in self.rows] + [line["vat_rate"] for line in self.lines]
		rates = {amount(text) for text in printed if text.strip()}
		if len(rates) != 1:
			return None
		(rate,) = rates
		return rate if rate is not None and rate > 0 else None


def _result(check: str, holds: bool | None, where: tuple[str, ...] = (), code: str = "") -> CheckResult:
	if holds is None:
		return CheckResult(check, Status.NOT_CHECKABLE, NOT_CHECKABLE)
	if holds:
		return CheckResult(check, Status.OK, OK)
	return CheckResult(check, Status.FAILED, code or FAIL_CODES[check][0], where)


def _amounts_numeric(reading: _Reading) -> CheckResult:
	values = [
		(where, text)
		for path in schema.paths_of(*AMOUNT_KINDS)
		for where, text in _entries(reading.data, path)
	]
	bad = tuple(where for where, text in values if amount(text) is None)
	return _result("amounts_numeric", None if not values else not bad, bad)


def _lines_sum_eq_sum_of_line_net(reading: _Reading) -> CheckResult:
	holds = reading.near(
		reading.line_nets("sum_of_line_net"), reading.totals["sum_of_line_net"], reading.line_tolerance
	)
	return _result("lines_sum_eq_sum_of_line_net", holds, ("totals.sum_of_line_net",))


def _lines_sum_eq_total_net(reading: _Reading) -> CheckResult:
	lines, net = reading.line_nets(), reading.totals["total_net"]
	holds = reading.near(lines, net, reading.line_tolerance)
	if holds is False and lines is not None:
		adjusted = (
			lines + (reading.totals["charges"] or Decimal(0)) - (reading.totals["allowances"] or Decimal(0))
		)
		holds = reading.near(adjusted, net, reading.line_tolerance)
	return _result("lines_sum_eq_total_net", holds, ("totals.total_net",))


def _vat_base_x_rate(reading: _Reading) -> CheckResult:
	bad, seen = [], 0
	for index, row in enumerate(reading.rows, 1):
		rate, base, tax = (reading.number(row, key) for key in ("rate", "taxable_amount", "tax_amount"))
		if rate is None or base is None or tax is None:
			continue
		seen += 1
		same_rate = sum(1 for line in reading.lines if reading.number(line, "vat_rate") == rate)
		tolerance = reading.tolerances.cent * max(1, same_rate or len(reading.lines))
		if abs(base * rate / 100 - tax) > tolerance:
			bad.append(f"vat_breakdown[{index}]")
	return _result("vat_base_x_rate", None if not seen else not bad, tuple(bad))


def _vat_sum_eq_total_vat(reading: _Reading) -> CheckResult:
	tolerance = reading.tolerances.cent * max(1, len(reading.rows))
	holds = reading.near(reading.row_sum("tax_amount"), reading.totals["total_vat"], tolerance)
	return _result("vat_sum_eq_total_vat", holds, ("totals.total_vat",))


def _vat_base_eq_total_net(reading: _Reading) -> CheckResult:
	holds = reading.near(
		reading.row_sum("taxable_amount"), reading.totals["total_net"], reading.line_tolerance
	)
	return _result("vat_base_eq_total_net", holds, ("totals.total_net",))


def _net_plus_vat_eq_gross(reading: _Reading) -> CheckResult:
	net, gross = reading.totals["total_net"], reading.totals["total_gross"]
	vat = (
		reading.totals["total_vat"]
		if reading.totals["total_vat"] is not None
		else reading.row_sum("tax_amount")
	)
	rounding = reading.totals["rounding"] or Decimal(0)
	cent = reading.tolerances.cent
	if net is None or vat is None:
		return _without_vat(reading)
	holds = reading.near(net + vat, gross, cent)
	if holds is False and rounding:
		holds = reading.near(net + vat + rounding, gross, cent)
	return _result("net_plus_vat_eq_gross", holds, ("totals.total_gross",))


def _without_vat(reading: _Reading) -> CheckResult:
	"""The totals of a reading that prints no VAT and gives no net total, or no VAT total: they add up where the gross
	total is given and the net total, or else the bases of the VAT rows, is absent or the gross total. A net total that
	differs from the gross total of such a reading leaves the VAT unread, so nothing can be compared."""
	gross = reading.totals["total_gross"]
	if reading.small_amount_rate() is not None:
		return _result("net_plus_vat_eq_gross", True)
	if gross is None or not reading.prints_no_vat():
		return _result("net_plus_vat_eq_gross", None)
	net = reading.totals["total_net"]
	net = net if net is not None else reading.row_sum("taxable_amount")
	if net is not None and not reading.near(net, gross, reading.tolerances.cent):
		return _result("net_plus_vat_eq_gross", None)
	return _result("net_plus_vat_eq_gross", True)


def _due_eq_gross_minus_prepaid(reading: _Reading) -> CheckResult:
	gross, due = reading.totals["total_gross"], reading.totals["amount_due"]
	prepaid = reading.totals["prepaid"] or Decimal(0)
	rounding = reading.totals["rounding"] or Decimal(0)
	if gross is None:
		return _result("due_eq_gross_minus_prepaid", None)
	holds = reading.near(gross - prepaid, due, reading.tolerances.cent)
	if holds is False and rounding:
		holds = reading.near(gross - prepaid + rounding, due, reading.tolerances.cent)
	return _result("due_eq_gross_minus_prepaid", holds, ("totals.amount_due",))


def _iban_checksum(reading: _Reading) -> CheckResult:
	checked = [
		(where, iban)
		for path in schema.paths_of(Kind.IBAN)
		for where, iban in _entries(reading.data, path)
		if not MASKED.search(iban.upper())
	]
	bad = tuple(where for where, iban in checked if not valid_iban(iban))
	return _result("iban_checksum", None if not checked else not bad, bad)


def _debited_account_not_payee(reading: _Reading) -> CheckResult:
	payment = reading.data["payment"]
	debited = WHITESPACE.sub("", payment["debited_iban"]).upper()  # type: ignore[index]
	if not debited:
		return _result("debited_account_not_payee", None)
	bad = tuple(
		f"payment.accounts[{index}]"
		for index, account in enumerate(payment["accounts"], 1)  # type: ignore[index]
		if account["role"] == "payee" and WHITESPACE.sub("", account["iban"]).upper() == debited
	)
	return _result("debited_account_not_payee", not bad, bad)


def _vat_id_format(reading: _Reading) -> CheckResult:
	statuses = [
		(where, vat_status)
		for path in schema.paths_of(Kind.VAT_ID)
		for where, vat_id in _entries(reading.data, path)
		if (vat_status := vat_id_status(vat_id)) != Status.NOT_CHECKABLE
	]
	bad = tuple(where for where, vat_status in statuses if vat_status == Status.FAILED)
	return _result("vat_id_format", None if not statuses else not bad, bad)


def _date_problems(reading: _Reading) -> dict[str, str]:
	"""The places of the dates that are no date, lie outside the years allowed or are issued too late, by place."""
	problems: dict[str, str] = {}
	limit = reading.reference + timedelta(days=reading.tolerances.future_days)
	for path in schema.paths_of(Kind.DATE):
		for where, text in _entries(reading.data, path):
			try:
				day = date.fromisoformat(text) if ISO_DATE.fullmatch(text) else None
			except ValueError:
				day = None
			if day is None:
				problems[where] = "date_not_iso"
			elif not reading.tolerances.earliest <= day <= reading.tolerances.latest or (
				path == "document.issue_date" and day > limit
			):
				problems[where] = "date_implausible"
	return problems


def _period_reversed(document: Mapping[str, str]) -> bool:
	start, end = document["period_start"], document["period_end"]
	return bool(ISO_DATE.fullmatch(start) and ISO_DATE.fullmatch(end) and start > end)


def _dates_plausible(reading: _Reading) -> CheckResult:
	dates = [where for path in schema.paths_of(Kind.DATE) for where, _text in _entries(reading.data, path)]
	if not dates:
		return _result("dates_plausible", None)
	problems = _date_problems(reading)
	reversed_ = _period_reversed(reading.data["document"])  # type: ignore[arg-type]
	codes = set(problems.values()) | ({"period_reversed"} if reversed_ else set())
	places = tuple(where for where in dates if where in problems) + (
		("document.period_start", "document.period_end") if reversed_ else ()
	)
	code = next((code for code in FAIL_CODES["dates_plausible"] if code in codes), "")
	return _result("dates_plausible", not codes, places, code)


def _due_not_before_issue(reading: _Reading) -> CheckResult:
	issue = reading.data["document"]["issue_date"]  # type: ignore[index]
	due = reading.data["payment"]["due_date"]  # type: ignore[index]
	if not (ISO_DATE.fullmatch(issue) and ISO_DATE.fullmatch(due)):
		return _result("due_not_before_issue", None)
	return _result("due_not_before_issue", due >= issue, ("payment.due_date",))


def _currency_code(reading: _Reading) -> CheckResult:
	values = [pair for path in schema.paths_of(Kind.CURRENCY) for pair in _entries(reading.data, path)]
	bad = tuple(where for where, text in values if CURRENCY.fullmatch(text) is None)
	return _result("currency_code", None if not values else not bad, bad)


def _documents_counted(reading: _Reading) -> CheckResult:
	documents = reading.data["documents"]
	count = documents["count"].strip()  # type: ignore[index]
	entries = len(documents["further"])  # type: ignore[index]
	if not count and not entries:
		return _result("documents_counted", None)
	number = amount(count) if count else None
	return _result("documents_counted", number == entries, ("documents.count",))


def _line_arithmetic(reading: _Reading) -> CheckResult:
	bad, seen = [], 0
	for index, line in enumerate(reading.lines, 1):
		quantity, price, net = (
			reading.number(line, key) for key in ("quantity", "unit_net_price", "line_net_amount")
		)
		if quantity is None or price is None or net is None:
			continue
		seen += 1
		adjustment = (reading.number(line, "charge_amount") or Decimal(0)) - (
			reading.number(line, "allowance_amount") or Decimal(0)
		)
		gap = min(abs(quantity * price + shift - net) for shift in (Decimal(0), adjustment, -adjustment))
		if gap > reading.tolerances.cent * 2:
			bad.append(f"lines[{index}]")
	return _result("line_arithmetic", None if not seen else not bad, tuple(bad))


CHECKS: dict[str, Callable[[_Reading], CheckResult]] = {
	"amounts_numeric": _amounts_numeric,
	"lines_sum_eq_sum_of_line_net": _lines_sum_eq_sum_of_line_net,
	"lines_sum_eq_total_net": _lines_sum_eq_total_net,
	"vat_base_x_rate": _vat_base_x_rate,
	"vat_sum_eq_total_vat": _vat_sum_eq_total_vat,
	"vat_base_eq_total_net": _vat_base_eq_total_net,
	"net_plus_vat_eq_gross": _net_plus_vat_eq_gross,
	"due_eq_gross_minus_prepaid": _due_eq_gross_minus_prepaid,
	"iban_checksum": _iban_checksum,
	"debited_account_not_payee": _debited_account_not_payee,
	"vat_id_format": _vat_id_format,
	"dates_plausible": _dates_plausible,
	"due_not_before_issue": _due_not_before_issue,
	"currency_code": _currency_code,
	"documents_counted": _documents_counted,
	"line_arithmetic": _line_arithmetic,
}


def prints_no_vat(reading: Mapping[str, object]) -> bool:
	"""Whether a reading prints no VAT (`_Reading.prints_no_vat`); a reading that lacks parts of the structure is
	completed first."""
	return _Reading(schema.complete(reading), DEFAULT.earliest, DEFAULT).prints_no_vat()


def small_amount_rate(reading: Mapping[str, object]) -> Decimal | None:
	"""The one rate of an invoice of a small amount (`_Reading.small_amount_rate`); a reading that lacks parts of the
	structure is completed first."""
	return _Reading(schema.complete(reading), DEFAULT.earliest, DEFAULT).small_amount_rate()


def check_reading(
	reading: Mapping[str, object], reference: date, tolerances: Tolerances = DEFAULT
) -> Checked:
	"""Runs every check on a reading. `reference` is the day the document is judged on, such as the day it arrived;
	nothing here reads the clock. A reading that lacks parts of the structure is completed first."""
	prepared = _Reading(schema.complete(reading), reference, tolerances)
	return Checked(tuple(CHECKS[name](prepared) for name in (*CORE_CHECKS, *INFO_CHECKS)))
