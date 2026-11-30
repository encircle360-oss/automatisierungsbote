"""The settings of the accounting pack for one company, read from the values of its Bank Posting Settings, and the
problems that keep them from being saved.

Two fields hold JSON, because their entries need lists of their own:

- `own_banks`: per Bank Account of the company, how its own bank appears as the counterparty of a fee or interest
  row: `{"<Bank Account>": {"names": ["..."], "ibans": ["..."]}}`;
- `liabilities`: the liability accounts by role, with the period their liabilities are counted in, and the payees
  of the liabilities: `{"accounts": [{"role": "wage_tax", "account": "<Account>", "period": "month"}],
  "payees": [{"roles": ["wage_tax"], "ibans": ["..."], "creditor_ids": ["..."], "party": "<Party>"}]}`.

Reading never raises: what cannot be read is left empty, so the decisions that need it are not certain. The checks
before saving name each problem with the field it is in."""

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.pattern import PatternError, compile_pattern
from automatisierungsbote.packs.accounting.liabilities import LiabilityPayee
from automatisierungsbote.packs.accounting.normalise import is_unknown, normalise_iban
from automatisierungsbote.packs.accounting.reading import (
	GRANULARITIES,
	NamedCounterparties,
	site_amount,
	site_date,
)

DEFAULT_WINDOW_DAYS = 5
SEPARATOR = re.compile(r"[\n,;]")
OWN_BANK_KEYS = frozenset({"names", "ibans"})
LIABILITY_KEYS = frozenset({"accounts", "payees"})
LIABILITY_ACCOUNT_KEYS = frozenset({"role", "account", "period"})
PAYEE_KEYS = frozenset({"roles", "ibans", "creditor_ids", "party"})

ACCOUNT_FIELDS: Mapping[str, tuple[str, ...]] = {
	"transit_account": ("Asset", "Liability"),
	"fee_expense_account": ("Expense",),
	"interest_income_account": ("Income",),
	"liabilities": ("Liability",),
}
"""The fields that name ledger accounts, with the root types their accounts may have."""
CASH_TYPES = frozenset({"Bank", "Cash"})
TAX_TYPE = "Tax"


class TEXTS(StrEnum):
	"""The messages of the problems; `{0}` is the label of the field, `{1}` the value at fault."""

	PATTERN = "{0} is not a pattern of the safe subset."
	IBAN = "{0} holds an IBAN with wrong check digits: {1}."
	WINDOW = "{0} must be a whole number of days from 0 up."
	AMOUNT = "{0} must not be negative."
	FORM = "{0} does not have the documented form."
	MISSING = "{0} names an account that does not exist."
	COMPANY = "{0} names an account of another company."
	GROUP = "{0} names a group account."
	DISABLED = "{0} names a disabled account."
	KIND = "{0} names an account of the wrong root type."
	TRANSIT_TYPE = "{0} must not name a Bank or Cash account, because ERPNext counts every such line in the clearance of a voucher."
	TAX = "{0} names a tax account, which only a liability account may be."
	BANK_ACCOUNT = "{0} names a Bank Account that is not a Bank Account of the company."


@dataclass(frozen=True)
class Problem:
	field: str
	text: TEXTS
	detail: str = ""


@dataclass(frozen=True)
class OwnBank:
	names: tuple[str, ...] = ()
	ibans: tuple[str, ...] = ()


@dataclass(frozen=True)
class LiabilityAccount:
	role: str
	account: str
	period: str = "month"


@dataclass(frozen=True)
class AccountInfo:
	"""What the site knows of a ledger account that a setting names."""

	company: str
	root_type: str
	account_type: str
	is_group: bool
	disabled: bool


@dataclass(frozen=True)
class BankPostingSettings:
	company: str
	start_date: date | None = None
	transit_account: str | None = None
	window_days: int | None = DEFAULT_WINDOW_DAYS
	max_automatic_amount: Decimal | None = None
	sales_invoice_pattern: str | None = None
	purchase_invoice_pattern: str | None = None
	fee_expense_account: str | None = None
	interest_income_account: str | None = None
	own_banks: tuple[tuple[str, OwnBank], ...] = ()
	service_bank_account: str | None = None
	service_event_codes: tuple[str, ...] = ()
	service_counterparty_ibans: tuple[str, ...] = ()
	liability_accounts: tuple[LiabilityAccount, ...] = ()
	payees: tuple[LiabilityPayee, ...] = field(default=())
	stopped_ibans: tuple[str, ...] = ()

	def own_bank(self, bank_account: str) -> OwnBank:
		return dict(self.own_banks).get(bank_account, OwnBank())

	def liability_account(self, role: str) -> LiabilityAccount | None:
		return next((item for item in self.liability_accounts if item.role == role), None)


def named_counterparties(settings: BankPostingSettings) -> NamedCounterparties:
	"""The counterparties the settings name for rules of their own, each once: the IBANs of the payment service and
	the IBANs and creditor ids of the payees of the liabilities."""
	return NamedCounterparties(
		tuple(dict.fromkeys(settings.service_counterparty_ibans)),
		tuple(dict.fromkeys(iban for payee in settings.payees for iban in payee.ibans)),
		tuple(dict.fromkeys(item for payee in settings.payees for item in payee.creditor_ids)),
	)


def lines(value: object) -> tuple[str, ...]:
	"""The entries of a field that holds one per line or separated by commas, or of a list of strings."""
	items = SEPARATOR.split(value) if isinstance(value, str) else value if isinstance(value, list) else []
	return tuple(item.strip() for item in items if isinstance(item, str) and item.strip())


def _text(value: object) -> str | None:
	return None if is_unknown(value) or not isinstance(value, str) else value.strip()


def _json(value: object) -> object:
	if not isinstance(value, str):
		return value
	if not value.strip():
		return None
	try:
		return json.loads(value)
	except ValueError:
		return False


def _strings(value: object) -> bool:
	return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _own_banks_form(value: object) -> bool:
	return isinstance(value, dict) and all(
		isinstance(key, str)
		and isinstance(entry, dict)
		and set(entry) <= OWN_BANK_KEYS
		and all(_strings(item) for item in entry.values())
		for key, entry in value.items()
	)


def _liability_form(value: object) -> bool:
	if not isinstance(value, dict) or not set(value) <= LIABILITY_KEYS:
		return False
	accounts, payees = value.get("accounts", []), value.get("payees", [])
	if not isinstance(accounts, list) or not isinstance(payees, list):
		return False
	roles = []
	for account in accounts:
		if (
			not isinstance(account, dict)
			or not set(account) <= LIABILITY_ACCOUNT_KEYS
			or not is_name(account.get("role"))
			or not _text(account.get("account"))
			or account.get("period", "month") not in GRANULARITIES
		):
			return False
		roles.append(account["role"])
	if len(set(roles)) != len(roles):
		return False
	for payee in payees:
		if not isinstance(payee, dict) or not set(payee) <= PAYEE_KEYS:
			return False
		payee_roles, ibans, ids = payee.get("roles"), payee.get("ibans", []), payee.get("creditor_ids", [])
		if (
			not _strings(payee_roles)
			or not payee_roles
			or not set(payee_roles) <= set(roles)
			or not _strings(ibans)
			or not _strings(ids)
			or not (ibans or ids)
			or not (payee.get("party") is None or isinstance(payee.get("party"), str))
		):
			return False
	return True


def _ibans(values: Iterable[str]) -> tuple[str, ...]:
	return tuple(iban for iban in (normalise_iban(item) for item in values) if iban is not None)


def read_settings(
	values: Mapping[str, object], stop_rows: Iterable[Mapping[str, object]]
) -> BankPostingSettings:
	"""The settings of a company from the values of its document and the rows of its stop list."""
	window = values.get("transfer_window_days")
	if window is None:
		window = DEFAULT_WINDOW_DAYS
	elif isinstance(window, bool) or not isinstance(window, int) or window < 0:
		window = None
	cap = site_amount(values.get("max_automatic_amount"))
	own = _json(values.get("own_banks"))
	own_banks = (
		tuple(
			(key, OwnBank(lines(entry.get("names")), _ibans(entry.get("ibans", ()))))
			for key, entry in own.items()
		)
		if _own_banks_form(own)
		else ()
	)
	liabilities = _json(values.get("liabilities"))
	accounts: tuple[LiabilityAccount, ...] = ()
	payees: tuple[LiabilityPayee, ...] = ()
	if _liability_form(liabilities):
		accounts = tuple(
			LiabilityAccount(item["role"], item["account"].strip(), item.get("period", "month"))
			for item in liabilities.get("accounts", [])
		)
		payees = tuple(
			LiabilityPayee(
				tuple(item["roles"]),
				_ibans(item.get("ibans", [])),
				lines(item.get("creditor_ids", [])),
				_text(item.get("party")),
			)
			for item in liabilities.get("payees", [])
		)
	return BankPostingSettings(
		company=_text(values.get("company")) or "",
		start_date=site_date(values.get("start_date")),
		transit_account=_text(values.get("transit_account")),
		window_days=window,
		max_automatic_amount=cap if cap is not None and cap > 0 else None,
		sales_invoice_pattern=_text(values.get("sales_invoice_pattern")),
		purchase_invoice_pattern=_text(values.get("purchase_invoice_pattern")),
		fee_expense_account=_text(values.get("fee_expense_account")),
		interest_income_account=_text(values.get("interest_income_account")),
		own_banks=own_banks,
		service_bank_account=_text(values.get("service_bank_account")),
		service_event_codes=lines(values.get("service_event_codes")),
		service_counterparty_ibans=_ibans(lines(values.get("service_counterparty_ibans"))),
		liability_accounts=accounts,
		payees=payees,
		stopped_ibans=_ibans(_text(row.get("iban")) or "" for row in stop_rows),
	)


def _pattern_problem(name: str, value: object) -> list[Problem]:
	pattern = _text(value)
	if pattern is None:
		return []
	try:
		compile_pattern(pattern)
		re.compile(pattern)
	except PatternError, re.error:
		return [Problem(name, TEXTS.PATTERN)]
	return []


def _iban_problems(name: str, values: Iterable[object]) -> list[Problem]:
	return [
		Problem(name, TEXTS.IBAN, value if isinstance(value, str) else "")
		for value in values
		if normalise_iban(value) is None
	]


def problems(values: Mapping[str, object], stop_rows: Iterable[Mapping[str, object]]) -> tuple[Problem, ...]:
	"""What keeps the settings from being saved, apart from the accounts, which `account_problems` checks."""
	found: list[Problem] = []
	found += _pattern_problem("sales_invoice_pattern", values.get("sales_invoice_pattern"))
	found += _pattern_problem("purchase_invoice_pattern", values.get("purchase_invoice_pattern"))
	window = values.get("transfer_window_days")
	if window is not None and (isinstance(window, bool) or not isinstance(window, int) or window < 0):
		found.append(Problem("transfer_window_days", TEXTS.WINDOW))
	cap = site_amount(values.get("max_automatic_amount") or 0)
	if cap is None or cap < 0:
		found.append(Problem("max_automatic_amount", TEXTS.AMOUNT))
	found += _iban_problems("service_counterparty_ibans", lines(values.get("service_counterparty_ibans")))
	own = _json(values.get("own_banks"))
	if own is not None:
		if not _own_banks_form(own):
			found.append(Problem("own_banks", TEXTS.FORM))
		else:
			found += _iban_problems(
				"own_banks", (iban for entry in own.values() for iban in entry.get("ibans", []))
			)
	liabilities = _json(values.get("liabilities"))
	if liabilities is not None:
		if not _liability_form(liabilities):
			found.append(Problem("liabilities", TEXTS.FORM))
		payees = liabilities.get("payees", []) if isinstance(liabilities, dict) else []
		found += _iban_problems(
			"liabilities",
			(
				iban
				for payee in (payees if isinstance(payees, list) else [])
				if isinstance(payee, dict) and _strings(payee.get("ibans", []))
				for iban in payee.get("ibans", [])
			),
		)
	found += _iban_problems("stopped_counterparties", (row.get("iban") for row in stop_rows))
	return tuple(found)


def account_problems(
	company: str, accounts: Mapping[str, AccountInfo | None] | Iterable[tuple[str, AccountInfo | None]]
) -> tuple[Problem, ...]:
	"""What is wrong with the ledger accounts the settings name, by field: the account must exist, belong to the
	company, be a ledger and not a group, be enabled and have a root type the field allows. The transit account is
	no Bank or Cash account, and a tax account is only allowed as a liability account of root type Liability, which a
	liability payment debits."""
	items = accounts.items() if isinstance(accounts, Mapping) else accounts
	found: list[Problem] = []
	for name, account in items:
		if account is None:
			found.append(Problem(name, TEXTS.MISSING))
			continue
		if account.company != company:
			found.append(Problem(name, TEXTS.COMPANY))
		if account.is_group:
			found.append(Problem(name, TEXTS.GROUP))
		if account.disabled:
			found.append(Problem(name, TEXTS.DISABLED))
		if account.root_type not in ACCOUNT_FIELDS[name]:
			found.append(Problem(name, TEXTS.KIND))
		if name == "transit_account" and account.account_type in CASH_TYPES:
			found.append(Problem(name, TEXTS.TRANSIT_TYPE))
		if account.account_type == TAX_TYPE and not (
			name == "liabilities" and account.root_type == "Liability"
		):
			found.append(Problem(name, TEXTS.TAX))
	return tuple(dict.fromkeys(found))


def bank_account_problems(
	company: str, bank_accounts: Iterable[tuple[str, str | None]]
) -> tuple[Problem, ...]:
	"""The Bank Accounts the settings name, by field with the company each belongs to as a company account, or
	`None` when it is none."""
	return tuple(Problem(name, TEXTS.BANK_ACCOUNT) for name, owner in bank_accounts if owner != company)
