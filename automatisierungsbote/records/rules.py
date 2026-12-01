"""The fields of a rule document (Automation Rule) as the core's rule version, and the small decisions around it: the
name of a version, the role a person acts in, the state each button asks for, and the mode of an amendment.

The checks a rule adds are one name per line, the parameters a JSON object (`values.parse_object`), and the model
step three fields that are either all empty or all set. Every field that is not well formed is named with a code the
desk translates."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from automatisierungsbote.core.conditions import Conditions
from automatisierungsbote.core.lifecycle import ENGINE, MANAGER, Mode, RuleState
from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.rules import InvalidRule, ModelStep, Rule
from automatisierungsbote.records.values import StoredValueError, parse_object

STATE_CHANGES: Mapping[str, RuleState] = {
	"suspend": RuleState.SUSPENDED,
	"resume": RuleState.RELEASED,
	"retire": RuleState.RETIRED,
	"discard": RuleState.RETIRED,
}
"""The state each button of a rule asks for; a release is the submit of the document."""


@dataclass(frozen=True)
class FieldProblem:
	field: str
	code: str
	detail: str = ""


class InvalidFields(ValueError):
	def __init__(self, problems: tuple[FieldProblem, ...]) -> None:
		super().__init__("; ".join(f"{problem.field}: {problem.code}" for problem in problems))
		self.problems = problems


def rule_name(key: str, version: int) -> str:
	"""The name of the document of a rule version, such as `bank.fees-v2`."""
	return f"{key}-v{version}"


def parse_checks(text: str | None) -> tuple[str, ...]:
	"""The names of the checks, one per line; raises ValueError with the first name that is not plain or comes twice."""
	names = tuple(line.strip() for line in (text or "").splitlines() if line.strip())
	seen = set()
	for name in names:
		if not is_name(name) or name in seen:
			raise ValueError(name)
		seen.add(name)
	return names


def _is_version(value: object) -> bool:
	return isinstance(value, int) and not isinstance(value, bool) and value >= 1


CROSS_CHECK = "cross_check"
"""The parameter of a rule that declares its model step a cross-check; it is true or absent. The rule does not hand it
to its action: it is part of the model step."""


def declares_cross_check(fields: Mapping[str, object]) -> bool:
	"""Whether the parameters of the fields declare a cross-check; unreadable parameters and any value but true
	declare none."""
	try:
		return parse_object(fields.get("parameters")).get(CROSS_CHECK) is True  # type: ignore[arg-type]
	except StoredValueError:
		return False


def _model_step(fields: Mapping[str, object]) -> ModelStep | None:
	template, version, answer_as = (
		fields.get("prompt_template"),
		fields.get("template_version"),
		fields.get("answer_as"),
	)
	if not template and not version and not answer_as:
		return None
	try:
		return ModelStep(template, version, answer_as, declares_cross_check(fields))  # type: ignore[arg-type]
	except InvalidRule:
		raise ValueError("model_step_incomplete") from None


def model_step_of(fields: Mapping[str, object]) -> ModelStep | None:
	"""The model step of the fields of a rule document, or None when it has none or is incomplete; what the
	conditions may test depends on it before the rule is read as a whole."""
	try:
		return _model_step(fields)
	except ValueError:
		return None


def rule_from_fields(fields: Mapping[str, object], conditions: Conditions) -> Rule:
	"""The rule version of the fields of a document with its conditions; raises `InvalidFields` with every field
	that is not well formed."""
	problems = [
		FieldProblem(name, "name_invalid", str(fields.get(name) or ""))
		for name in ("rule_key", "trigger", "action")
		if not is_name(fields.get(name))
	]
	if not _is_version(fields.get("version")):
		problems.append(FieldProblem("version", "version_invalid"))
	parameters: dict[str, object] = {}
	try:
		parameters = parse_object(fields.get("parameters"))  # type: ignore[arg-type]
	except StoredValueError as error:
		problems.append(FieldProblem("parameters", error.code))
	if CROSS_CHECK in parameters:
		declared = parameters.pop(CROSS_CHECK)
		if declared is not True:
			problems.append(FieldProblem("parameters", "cross_check_invalid"))
		elif not fields.get("prompt_template"):
			problems.append(FieldProblem("parameters", "cross_check_without_model_step"))
	checks: tuple[str, ...] = ()
	try:
		checks = parse_checks(fields.get("checks"))  # type: ignore[arg-type]
	except ValueError as error:
		problems.append(FieldProblem("checks", "checks_invalid", str(error)))
	model_step = None
	try:
		model_step = _model_step(fields)
	except ValueError:
		problems.append(FieldProblem("prompt_template", "model_step_incomplete"))
	if problems:
		raise InvalidFields(tuple(problems))
	return Rule(
		key=fields["rule_key"],  # type: ignore[arg-type]
		version=fields["version"],  # type: ignore[arg-type]
		trigger=fields["trigger"],  # type: ignore[arg-type]
		conditions=conditions,
		action=fields["action"],  # type: ignore[arg-type]
		parameters=parameters,
		checks=checks,
		model_step=model_step,
	)


def acting_role(roles: Iterable[str]) -> str:
	"""The role of the core in which a person with these roles acts: the manager before the engine, or none."""
	held = set(roles)
	return MANAGER if MANAGER in held else ENGINE if ENGINE in held else ""


def state_target(change: str) -> RuleState:
	"""The state a button asks for; raises ValueError for anything that is not a button of a rule."""
	try:
		return STATE_CHANGES[change]
	except KeyError:
		raise ValueError(change) from None


def amended_mode(mode: Mode) -> Mode:
	"""The mode of a new version: that of the version it amends, except automatic, which a new hash must earn in
	shadow again."""
	return Mode.SHADOW if mode == Mode.AUTOMATIC else mode
