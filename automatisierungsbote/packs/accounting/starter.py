"""The starter rules of the accounting pack: one rule for each case the pack posts, as data that a manager loads into a
company as drafts in the mode Shadow.

A starter rule names no account: its action resolves every account from the Bank Posting Settings by its role when
it builds the voucher. Its conditions read only facts that a typical row of its case has, because a rule that reads
an unknown fact is at most a proposal, and they keep the cases apart, so that a typical row matches exactly one rule.
Where a condition needs a value of the company, such as the event codes of the payment service, the IBANs of the
payees of a liability or the pattern of the invoice numbers, it comes from the settings when the rule is built. A
rule whose settings are missing is not built; `starter_rules` names the settings it needs instead.

An optional rule (`OPTIONAL`) is built only when the manager chooses it, with the values of the parameters it asks
for: what it posts can be wrong for a company that does not have its case, which its warning says.

The titles and the templates of the remarks are English source texts that the desk translates when it loads the
rules; the key of each rule is `bank.<case>.<company>`, with the abbreviation of the company as a plain name."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from automatisierungsbote.core.names import key_suffix as key_suffix
from automatisierungsbote.packs.accounting.actions import DECLARED
from automatisierungsbote.packs.accounting.actions.parts import (
	Built,
	StarterCondition,
	StarterContent,
	StarterEntry,
)
from automatisierungsbote.packs.accounting.settings import BankPostingSettings

TRIGGER = "bank.transaction_submitted"

ENTRIES: tuple[StarterEntry, ...] = tuple(entry for action in DECLARED for entry in action.starter)
"""The starter rules each action brings from its module, in the order of the actions."""
CASES = tuple(entry.case for entry in ENTRIES)
TITLES: Mapping[str, str] = {entry.case: entry.title for entry in ENTRIES}
REMARKS: Mapping[str, str] = {entry.case: entry.remark for entry in ENTRIES}
"""The templates of the remarks of the vouchers, with the placeholders of the actions."""
LIABILITY_ROLES = {entry.case: entry.role for entry in ENTRIES if entry.role}
ACTIONS: Mapping[str, str] = {entry.case: action.name for action in DECLARED for entry in action.starter}
"""The action of each case."""
OPTIONAL: Mapping[str, StarterEntry] = {entry.case: entry for entry in ENTRIES if entry.optional}
"""The rules loaded only when the manager chooses them."""
WARNINGS: Mapping[str, str] = {case: entry.warning or "" for case, entry in OPTIONAL.items()}
BUILDERS: Mapping[str, Callable[[BankPostingSettings], Built]] = {
	entry.case: entry.build for entry in ENTRIES
}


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


def _given(entry: StarterEntry, values: object) -> dict[str, object]:
	"""The values the manager gave for the parameters an optional rule asks for."""
	if not isinstance(values, Mapping):
		return {}
	return {name: values[name] for name in entry.asks if values.get(name) is not None}


def starter_rules(
	settings: BankPostingSettings, suffix: str, chosen: Mapping[str, Mapping[str, object]] | None = None
) -> tuple[tuple[StarterRule, ...], tuple[MissingSettings, ...]]:
	"""The starter rules the settings of a company allow, in the order of `CASES`, and those they do not allow with
	the settings each needs; `suffix` is the company's part of the keys (`key_suffix`). An optional rule is among
	them only when `chosen` names its case, with the values of the parameters it asks for; other values are
	ignored."""
	chosen = chosen or {}
	rules, missing = [], []
	for case in CASES:
		if case in OPTIONAL and case not in chosen:
			continue
		key = f"bank.{case}.{suffix}"
		built = BUILDERS[case](settings)
		if not isinstance(built, StarterContent):
			missing.append(MissingSettings(case, key, TITLES[case], built, LIABILITY_ROLES.get(case)))
			continue
		given = _given(OPTIONAL[case], chosen[case]) if case in OPTIONAL else {}
		parameters = {**(built.parameters or {}), **given, "remark": REMARKS[case]}
		rules.append(StarterRule(case, key, TITLES[case], built.action, parameters, built.conditions))
	return tuple(rules), tuple(missing)
