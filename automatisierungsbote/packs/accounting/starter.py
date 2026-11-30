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
BUILDERS: Mapping[str, Callable[[BankPostingSettings], Built]] = {
	entry.case: entry.build for entry in ENTRIES
}
REPLACES: Mapping[str, tuple[str, ...]] = {entry.case: entry.replaces for entry in ENTRIES if entry.replaces}
"""The cases whose rows another starter rule takes over, by the case that takes them over."""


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


@dataclass(frozen=True)
class Superseded:
	"""A starter rule that is not loaded because another one the settings allow takes over its rows: its case, key and
	title, and the key and title of the rule that takes them over."""

	case: str
	key: str
	title: str
	by_key: str
	by_title: str


def superseded(settings: BankPostingSettings, suffix: str) -> tuple[Superseded, ...]:
	"""The starter rules the settings of a company would allow but that another rule they allow takes over, such as
	the wage tax where the rule of the tax office is loaded, which reads the wage tax and the value added tax of one
	debit together; both on the same rows would leave every such row to a person."""
	return tuple(
		Superseded(case, f"bank.{case}.{suffix}", TITLES[case], f"bank.{by}.{suffix}", TITLES[by])
		for by, cases in REPLACES.items()
		if isinstance(BUILDERS[by](settings), StarterContent)
		for case in cases
		if isinstance(BUILDERS[case](settings), StarterContent)
	)


def starter_rules(
	settings: BankPostingSettings, suffix: str
) -> tuple[tuple[StarterRule, ...], tuple[MissingSettings, ...]]:
	"""The starter rules the settings of a company allow, in the order of `CASES`, and those they do not allow with
	the settings each needs; `suffix` is the company's part of the keys (`key_suffix`). A rule another one takes over
	(`superseded`) is neither."""
	rules, missing = [], []
	replaced = {item.case for item in superseded(settings, suffix)}
	for case in CASES:
		if case in replaced:
			continue
		key = f"bank.{case}.{suffix}"
		built = BUILDERS[case](settings)
		if not isinstance(built, StarterContent):
			missing.append(MissingSettings(case, key, TITLES[case], built, LIABILITY_ROLES.get(case)))
			continue
		parameters = {**(built.parameters or {}), "remark": REMARKS[case]}
		rules.append(StarterRule(case, key, TITLES[case], built.action, parameters, built.conditions))
	return tuple(rules), tuple(missing)
