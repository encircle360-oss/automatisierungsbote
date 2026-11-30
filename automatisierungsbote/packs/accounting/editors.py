"""The editors of the two JSON fields of the Bank Posting Settings, `own_banks` and `liabilities`, without Frappe.

The form shows each field as rows: one per Bank Account of the company with the names and IBANs of its own bank, and
the liability accounts and payees. The stored format is unchanged (`settings.py`); a value written by hand in the
documented form opens, and one that does not fit the rows opens as nothing, so that it is corrected as JSON.

What the editors write is the JSON a person would write (`core.canonical.written_json`): keys sorted, two spaces of
indentation, one item per line, characters as they are. An entry, a list or a party that is empty is left out; the
period of an account is always written, `month` when none is given; a valid IBAN is written without blanks and in
upper case, an invalid one as it was typed, so that the validation names it.

The problems are those of the validation of the settings (`settings.problems`, `settings.account_problems`,
`settings.bank_account_problems`), asked of each row on its own, so that each is named with the row it is in."""

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from automatisierungsbote.core.canonical import written_json
from automatisierungsbote.core.observed import masked
from automatisierungsbote.packs.accounting import starter
from automatisierungsbote.packs.accounting.normalise import normalise_iban
from automatisierungsbote.packs.accounting.reading import GRANULARITIES
from automatisierungsbote.packs.accounting.settings import (
	LIABILITY_ACCOUNT_KEYS,
	LIABILITY_KEYS,
	PAYEE_KEYS,
	SEPARATOR,
	AccountInfo,
	Problem,
	_own_banks_form,
	account_problems,
	bank_account_problems,
	problems,
)

OWN_BANKS, LIABILITIES = "own_banks", "liabilities"
ACCOUNT, PAYEE = "account", "payee"
"""The kinds of rows of the liabilities, by which a problem names its place."""
ROLES = tuple(dict.fromkeys(starter.LIABILITY_ROLES.values()))
"""The roles of liability accounts the pack knows; the settings take any plain name as a role."""
ROLE_LABELS = {role: starter.TITLES[case] for case, role in starter.LIABILITY_ROLES.items()}
PERIODS = GRANULARITIES


@dataclass(frozen=True)
class Located:
	"""A problem of the validation with its place: the Bank Account of an own bank, or the kind and number from 1 of a
	row of the liabilities; a problem no row explains has neither."""

	place: str
	row: int
	problem: Problem


def _stored(value: object) -> object:
	"""The stored value as data: None when empty, and False when it is no JSON."""
	if not isinstance(value, str):
		return value
	if not value.strip():
		return None
	try:
		return json.loads(value)
	except ValueError:
		return False


def _items(value: object, separator: re.Pattern[str]) -> list[str]:
	"""The entries of a field of a row: a text split by the separator or a list, stripped, empty ones left out, each
	once."""
	if value is None:
		return []
	items = (
		separator.split(value) if isinstance(value, str) else value if isinstance(value, list) else [value]
	)
	texts = (item.strip() if isinstance(item, str) else str(item) for item in items)
	return list(dict.fromkeys(text for text in texts if text))


def _names(value: object) -> list[str]:
	return _items(value, re.compile(r"\r?\n"))


def _ibans(value: object) -> list[str]:
	return list(dict.fromkeys(normalise_iban(item) or item for item in _items(value, SEPARATOR)))


def own_banks_rows(stored: object, bank_accounts: Sequence[str]) -> list[dict[str, object]] | None:
	"""A row for each Bank Account of the company, in the order given, with the names and IBANs stored for it, and
	a row for each other Bank Account the value names; None when the value does not have the documented form."""
	value = _stored(stored)
	value = {} if value is None else value
	if not _own_banks_form(value):
		return None

	def row(name: str, of_company: bool) -> dict[str, object]:
		entry = value.get(name, {})
		return {
			"bank_account": name,
			"names": "\n".join(entry.get("names", [])),
			"ibans": "\n".join(entry.get("ibans", [])),
			"of_company": of_company,
		}

	rows = [row(name, True) for name in bank_accounts]
	return rows + [row(name, False) for name in value if name not in bank_accounts]


def own_banks_value(rows: Iterable[Mapping[str, object]]) -> str | None:
	"""The value of the field from the rows of the editor, or None when no row names anything."""
	entries: dict[str, dict[str, list[str]]] = {}
	for row in rows:
		key = str(row.get("bank_account") or "").strip()
		found = {"names": _names(row.get("names")), "ibans": _ibans(row.get("ibans"))}
		for part, items in found.items():
			if items:
				entry = entries.setdefault(key, {})
				entry[part] = list(dict.fromkeys([*entry.get(part, []), *items]))
	return written_json(entries) if entries else None


def own_bank_problems(company: str, value: str | None, owners: Mapping[str, str | None]) -> list[Located]:
	"""The problems of the own banks, each with its Bank Account; `owners` gives the company of each Bank Account
	that is a company account."""
	found = []
	for name, entry in json.loads(value or "{}").items():
		found += [Located(name, 0, item) for item in problems({OWN_BANKS: json.dumps({name: entry})}, ())]
		found += [
			Located(name, 0, item) for item in bank_account_problems(company, [(OWN_BANKS, owners.get(name))])
		]
	return found


def own_banks_summary(stored: object) -> list[dict[str, object]] | None:
	"""Per Bank Account, by name, its names and masked IBANs; None when the value does not have the documented form."""
	value = _stored(stored)
	value = {} if value is None else value
	if not _own_banks_form(value):
		return None
	return [
		{
			"bank_account": name,
			"names": list(value[name].get("names", [])),
			"ibans": [masked(iban) for iban in value[name].get("ibans", [])],
		}
		for name in sorted(value)
	]


def _strings(value: object) -> bool:
	return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _fits(value: object, keys: frozenset[str], texts: Iterable[str], lists: Iterable[str]) -> bool:
	return (
		isinstance(value, dict)
		and set(value) <= keys
		and all(isinstance(value.get(key, ""), str) for key in texts)
		and all(_strings(value.get(key, [])) for key in lists)
	)


def _readable(value: object) -> bool:
	"""Whether the liabilities fit the rows of the editor, whether or not the validation takes them."""
	if not isinstance(value, dict) or not set(value) <= LIABILITY_KEYS:
		return False
	accounts, payees = value.get("accounts", []), value.get("payees", [])
	return (
		isinstance(accounts, list)
		and isinstance(payees, list)
		and all(_fits(item, LIABILITY_ACCOUNT_KEYS, ("role", "account", "period"), ()) for item in accounts)
		and all(
			_fits(item, PAYEE_KEYS, (), ("roles", "ibans", "creditor_ids"))
			and (item.get("party") is None or isinstance(item.get("party"), str))
			for item in payees
		)
	)


def _liabilities(stored: object) -> dict | None:
	value = _stored(stored)
	value = {} if value is None else value
	return value if _readable(value) else None


def _account_row(item: Mapping[str, str]) -> dict[str, str]:
	return {
		"role": item.get("role", ""),
		"account": item.get("account", ""),
		"period": item.get("period", "month"),
	}


def liabilities_rows(stored: object) -> dict[str, list[dict[str, object]]] | None:
	"""The liability accounts and the payees as rows; None when the value does not fit them."""
	value = _liabilities(stored)
	if value is None:
		return None
	return {
		"accounts": [_account_row(item) for item in value.get("accounts", [])],
		"payees": [
			{
				"roles": list(item.get("roles", [])),
				"ibans": "\n".join(item.get("ibans", [])),
				"creditor_ids": "\n".join(item.get("creditor_ids", [])),
				"party": item.get("party") or "",
			}
			for item in value.get("payees", [])
		],
	}


def _text(value: object) -> str:
	return value.strip() if isinstance(value, str) else ""


def liabilities_value(
	accounts: Iterable[Mapping[str, object]], payees: Iterable[Mapping[str, object]]
) -> str | None:
	"""The value of the field from the rows of the editor, or None when no row names anything."""
	written: dict[str, list[dict[str, object]]] = {}
	for row in accounts:
		role, account = _text(row.get("role")), _text(row.get("account"))
		if role or account:
			period = _text(row.get("period")) or "month"
			written.setdefault("accounts", []).append({"role": role, "account": account, "period": period})
	for row in payees:
		payee: dict[str, object] = {"roles": _names(row.get("roles"))}
		for key, items in (
			("ibans", _ibans(row.get("ibans"))),
			("creditor_ids", _names(row.get("creditor_ids"))),
		):
			if items:
				payee[key] = items
		if party := _text(row.get("party")):
			payee["party"] = party
		if payee != {"roles": []}:
			written.setdefault("payees", []).append(payee)
	return written_json(written) if written else None


def _problems_of(accounts: list, payees: list) -> tuple[Problem, ...]:
	return problems({LIABILITIES: json.dumps({"accounts": accounts, "payees": payees})}, ())


def liability_problems(
	company: str, value: str | None, accounts: Mapping[str, AccountInfo | None]
) -> list[Located]:
	"""The problems of the liabilities, each with its row: a row of an account that is not well formed alone or
	repeats the role of a row before it, and the ledger account it names, then a payee that does not fit the accounts
	that are well formed. `accounts` gives what the site knows of each ledger account a row names."""
	data = _liabilities(value)
	if data is None:
		return [Located("", 0, item) for item in problems({LIABILITIES: value}, ())]
	found: list[Located] = []
	good: list[dict] = []
	for number, row in enumerate(data.get("accounts", []), start=1):
		alone = _problems_of([row], [])
		repeats = tuple(dict.fromkeys(item for other in good for item in _problems_of([other, row], [])))
		found += [Located(ACCOUNT, number, item) for item in alone or repeats]
		if row.get("account"):
			found += [
				Located(ACCOUNT, number, item)
				for item in account_problems(company, [(LIABILITIES, accounts.get(row["account"]))])
			]
		if not alone and not repeats:
			good.append(row)
	for number, row in enumerate(data.get("payees", []), start=1):
		found += [Located(PAYEE, number, item) for item in _problems_of(good, [row])]
	explained = {item.problem for item in found}
	whole = problems({LIABILITIES: value}, ()) if value else ()
	return found + [Located("", 0, item) for item in dict.fromkeys(whole) if item not in explained]


def liabilities_summary(stored: object) -> dict[str, list[dict[str, object]]] | None:
	"""Each account with its role and period, and each payee with its roles, the number of its IBANs and creditor ids
	and its party; None when the value does not fit the rows."""
	value = _liabilities(stored)
	if value is None:
		return None
	return {
		"accounts": [_account_row(item) for item in value.get("accounts", [])],
		"payees": [
			{
				"roles": list(item.get("roles", [])),
				"ibans": len(item.get("ibans", [])),
				"creditor_ids": len(item.get("creditor_ids", [])),
				"party": item.get("party") or "",
			}
			for item in value.get("payees", [])
		],
	}


def payee_ibans(stored: object, role: str) -> tuple[str, ...] | None:
	"""The valid IBANs of the payees of a role, each once, without blanks and in upper case; None when no payee has
	the role or the value does not fit the rows."""
	value = _liabilities(stored)
	payees = [item for item in (value or {}).get("payees", []) if role in item.get("roles", [])]
	if not payees:
		return None
	found = (normalise_iban(entry) for item in payees for entry in item.get("ibans", []))
	return tuple(dict.fromkeys(iban for iban in found if iban is not None))


def add_payee_ibans(stored: object, role: str, ibans: Iterable[str]) -> str | None:
	"""The value with the valid IBANs among `ibans` that no payee of the role has yet added to the first payee of the
	role, written as the editor writes it; None when no payee has the role or the value does not fit the rows."""
	rows = liabilities_rows(stored)
	known = payee_ibans(stored, role)
	if rows is None or known is None:
		return None
	added = [
		iban
		for iban in dict.fromkeys(normalise_iban(value) for value in ibans)
		if iban is not None and iban not in known
	]
	payees = rows["payees"]
	first = next(index for index, row in enumerate(payees) if role in row["roles"])  # type: ignore[operator]
	payees[first] = {
		**payees[first],
		"ibans": "\n".join(value for value in (payees[first]["ibans"], *added) if value),
	}
	return liabilities_value(rows["accounts"], payees)


def liability_account_allowed(company: str, account: AccountInfo) -> bool:
	"""Whether the settings take an account as a liability account of the company, as the editor offers it."""
	return not account_problems(company, [(LIABILITIES, account)])


def labelled_roles(
	rows: Iterable[Mapping[str, object]], labels: Mapping[str, str]
) -> list[dict[str, object]]:
	"""The rows of the liability accounts with the label of each role the pack knows in place of the role, as the
	table of the editor shows them; a role of its own stays as it is."""
	return [{**row, "role": labels.get(str(row.get("role")), row.get("role"))} for row in rows]


def stored_roles(rows: Iterable[Mapping[str, object]], labels: Mapping[str, str]) -> list[dict[str, object]]:
	"""The rows of the editor with the role of each label in place of the label, and any other role as typed."""
	roles = {label: role for role, label in labels.items()}
	return [
		{**row, "role": roles.get(row["role"].strip(), row["role"].strip())}
		if isinstance(row.get("role"), str)
		else dict(row)
		for row in rows
	]
