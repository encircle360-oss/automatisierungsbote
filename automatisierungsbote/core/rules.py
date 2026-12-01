"""A rule version, its canonical content and hash, and the numbering of its versions.

A rule has a stable key that it keeps across amendments, and a version from 1 up. Its content is what it does: the
trigger, the conditions, the action and its parameters, the checks it adds and the model step. The content has one
canonical JSON form (`content`), and its SHA-256 (`rule_hash`) identifies exactly what was released. A change of the
content is a new version; a change of the state or the mode is not, because neither is part of the content.

Within the content the order of the rows and groups of the conditions is kept, because it is what the person wrote
and shows on the rule sheet; the order of the added checks is not, because they all must pass."""

import dataclasses
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from automatisierungsbote.core.canonical import CanonicalError, digest, freeze, plain
from automatisierungsbote.core.conditions import (
	CompiledConditions,
	Conditions,
	Group,
	InvalidConditions,
	Row,
	compile_conditions,
)
from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.questions import Choice, allowed_values, answer_fact_types
from automatisierungsbote.core.registry import PromptTemplate, Registry, RegistryError

CONTENT_FORMAT = 1
"""The version of the canonical content; a change of its layout raises it, so old and new hashes never collide."""


@dataclass(frozen=True)
class RuleProblem:
	"""One problem of a rule against the registry: an English message, a plain code with what it is about, and for
	a problem of the conditions the group and row it is in (from 0), from which the user interface words it."""

	code: str
	message: str
	subject: str = ""
	group: int | None = None
	row: int | None = None


class InvalidRule(ValueError):
	"""A rule that is not well formed or does not fit the registry; `problems` lists each problem as a message, and
	`details` the same problems with their codes when the rule was checked against the registry."""

	def __init__(self, problems: tuple[str, ...], details: tuple[RuleProblem, ...] = ()) -> None:
		super().__init__("; ".join(problems))
		self.problems = problems
		self.details = details


def _is_version(value: object) -> bool:
	return isinstance(value, int) and not isinstance(value, bool) and value >= 1


@dataclass(frozen=True)
class ModelStep:
	"""The one model step of a rule: the prompt template and its version, and the name the valid answer takes as a
	fact (see `questions.answer_fact_types`), which conditions, the action and the checks read like any other.

	A step that is a `cross_check` is asked when the deterministic rules left a proposal for the case, to confirm
	it (`evaluation.py`); its answer then adds the fact `confirms_proposal_key(answer_as)` as well."""

	template: str
	template_version: int
	answer_as: str
	cross_check: bool = False

	def __post_init__(self) -> None:
		if (
			not is_name(self.template)
			or not is_name(self.answer_as)
			or not _is_version(self.template_version)
		):
			raise InvalidRule(
				("a model step names a template, its version from 1 up and the name of its answer",)
			)
		if not isinstance(self.cross_check, bool):
			raise InvalidRule(("a model step is a cross-check or it is not",))


@dataclass(frozen=True)
class RuleRef:
	"""What a decision records of a rule: its key, its version and the hash of its content."""

	key: str
	version: int
	hash: str


@dataclass(frozen=True)
class Rule:
	key: str
	version: int
	trigger: str
	conditions: Conditions
	action: str
	parameters: Mapping[str, object] = dataclasses.field(default_factory=dict)
	checks: tuple[str, ...] = ()
	model_step: ModelStep | None = None

	def __post_init__(self) -> None:
		problems = []
		for label in ("key", "trigger", "action"):
			if not is_name(getattr(self, label)):
				problems.append(f"the {label} {getattr(self, label)!r} of a rule is not a valid name")
		if not _is_version(self.version):
			problems.append("the version of a rule is a whole number from 1 up")
		problems += _structure_problems(self.conditions)
		if not isinstance(self.parameters, Mapping):
			problems.append("the parameters of a rule are not a mapping")
		else:
			try:
				object.__setattr__(self, "parameters", freeze(self.parameters))
			except CanonicalError as error:
				problems.append(f"the parameters of a rule have no canonical form: {error}")
		if isinstance(self.checks, str) or not isinstance(self.checks, tuple | list):
			problems.append("the checks of a rule are a list of names")
		else:
			object.__setattr__(self, "checks", tuple(self.checks))
			if not all(is_name(check) for check in self.checks) or len(set(self.checks)) != len(self.checks):
				problems.append("the checks of a rule are distinct names")
		if self.model_step is not None and not isinstance(self.model_step, ModelStep):
			problems.append("the model step of a rule is not a model step")
		if problems:
			raise InvalidRule(tuple(problems))

	@property
	def ref(self) -> RuleRef:
		"""The key, version and hash a decision records."""
		return RuleRef(self.key, self.version, rule_hash(self))

	@property
	def cross_check(self) -> bool:
		"""Whether the rule is a cross-check of the proposals of the deterministic rules."""
		return self.model_step is not None and self.model_step.cross_check


def _structure_problems(conditions: object) -> list[str]:
	"""Whether conditions are built of groups and rows with canonical values, so that the rule has a hash; whether
	they fit the facts is for `validate_rule`."""
	if not isinstance(conditions, Conditions) or not isinstance(conditions.groups, tuple):
		return ["the conditions of a rule are not conditions"]
	for group in conditions.groups:
		if not isinstance(group, Group) or not isinstance(group.rows, tuple):
			return ["the conditions of a rule hold something that is not a group of rows"]
		for row in group.rows:
			if not isinstance(row, Row) or not isinstance(row.fact, str) or not isinstance(row.operator, str):
				return ["the conditions of a rule hold something that is not a row"]
			try:
				plain(row.value)
			except CanonicalError as error:
				return [f"the value of a condition on {row.fact!r} has no canonical form: {error}"]
	return []


def content(rule: Rule) -> dict[str, object]:
	"""The content of a rule as canonical values: everything a change of which needs a new version."""
	return {
		"format": CONTENT_FORMAT,
		"trigger": rule.trigger,
		"conditions": [
			[{"fact": row.fact, "operator": str(row.operator), "value": row.value} for row in group.rows]
			for group in rule.conditions.groups
		],
		"action": rule.action,
		"parameters": rule.parameters,
		"checks": sorted(rule.checks),
		"model_step": None
		if rule.model_step is None
		else {
			"template": rule.model_step.template,
			"template_version": rule.model_step.template_version,
			"answer_as": rule.model_step.answer_as,
			**({"cross_check": True} if rule.model_step.cross_check else {}),
		},
	}


def rule_hash(rule: Rule) -> str:
	"""The SHA-256 of the canonical content: the same for the same content, whatever the order of mapping keys."""
	return digest(content(rule))


def needs_new_version(released: Rule, changed: Rule) -> bool:
	"""Whether a change to a released rule is a new version: exactly when its content differs."""
	return rule_hash(released) != rule_hash(changed)


def next_version(versions: Iterable[int]) -> int:
	"""The version an amendment gets: one more than the highest version of the key, or 1 for a new key."""
	return max(versions, default=0) + 1


def amend(rule: Rule, **changes: object) -> Rule:
	"""A new version of a rule with the changes applied: the same key, the version one higher. The key and the
	version cannot be changed this way."""
	if {"key", "version"} & changes.keys():
		raise InvalidRule(("an amendment keeps the key and takes the next version",))
	return dataclasses.replace(rule, version=rule.version + 1, **changes)  # type: ignore[arg-type]


CONFIRMS = "confirms_proposal"
"""The suffix of the fact a cross-check's answer adds: whether it confirms the proposal of the deterministic rules."""


def confirms_key(answer_as: str) -> str:
	"""The key of the fact that says whether the answer of a cross-check confirms the proposal."""
	return f"{answer_as}.{CONFIRMS}"


def answer_facts(step: ModelStep | None, registry: Registry, trigger: str) -> dict[str, FactType]:
	"""The facts a valid answer of a model step adds, with their types, those the template derives from it among them;
	empty without a step, for a template that is not declared or declares no answer, and when one of them would take
	the name of a fact the trigger declares. A cross-check adds whether its answer confirms the proposal
	(`confirms_key`), a boolean."""
	if step is None:
		return {}
	try:
		template = registry.prompt_template(step.template)
	except RegistryError:
		return {}
	if template.answer is None:
		return {}
	added = answer_fact_types(template.answer, step.answer_as) | {
		item.key: item.type for item in template.derives
	}
	if template.then is not None:
		added = added | _follow_up_types(template, registry, step)
	if step.cross_check:
		added = added | {confirms_key(step.answer_as): FactType.BOOLEAN}
	return {} if added.keys() & registry.fact_types(trigger).keys() else added


def _follow_up_types(template: PromptTemplate, registry: Registry, step: ModelStep) -> dict[str, FactType]:
	"""The facts the follow-up question of a template adds: those it declares and those of the answer of its template.
	Nothing where the follow-up template is not declared or declares no answer."""
	then = template.then
	try:
		follow = registry.prompt_template(then.template)  # type: ignore[union-attr]
	except RegistryError:
		return {}
	types = {fact.key: fact.type for fact in then.facts}  # type: ignore[union-attr]
	if follow.answer is not None:
		types |= answer_fact_types(follow.answer, then.answer_as)  # type: ignore[union-attr]
	return types


def condition_fact_types(registry: Registry, trigger: str, step: ModelStep | None) -> dict[str, FactType]:
	"""The facts the conditions of a rule may test, by key: those the trigger declares and those a valid answer of
	its model step adds."""
	return registry.fact_types(trigger) | answer_facts(step, registry, trigger)


def validate_rule(rule: Rule, registry: Registry) -> CompiledConditions:
	"""Checks a rule against the registry before release and returns its compiled conditions. Raises `InvalidRule`
	with every problem: a trigger, action, check or prompt template that is not declared, a check that does not apply
	to the action, a template of another version, without an answer or that sends facts the trigger lacks, a choice
	without its allowed values among the parameters, an answer that takes the name of a fact, and every problem of
	the conditions, which may test the facts the answer adds."""
	problems: list[RuleProblem] = []
	fact_types = {}
	try:
		registry.trigger(rule.trigger)
		fact_types = registry.fact_types(rule.trigger)
	except RegistryError as error:
		problems.append(RuleProblem("trigger_unknown", str(error), rule.trigger))
	try:
		registry.action(rule.action)
	except RegistryError as error:
		problems.append(RuleProblem("action_unknown", str(error), rule.action))
	for name in rule.checks:
		try:
			check = registry.check(name)
		except RegistryError as error:
			problems.append(RuleProblem("check_unknown", str(error), name))
			continue
		if not check.applies_to(rule.action):
			problems.append(
				RuleProblem(
					"check_not_for_action",
					f"the check {name!r} does not apply to the action {rule.action!r}",
					name,
				)
			)
	if rule.model_step is not None:
		problems += _model_step_problems(rule, registry, fact_types)
	compiled = None
	try:
		compiled = compile_conditions(
			rule.conditions, fact_types | answer_facts(rule.model_step, registry, rule.trigger)
		)
	except InvalidConditions as error:
		problems += [
			RuleProblem(problem.code, problem.message, problem.subject, problem.group, problem.row)
			for problem in error.problems
		]
	if compiled is None or problems:
		raise InvalidRule(tuple(problem.message for problem in problems), tuple(problems))
	return compiled


def _confirms_proposals(registry: Registry, trigger: str) -> bool:
	comparer = registry.comparer_for(trigger)
	return comparer is not None and comparer.same_booking is not None


def _follow_up_problems(template: PromptTemplate, registry: Registry, step: ModelStep) -> list[RuleProblem]:
	"""What is wrong with the follow-up question of the template of a model step: its template is not declared, has no
	answer, or its answer takes the name the step gives its own."""
	then = template.then
	try:
		follow = registry.prompt_template(then.template)  # type: ignore[union-attr]
	except RegistryError as error:
		return [RuleProblem("template_unknown", str(error), then.template)]  # type: ignore[union-attr]
	if follow.answer is None:
		return [
			RuleProblem(
				"template_without_answer",
				f"the prompt template {then.template!r} declares no answer",  # type: ignore[union-attr]
				then.template,  # type: ignore[union-attr]
			)
		]
	if then.answer_as == step.answer_as:  # type: ignore[union-attr]
		return [
			RuleProblem(
				"answer_as_taken",
				f"the follow-up answer takes the name {step.answer_as!r} of the answer of the step",
				step.answer_as,
			)
		]
	return []


def _model_step_problems(
	rule: Rule, registry: Registry, fact_types: Mapping[str, object]
) -> list[RuleProblem]:
	step: ModelStep = rule.model_step  # type: ignore[assignment]
	try:
		template = registry.prompt_template(step.template)
	except RegistryError as error:
		return [RuleProblem("template_unknown", str(error), step.template)]
	problems = []
	if step.cross_check and not _confirms_proposals(registry, rule.trigger):
		problems.append(
			RuleProblem(
				"cross_check_unsupported",
				f"no comparer of the trigger {rule.trigger!r} tells whether a preview books what another books",
				rule.trigger,
			)
		)
	if template.version != step.template_version:
		problems.append(
			RuleProblem(
				"template_version",
				f"the prompt template {step.template!r} is at version {template.version}, not {step.template_version}",
				str(template.version),
			)
		)
	problems += [
		RuleProblem(
			"template_fact_unknown",
			f"the prompt template {step.template!r} sends the fact {fact!r}, which the trigger does not declare",
			fact,
		)
		for fact in template.facts
		if fact not in fact_types
	]
	answer = template.answer
	if answer is None:
		return [
			*problems,
			RuleProblem(
				"template_without_answer",
				f"the prompt template {step.template!r} declares no answer",
				step.template,
			),
		]
	parameter = answer.parameter if isinstance(answer, Choice) else None
	if parameter is not None and allowed_values(rule.parameters.get(parameter)) is None:
		problems.append(
			RuleProblem(
				"choice_parameter_invalid",
				f"the parameter {parameter!r} is not a list of the values the model may choose",
				parameter,
			)
		)
	if template.then is not None:
		problems += _follow_up_problems(template, registry, step)
	added = answer_fact_types(answer, step.answer_as)
	if template.then is not None:
		added = added | _follow_up_types(template, registry, step)
	taken = sorted(added.keys() & fact_types.keys())
	if taken:
		problems.append(
			RuleProblem(
				"answer_as_taken",
				f"the answer takes the name of the fact {taken[0]!r}, which the trigger declares",
				step.answer_as,
			)
		)
	return problems
