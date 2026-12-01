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
rules; the key of each rule is `bank.<case>.<company>`, with the abbreviation of the company as a plain name.

A newer version of the app may change a starter rule. Whether a company has a starter rule as the pack ships it now
is decided by content, not by name (`standing`): the hash of the rule as it would be loaded now, with its remark in
any of the wordings the desk may have loaded it in (`starter_hashes`), against the hashes of the versions of its
key. A key without a version is new; a key with a version of the same content, in any state, is unchanged, because
the content was there and a person has decided what became of it; a key whose versions all differ has a newer starter
version, which a person may take as the next version of the key. A person's own changes differ as well, so that is
an offer and never done by itself."""

import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.lifecycle import RuleState
from automatisierungsbote.core.names import key_suffix as key_suffix
from automatisierungsbote.core.registry import Registry
from automatisierungsbote.core.rules import InvalidRule, ModelStep, condition_fact_types, rule_hash
from automatisierungsbote.packs.accounting.actions import DECLARED
from automatisierungsbote.packs.accounting.actions.parts import (
	Built,
	StarterCondition,
	StarterContent,
	StarterEntry,
)
from automatisierungsbote.packs.accounting.settings import BankPostingSettings
from automatisierungsbote.records.conditions import ConditionRow, InvalidRows, to_conditions
from automatisierungsbote.records.rules import CROSS_CHECK, InvalidFields, rule_from_fields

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
	model_step: ModelStep | None = None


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
	settings: BankPostingSettings, suffix: str, chosen: Mapping[str, Mapping[str, object]] | None = None
) -> tuple[tuple[StarterRule, ...], tuple[MissingSettings, ...]]:
	"""The starter rules the settings of a company allow, in the order of `CASES`, and those they do not allow with
	the settings each needs; `suffix` is the company's part of the keys (`key_suffix`). An optional rule is among
	them only when `chosen` names its case, with the values of the parameters it asks for; other values are
	ignored. A rule another one takes over (`superseded`) is neither."""
	chosen = chosen or {}
	rules, missing = [], []
	replaced = {item.case for item in superseded(settings, suffix)}
	for case in CASES:
		if case in OPTIONAL and case not in chosen:
			continue
		if case in replaced:
			continue
		key = f"bank.{case}.{suffix}"
		built = BUILDERS[case](settings)
		if not isinstance(built, StarterContent):
			missing.append(MissingSettings(case, key, TITLES[case], built, LIABILITY_ROLES.get(case)))
			continue
		given = _given(OPTIONAL[case], chosen[case]) if case in OPTIONAL else {}
		parameters = {**(built.parameters or {}), **given, "remark": REMARKS[case]}
		if built.model_step is not None and built.model_step.cross_check:
			parameters[CROSS_CHECK] = True
		rules.append(
			StarterRule(
				case,
				key,
				TITLES[case],
				built.action,
				parameters,
				built.conditions,
				model_step=built.model_step,
			)
		)
	return tuple(rules), tuple(missing)


class Standing(StrEnum):
	"""What a company has of a starter rule: no version of its key (new), a version of the same content (unchanged),
	or only versions of another content (newer: the pack ships another content now)."""

	NEW = "new"
	UNCHANGED = "unchanged"
	NEWER = "newer"


@dataclass(frozen=True)
class KnownVersion:
	"""A version of a key on the site: its number, the hash of its content, None when it does not read as a rule,
	and its state."""

	version: int
	content_hash: str | None
	state: RuleState = RuleState.RELEASED


def model_fields(rule: StarterRule) -> dict[str, object]:
	"""The fields of a rule document that hold the model step of a starter rule; none for a rule without one. Whether
	the step is a cross-check is a parameter of the rule (`records.rules.CROSS_CHECK`), not a field."""
	if rule.model_step is None:
		return {}
	return {
		"prompt_template": rule.model_step.template,
		"template_version": rule.model_step.template_version,
		"answer_as": rule.model_step.answer_as,
	}


def condition_types(rule: StarterRule, registry: Registry) -> Mapping[str, FactType]:
	"""The facts the conditions of a starter rule may test: those of its trigger and those the answer of its model
	step adds."""
	return condition_fact_types(registry, rule.trigger, rule.model_step)


def starter_hashes(
	rule: StarterRule, fact_types: Mapping[str, FactType], remarks: Iterable[str]
) -> frozenset[str]:
	"""The hashes of the content a starter rule has when it is loaded, one for each wording of its remark, read
	the way the site reads a rule document: the parameters as the JSON text it stores, the conditions as its rows.
	`fact_types` are those of `condition_types`. Empty for a rule that does not read as one."""
	rows = [ConditionRow(item.group, item.fact, item.operator, item.value) for item in rule.conditions]
	try:
		conditions = to_conditions(rows, fact_types)
	except InvalidRows:
		return frozenset()
	found = set()
	for remark in remarks:
		fields = {
			"rule_key": rule.key,
			"version": 1,
			"trigger": rule.trigger,
			"action": rule.action,
			"parameters": json.dumps(
				{**rule.parameters, "remark": remark}, ensure_ascii=False, sort_keys=True
			),
			"checks": "\n".join(rule.checks),
			**model_fields(rule),
		}
		try:
			found.add(rule_hash(rule_from_fields(fields, conditions)))
		except InvalidFields, InvalidRule:
			return frozenset()
	return frozenset(found)


def standing(hashes: Collection[str], versions: Sequence[KnownVersion]) -> Standing:
	"""Whether a key has the content of a starter rule: new without a version, unchanged when a version of any
	state has one of its hashes, newer otherwise."""
	if not versions:
		return Standing.NEW
	if any(version.content_hash in hashes for version in versions if version.content_hash):
		return Standing.UNCHANGED
	return Standing.NEWER


def open_draft(versions: Sequence[KnownVersion]) -> int | None:
	"""The number of the draft of a key that is not discarded, or None; a key has at most one, and no new version
	is made beside it."""
	return next((version.version for version in versions if version.state == RuleState.DRAFT), None)
