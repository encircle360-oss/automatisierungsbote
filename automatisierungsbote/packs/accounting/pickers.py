"""The pickers of the payment service's fields of the Bank Posting Settings, without Frappe.

`service_event_codes`: the event codes the rows of the service's Bank Account carry, each with the number of its
rows, the directions seen and the date of its latest row; a code the field holds that the data lacks stays listed.
Only the codes whose meaning the documentation of the starter rules gives have one (`EVENT_CODE_MEANINGS`).

`service_counterparty_ibans`: the IBANs of the rows of the company's other Bank Accounts that carry the bank
reference of a row of the service, within the transfer window, the way a transfer of the service is paired
(`transfers.carries`). An IBAN leaves the server only masked and behind a key that only the server reads back
(`iban_key`), so the browser learns in full only the IBANs a person chooses for the field.

Both fields keep their format, one entry per line (`settings.lines`): what the field holds and stays chosen keeps
its place and spelling, a new entry follows, and an entry the picker cannot read stays as it was typed."""

import hashlib
import hmac
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from automatisierungsbote.packs.accounting.editors import masked
from automatisierungsbote.packs.accounting.normalise import (
	is_unknown,
	normalise_iban,
	normalise_identifier,
	same,
)
from automatisierungsbote.packs.accounting.records import BankRow
from automatisierungsbote.packs.accounting.settings import lines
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
	"""The key under which an IBAN travels to the browser: a keyed hash of the IBAN within its scope, such as the user
	and the company, that only the holder of the secret can compute."""
	key = secret.encode() if isinstance(secret, str) else secret
	return hmac.new(key, f"{scope}\n{iban}".encode(), hashlib.sha256).hexdigest()[:32]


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
