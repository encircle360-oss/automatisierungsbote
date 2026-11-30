"""The starter rules of the accounting pack: one rule for each case the pack posts, as data that a manager loads into a
company as drafts in the mode Shadow.

A starter rule names no account: its action resolves every account from the Bank Posting Settings by its role when
it builds the voucher. Its conditions read only facts that a typical row of its case has, because a rule that reads
an unknown fact is at most a proposal, and they keep the cases apart, so that a typical row matches exactly one rule.
Where a condition needs a value of the company, such as the event codes of the payment service, the IBANs of the
payees of a liability or the pattern of the invoice numbers, it comes from the settings when the rule is built. A
rule whose settings are missing is not built; `starter_rules` names the settings it needs instead.

The titles and the templates of the remarks are English source texts that the desk translates when it loads the
rules; the key of each rule is `bank.<case>.<company>`, with the abbreviation of the company as a plain name."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from automatisierungsbote.core.names import is_name
from automatisierungsbote.packs.accounting.plans import (
	FEE,
	INTEREST,
	INVOICE_PAYMENT,
	LIABILITY_PAYMENT,
	TRANSFER_LEG,
)
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

TRIGGER = "bank.transaction_submitted"
EQUALS, ONE_OF, PATTERN = "equals", "is one of", "matches pattern"

CASES = (
	"transfer",
	"service_transfer",
	"service_transfer_bank",
	"sales_invoice",
	"purchase_invoice",
	"fee",
	"interest",
	"wage_tax",
	"social_security",
	"net_wages",
)
TITLES: Mapping[str, str] = {
	"transfer": "Transfer between own bank accounts",
	"service_transfer": "Payment service transfer: the record of the service",
	"service_transfer_bank": "Payment service transfer: the row of the bank",
	"sales_invoice": "Payment of one sales invoice",
	"purchase_invoice": "Payment of one purchase invoice",
	"fee": "Bank fees",
	"interest": "Interest, proposed only",
	"wage_tax": "Wage tax",
	"social_security": "Social security contributions",
	"net_wages": "Net wages",
}
_SOURCE = "Bank Transaction {bank_transaction}, Automatisierungsbote {rule_key} v{rule_version}"
REMARKS: Mapping[str, str] = {
	"transfer": f"Transfer between own accounts, {_SOURCE}",
	"service_transfer": f"Payment service transfer, {_SOURCE}",
	"service_transfer_bank": f"Payment service transfer, {_SOURCE}",
	"sales_invoice": f"Payment of {{invoice}}, {_SOURCE}",
	"purchase_invoice": f"Payment of {{invoice}}, {_SOURCE}",
	"fee": f"Bank fee, {_SOURCE}",
	"interest": f"Interest, {_SOURCE}",
	"wage_tax": f"Wage tax, {_SOURCE}",
	"social_security": f"Social security contributions, {_SOURCE}",
	"net_wages": f"Net wages, {_SOURCE}",
}
"""The templates of the remarks of the vouchers, with the placeholders of the actions."""

FEE_PHRASES = (
	"Kontoführung",
	"Kontoführungsentgelt",
	"Kontoführungsentgelte",
	"Kontoführungsgebühr",
	"Kontoführungsgebühren",
	"Entgelt",
	"Entgelte",
	"Postenentgelt",
	"Postenentgelte",
	"Gebühr",
	"Gebühren",
	"Abschluss",
	"Rechnungsabschluss",
	"Abschlussposten",
	"Kontoabschluss",
	"Account fee",
)
"""The words of a fee. German banks book their periodic fees as the closing of the account ("Abschluss",
"Rechnungsabschluss"); such a closing can hold debit interest as well, which the manager checks before the release
(see the documentation of the starter rules)."""
INTEREST_PHRASES = ("Zinsen", "Habenzinsen", "Zinsgutschrift", "Interest")
DEBIT_INTEREST_PHRASES = ("Sollzinsen", "Überziehungszinsen", "Zins")
"""The words of interest that leave a row of the fee rule to a person: a closing that names its interest is no fee
alone."""
MAX_FEE = 100
MAX_INTEREST = 1000
"""The bounds of a fee and of interest, in the currency of the row: parameters a manager reviews before release."""

FEE_PATTERN = "kontoführung|entgelt|gebühr|account fee|abschluss[^a-zäöüß]|abschluss$|abschlussposten"
INTEREST_PATTERN = "zins|interest"
"""What the description must contain for the rule to match; the action then reads the phrases as whole tokens. A
closing ends its word, so that a final payment ("Abschlusszahlung") is no fee."""

LIABILITY_ROLES = {"wage_tax": "wage_tax", "social_security": "social_security", "net_wages": "net_wages"}
_NOT_PLAIN = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class StarterCondition:
	"""A row of the condition table: the fact, the comparison as the table names it, and the value as text."""

	fact: str
	operator: str
	value: str
	group: int = 1


@dataclass(frozen=True)
class StarterRule:
	case: str
	key: str
	title: str
	action: str
	parameters: Mapping[str, object]
	conditions: tuple[StarterCondition, ...]
	checks: tuple[str, ...] = ()
	trigger: str = TRIGGER


@dataclass(frozen=True)
class MissingSettings:
	"""A starter rule that is not built, with the fields of the Bank Posting Settings it needs and, for a liability,
	the role of the account and its payees."""

	case: str
	key: str
	title: str
	fields: tuple[str, ...]
	role: str | None = None


def key_suffix(abbreviation: object) -> str | None:
	"""The abbreviation of a company as the last part of a plain rule key, or None when nothing of it is left."""
	if not isinstance(abbreviation, str):
		return None
	text = _NOT_PLAIN.sub("_", abbreviation.lower()).strip("_")
	if not text:
		return None
	text = text if text[0].isalpha() else f"c{text}"
	return text if is_name(text) else None


def _lines(values: tuple[str, ...]) -> str:
	return "\n".join(dict.fromkeys(values))


@dataclass(frozen=True)
class _Content:
	action: str
	conditions: tuple[StarterCondition, ...]
	parameters: Mapping[str, object] | None = None


type Built = _Content | tuple[str, ...]
"""What the settings allow for a case: the content of its rule, or the fields of the settings it lacks."""


def _transfer(settings: BankPostingSettings) -> Built:
	if not settings.transit_account:
		return ("transit_account",)
	return _Content(TRANSFER_LEG, (StarterCondition("counterparty_is_own_account", EQUALS, "yes"),))


def _service(fact: str, field: str, values: Callable[[BankPostingSettings], tuple[str, ...]]):
	def build(settings: BankPostingSettings) -> Built:
		needed = {
			"transit_account": settings.transit_account,
			"service_bank_account": settings.service_bank_account,
			field: values(settings),
		}
		missing = tuple(name for name, value in needed.items() if not value)
		if missing:
			return missing
		return _Content(TRANSFER_LEG, (StarterCondition(fact, ONE_OF, _lines(values(settings))),))

	return build


def _invoice(direction: str, field: str):
	def build(settings: BankPostingSettings) -> Built:
		pattern = getattr(settings, field)
		if not pattern:
			return (field,)
		return _Content(
			INVOICE_PAYMENT,
			(
				StarterCondition("direction", EQUALS, direction),
				StarterCondition("description", PATTERN, pattern),
			),
		)

	return build


def _charge(
	action: str,
	field: str,
	direction: str,
	pattern: str,
	phrases: tuple[str, ...],
	bound: int,
	other: tuple[str, ...] = (),
):
	def build(settings: BankPostingSettings) -> Built:
		if not getattr(settings, field):
			return (field,)
		parameters: dict[str, object] = {
			"phrases": list(phrases),
			"max_amount": bound,
			"accept_unknown_counterparty": True,
		}
		if other:
			parameters["other_phrases"] = list(other)
		return _Content(
			action,
			(
				StarterCondition("direction", EQUALS, direction),
				StarterCondition("description", PATTERN, pattern),
			),
			parameters,
		)

	return build


def _liability(role: str):
	def build(settings: BankPostingSettings) -> Built:
		ibans = tuple(
			iban for payee in settings.payees if role in payee.account_roles for iban in payee.ibans
		)
		if settings.liability_account(role) is None or not ibans:
			return ("liabilities",)
		return _Content(
			LIABILITY_PAYMENT,
			(
				StarterCondition("direction", EQUALS, "withdrawal"),
				StarterCondition("counterparty_iban", ONE_OF, _lines(ibans)),
			),
		)

	return build


BUILDERS: Mapping[str, Callable[[BankPostingSettings], Built]] = {
	"transfer": _transfer,
	"service_transfer": _service(
		"service_event_code", "service_event_codes", lambda settings: settings.service_event_codes
	),
	"service_transfer_bank": _service(
		"counterparty_iban",
		"service_counterparty_ibans",
		lambda settings: settings.service_counterparty_ibans,
	),
	"sales_invoice": _invoice("deposit", "sales_invoice_pattern"),
	"purchase_invoice": _invoice("withdrawal", "purchase_invoice_pattern"),
	"fee": _charge(
		FEE,
		"fee_expense_account",
		"withdrawal",
		FEE_PATTERN,
		FEE_PHRASES,
		MAX_FEE,
		INTEREST_PHRASES + DEBIT_INTEREST_PHRASES,
	),
	"interest": _charge(
		INTEREST, "interest_income_account", "deposit", INTEREST_PATTERN, INTEREST_PHRASES, MAX_INTEREST
	),
	**{case: _liability(role) for case, role in LIABILITY_ROLES.items()},
}


def starter_rules(
	settings: BankPostingSettings, suffix: str
) -> tuple[tuple[StarterRule, ...], tuple[MissingSettings, ...]]:
	"""The starter rules the settings of a company allow, in the order of `CASES`, and those they do not allow with
	the settings each needs; `suffix` is the company's part of the keys (`key_suffix`)."""
	rules, missing = [], []
	for case in CASES:
		key = f"bank.{case}.{suffix}"
		built = BUILDERS[case](settings)
		if not isinstance(built, _Content):
			missing.append(MissingSettings(case, key, TITLES[case], built, LIABILITY_ROLES.get(case)))
			continue
		parameters = {**(built.parameters or {}), "remark": REMARKS[case]}
		rules.append(StarterRule(case, key, TITLES[case], built.action, parameters, built.conditions))
	return tuple(rules), tuple(missing)
