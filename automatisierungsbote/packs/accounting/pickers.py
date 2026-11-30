"""The pickers of the payment service's fields of the Bank Posting Settings, without Frappe.

`service_event_codes`: the event codes the rows of the service's Bank Account carry, each with the number of its
rows, the directions seen and the date of its latest row; a code the field holds that the data lacks stays listed.
Only the codes whose meaning the documentation of the starter rules gives have one (`EVENT_CODE_MEANINGS`).

`service_counterparty_ibans`: the IBANs of the rows of the company's other Bank Accounts that carry the bank
reference of a row of the service, within the transfer window, the way a transfer of the service is paired
(`transfers.carries`). An IBAN leaves the server only masked and behind a key that only the server reads back
(`iban_key`), so the browser learns in full only the IBANs a person chooses for the field.

`tax_office_ibans`: the counterparty IBANs of the company's rows whose text reads completely as a text of the tax
office (`reads_as_tax_office`), that are not yet IBANs of the payee of the wage tax, each with the number of its rows,
deposits and withdrawals and the date of its latest row; they travel masked and under keys as above, and the chosen
ones are added to that payee (`editors.add_payee_ibans`).

`observed_values`: what the latest rows of a company show of an observed fact, for "Choose from the rows" in the
condition of a rule (`core.observed`); an IBAN travels from there under a key as from the settings' picker.

Both fields keep their format, one entry per line (`settings.lines`): what the field holds and stays chosen keeps
its place and spelling, a new entry follows, and an entry the picker cannot read stays as it was typed."""

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from automatisierungsbote.core.observed import Seen, masked, ordered, value_key
from automatisierungsbote.packs.accounting.normalise import (
	is_unknown,
	normalise_iban,
	normalise_identifier,
	same,
)
from automatisierungsbote.packs.accounting.records import BankRow
from automatisierungsbote.packs.accounting.settings import lines
from automatisierungsbote.packs.accounting.shared import amount_of
from automatisierungsbote.packs.accounting.taxes import TaxKind, read_tax_text
from automatisierungsbote.packs.accounting.transfers import carries

DEPOSIT, WITHDRAWAL = "deposit", "withdrawal"
EVENT_CODE_MEANINGS: Mapping[str, str] = {
	"T0300": "Deposit from the bank",
	"T0400": "Withdrawal to the bank",
	"T0403": "Withdrawal to the bank",
}
"""The event codes of the transfers between a payment service and the bank that the documentation names (Example:
roles in SKR03), with their meaning; no other code is given one."""


@dataclass(frozen=True)
class SeenCode:
	"""What the rows of the service's Bank Account with one spelling of an event code show."""

	code: str | None
	rows: int
	deposits: int = 0
	withdrawals: int = 0
	latest: date | None = None


def _meaning(code: str) -> str:
	return EVENT_CODE_MEANINGS.get(normalise_identifier(code) or "", "")


def _unique(entries: Iterable[str], normalise: Callable[[str], str | None]) -> dict[str, str]:
	"""Each entry by its normalised form, the first spelling kept; an entry without one is left out."""
	found: dict[str, str] = {}
	for entry in entries:
		key = normalise(entry)
		if key is not None and key not in found:
			found[key] = entry
	return found


@dataclass
class _Counted:
	code: str
	rows: int = 0
	deposits: int = 0
	withdrawals: int = 0
	latest: date | None = None

	def add(self, item: SeenCode) -> None:
		self.rows += item.rows
		self.deposits += item.deposits
		self.withdrawals += item.withdrawals
		if item.latest is not None and (self.latest is None or item.latest > self.latest):
			self.latest = item.latest


def event_code_choices(seen: Iterable[SeenCode], stored: object) -> list[dict[str, object]]:
	"""One entry per event code, by its normalised form and in its order: the codes the data shows, counted
	together over their spellings, and the codes the field holds, which are chosen."""
	counted: dict[str, _Counted] = {}
	for item in seen:
		key = normalise_identifier(item.code)
		if key is not None:
			counted.setdefault(key, _Counted(str(item.code).strip())).add(item)
	chosen = _unique(lines(stored), normalise_identifier)
	choices = []
	for key in sorted(counted.keys() | chosen.keys()):
		entry = counted.get(key, _Counted(""))
		code = chosen.get(key) or entry.code
		choices.append(
			{
				"code": code,
				"meaning": _meaning(code),
				"rows": entry.rows,
				"directions": [
					name
					for name, rows in ((DEPOSIT, entry.deposits), (WITHDRAWAL, entry.withdrawals))
					if rows
				],
				"latest": entry.latest.isoformat() if entry.latest is not None else "",
				"seen": key in counted,
				"chosen": key in chosen,
			}
		)
	return choices


def _entries(chosen: object) -> list[str]:
	items = chosen if isinstance(chosen, list | tuple) else []
	return [entry for item in items if isinstance(item, str) for entry in lines(item)]


def event_codes_value(stored: object, chosen: object) -> str | None:
	"""The field from the chosen codes: those the field holds in its order and spelling, then the others in the
	order chosen; None when none is chosen."""
	wanted = _unique(_entries(chosen), normalise_identifier)
	kept = [code for key, code in _unique(lines(stored), normalise_identifier).items() if key in wanted]
	added = [code for key, code in wanted.items() if key not in {normalise_identifier(item) for item in kept}]
	return "\n".join([*kept, *added]) or None


def event_codes_summary(stored: object) -> list[dict[str, str]]:
	"""Each code of the field once, with its meaning where the documentation gives one."""
	return [
		{"code": code, "meaning": _meaning(code)}
		for code in _unique(lines(stored), normalise_identifier).values()
	]


def paired_ibans(
	service_rows: Iterable[BankRow], bank_rows: Iterable[BankRow], window_days: int
) -> list[tuple[str, int]]:
	"""The counterparty IBANs of the bank rows that carry the bank reference of a row of the service, of the same
	company, on another Bank Account and at most `window_days` apart by booking date, each with the number of such
	rows: the most rows first, then by IBAN."""
	dated: list[tuple[date, str, BankRow]] = sorted(
		(
			(row.booking_date, iban, row)
			for row in bank_rows
			if row.booking_date is not None and (iban := normalise_iban(row.counterparty_iban)) is not None
		),
		key=lambda item: item[0],
	)
	days = [day for day, _iban, _row in dated]
	window = timedelta(days=window_days)
	paired: dict[str, set[str]] = {}
	for service in service_rows:
		if service.booking_date is None or is_unknown(service.source_bank_reference):
			continue
		low = bisect_left(days, service.booking_date - window)
		high = bisect_right(days, service.booking_date + window)
		for _day, iban, row in dated[low:high]:
			if (
				same(row.company, service.company)
				and not same(row.account, service.account)
				and carries(row, service)
			):
				paired.setdefault(iban, set()).add(row.key)
	return sorted(((iban, len(keys)) for iban, keys in paired.items()), key=lambda item: (-item[1], item[0]))


def iban_key(secret: str | bytes, scope: str, iban: str) -> str:
	"""The key under which an IBAN travels to the browser, as every observed value travels (`observed.value_key`)."""
	return value_key(secret, scope, iban)


def field_ibans(stored: object) -> list[str]:
	"""Each valid IBAN of the field once, without blanks and in upper case."""
	return list(_unique(lines(stored), normalise_iban))


def iban_choices(
	found: Sequence[tuple[str, int]], stored: object, key: Callable[[str], str]
) -> list[dict[str, object]]:
	"""The IBANs found, in their order, then those of the field the data lacks, each masked and under its key; an
	IBAN of the field is chosen. An entry of the field that is no IBAN is not offered."""
	in_field = field_ibans(stored)
	counts = dict(found)
	return [
		{
			"key": key(iban),
			"masked": masked(iban),
			"rows": counts.get(iban, 0),
			"seen": iban in counts,
			"chosen": iban in in_field,
		}
		for iban in [*counts, *(iban for iban in in_field if iban not in counts)]
	]


def chosen_ibans(keys: object, offered: Iterable[str], key: Callable[[str], str]) -> list[str]:
	"""The IBANs offered whose key is among the keys; a key of nothing offered names nothing."""
	wanted = {item for item in keys if isinstance(item, str)} if isinstance(keys, list | tuple) else set()
	return [iban for iban in offered if key(iban) in wanted]


def ibans_value(stored: object, chosen: Iterable[str]) -> str | None:
	"""The field from the chosen IBANs: the entries of the field that are chosen, as typed, and those that are no
	IBAN, then the other chosen IBANs without blanks; None when nothing is left."""
	wanted = [iban for iban in dict.fromkeys(normalise_iban(item) for item in chosen) if iban is not None]
	kept: dict[str, str] = {}
	for entry in lines(stored):
		kept.setdefault(normalise_iban(entry) or entry, entry)
	written = [entry for key, entry in kept.items() if key in wanted or normalise_iban(entry) is None]
	return "\n".join([*written, *(iban for iban in wanted if iban not in kept)]) or None


def ibans_summary(stored: object) -> list[str] | None:
	"""Each IBAN of the field once, masked; None when an entry is no IBAN, so that the field is corrected as text."""
	entries = lines(stored)
	if any(normalise_iban(entry) is None for entry in entries):
		return None
	return [masked(iban) for iban in field_ibans(stored)]


def reads_as_tax_office(text: object) -> bool:
	"""Whether a text reads completely as one of the tax office, as the rule of the tax office reads it
	(`taxes.read_tax_text`), and names a tax other than the trade tax, which the municipality collects. A tax word in a
	text the reader does not read completely, such as an invoice that names its value added tax, is no evidence."""
	read = read_tax_text(text)
	return read.certain and any(part.kind is not TaxKind.TRADE_TAX for part in read.value or ())


@dataclass(frozen=True)
class SeenIban:
	"""What the rows of one counterparty IBAN show: their number, how many are deposits and withdrawals, and the date
	of the latest."""

	iban: str
	rows: int
	deposits: int = 0
	withdrawals: int = 0
	latest: date | None = None


def tax_office_ibans(rows: Iterable[BankRow], known: Iterable[str]) -> list[SeenIban]:
	"""The counterparty IBANs of the rows whose text reads as one of the tax office (`reads_as_tax_office`), except the
	`known` ones, each with its rows: the most rows first, then the latest first, then by IBAN."""
	skipped = {iban for iban in (normalise_iban(item) for item in known) if iban is not None}
	found: dict[str, SeenIban] = {}
	for row in rows:
		iban = normalise_iban(row.counterparty_iban)
		if iban is None or iban in skipped or not reads_as_tax_office(row.text):
			continue
		seen = found.get(iban, SeenIban(iban, 0))
		amount = amount_of(row)
		signed = amount if isinstance(amount, Decimal) else Decimal(0)
		latest = max((day for day in (seen.latest, row.booking_date) if day is not None), default=None)
		found[iban] = SeenIban(
			iban, seen.rows + 1, seen.deposits + (signed > 0), seen.withdrawals + (signed < 0), latest
		)
	return sorted(
		found.values(), key=lambda item: (-item.rows, -(item.latest or date.min).toordinal(), item.iban)
	)


def tax_office_iban_choices(found: Iterable[SeenIban], key: Callable[[str], str]) -> list[dict[str, object]]:
	"""The IBANs found, in their order, each masked and under its key, with what its rows show."""
	return [
		{
			"key": key(item.iban),
			"masked": masked(item.iban),
			"rows": item.rows,
			"deposits": item.deposits,
			"withdrawals": item.withdrawals,
			"latest": item.latest.isoformat() if item.latest is not None else "",
		}
		for item in found
	]


DIRECTION_LABELS: Mapping[str, str] = {DEPOSIT: "Deposit", WITHDRAWAL: "Withdrawal"}


@dataclass
class _Observed:
	rows: int = 0
	latest: date | None = None
	directions: set[str] | None = None
	names: Counter[str] | None = None


def observed_values(
	rows: Iterable[tuple[Mapping[str, object], Mapping[str, object]]], fact: str
) -> list[Seen]:
	"""Each value of a fact on the rows, given as the fields of each row with its facts and the latest row first: the
	number of its rows, the directions seen, the date of its latest row and the counterparty's name the rows spell
	most often, the latest spelling among equals; the most rows first (`observed.ordered`)."""
	found: dict[str, _Observed] = {}
	for values, facts in rows:
		value = facts.get(fact)
		if not isinstance(value, str) or not value:
			continue
		entry = found.setdefault(value, _Observed(directions=set(), names=Counter()))
		entry.rows += 1
		day = facts.get("booking_date")
		if isinstance(day, date) and (entry.latest is None or day > entry.latest):
			entry.latest = day
		if facts.get("direction") in DIRECTION_LABELS:
			entry.directions.add(str(facts["direction"]))  # type: ignore[union-attr]
		name = values.get("bank_party_name")
		if isinstance(name, str) and name.strip():
			entry.names[name.strip()] += 1  # type: ignore[index]
	return ordered(
		Seen(
			value,
			entry.rows,
			entry.latest,
			entry.names.most_common(1)[0][0] if entry.names else None,
			tuple(label for key, label in DIRECTION_LABELS.items() if key in (entry.directions or ())),
		)
		for value, entry in found.items()
	)
