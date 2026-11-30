"""The conditions of a rule: groups of rows, compiled against the declared facts and evaluated in three values.

Rows in a group are joined by AND, groups by OR. A row tests one fact with one operator and a value. Conditions are
compiled against the types of the facts a trigger declares (`Registry.fact_types`): an unknown fact, an operator
that does not fit the type, or a value that does not fit the operator is an error when the rule is released, never
when a case is evaluated. Evaluating compiled conditions never raises.

Three values:

- A row is unknown when its fact is missing from the facts of the case, when the value has the wrong type for the
  fact, when a text or code fact is an empty string, or when a text is too long to be searched by a pattern. Unknown
  is never read as "not set": `is not set` on a missing fact is unknown, not true.
- A row is "not set" only when the provider passed `None`, which says that the value is known to be empty: then
  `is set` is false, `is not set` is true, and every other operator is false.
- A group is false when one of its rows is false, otherwise unknown when one is unknown, otherwise true.
- The conditions are true when one group is true, otherwise unknown when one group is unknown, otherwise false.

A missing fact therefore never makes a positive condition true, and a rule whose conditions are unknown is at most a
candidate (see `outcome.py`).

Unknown conditions are **supported** when one of their unknown groups has more rows that are true than rows that
are unknown: more of what that group tests is known to hold than is missing. A group of one row, or one that holds
only as much as it lacks, such as a direction that is true for every other row beside the one fact that tells the
case, is not supported."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from automatisierungsbote.core.pattern import Pattern, PatternError, compile_pattern
from automatisierungsbote.core.registry import FactType


class Truth(StrEnum):
	TRUE = "true"
	FALSE = "false"
	UNKNOWN = "unknown"


class Operator(StrEnum):
	EQUALS = "equals"
	NOT_EQUALS = "not_equals"
	IN = "in"
	NOT_IN = "not_in"
	STARTS_WITH = "starts_with"
	ENDS_WITH = "ends_with"
	CONTAINS = "contains"
	REGEX = "regex"
	BETWEEN = "between"
	GREATER_THAN = "greater_than"
	LESS_THAN = "less_than"
	IS_SET = "is_set"
	IS_NOT_SET = "is_not_set"


_PRESENCE = frozenset({Operator.IS_SET, Operator.IS_NOT_SET})
_LISTS = frozenset({Operator.IN, Operator.NOT_IN})
_STRINGS = frozenset(
	{
		Operator.EQUALS,
		Operator.NOT_EQUALS,
		Operator.IN,
		Operator.NOT_IN,
		Operator.STARTS_WITH,
		Operator.ENDS_WITH,
		Operator.CONTAINS,
		Operator.REGEX,
	}
)
_ORDERED = frozenset(
	{
		Operator.EQUALS,
		Operator.NOT_EQUALS,
		Operator.IN,
		Operator.NOT_IN,
		Operator.BETWEEN,
		Operator.GREATER_THAN,
		Operator.LESS_THAN,
	}
)

OPERATORS: Mapping[FactType, frozenset[Operator]] = {
	FactType.TEXT: _STRINGS | _PRESENCE,
	FactType.CODE: _STRINGS | _PRESENCE,
	FactType.NUMBER: _ORDERED | _PRESENCE,
	FactType.DATE: _ORDERED | _PRESENCE,
	FactType.BOOLEAN: frozenset({Operator.EQUALS}) | _PRESENCE,
}
"""The operators each fact type allows; a boolean has no `not_equals`, because equals no says it."""


def normalise_text(value: str) -> str:
	"""A text as it is compared: without regard to case, with each run of whitespace as one space."""
	return " ".join(value.split()).casefold()


def normalise_code(value: str) -> str:
	"""A code such as an IBAN as it is compared: without regard to case and without any whitespace."""
	return "".join(value.split()).casefold()


@dataclass(frozen=True)
class Row:
	"""One test of one fact. The value depends on the operator: none for `is set` and `is not set`, a tuple for `in`
	and `not in`, a pair (low, high) for `between`, a pattern string for `regex`, one value otherwise."""

	fact: str
	operator: Operator | str
	value: object = None


@dataclass(frozen=True)
class Group:
	"""Rows that must all hold."""

	rows: tuple[Row, ...]


@dataclass(frozen=True)
class Conditions:
	"""Groups of which one must hold."""

	groups: tuple[Group, ...]


@dataclass(frozen=True)
class Problem:
	"""What is wrong with one row, or with a group or the whole conditions when `row` or `group` is None: an English
	message, and a plain code with what it is about (`subject`, such as the fact or the operator), from which the
	user interface words the problem in the language of the user."""

	group: int | None
	row: int | None
	message: str
	code: str = "conditions_invalid"
	subject: str = ""


class _RowError(ValueError):
	def __init__(self, code: str, message: str, subject: object = "") -> None:
		super().__init__(message)
		self.code = code
		self.subject = "" if subject is None else str(subject)


class InvalidConditions(ValueError):
	"""Conditions that cannot be released; `problems` lists each problem."""

	def __init__(self, problems: tuple[Problem, ...]) -> None:
		super().__init__("; ".join(problem.message for problem in problems))
		self.problems = problems


class _Unknown:
	"""The marker of a value that does not fit its fact type."""


UNKNOWN_VALUE = _Unknown()


def _scalar(fact_type: FactType, value: object) -> object:
	"""A value of a fact or a condition in its comparable form, or UNKNOWN_VALUE when it does not fit the type."""
	if fact_type in (FactType.TEXT, FactType.CODE):
		if not isinstance(value, str):
			return UNKNOWN_VALUE
		normalised = normalise_text(value) if fact_type == FactType.TEXT else normalise_code(value)
		return normalised or UNKNOWN_VALUE
	if fact_type == FactType.NUMBER:
		if isinstance(value, Decimal) and value.is_finite():
			return value
		if isinstance(value, int) and not isinstance(value, bool):
			return Decimal(value)
		return UNKNOWN_VALUE
	if fact_type == FactType.DATE:
		return value if isinstance(value, date) and not isinstance(value, datetime) else UNKNOWN_VALUE
	return value if isinstance(value, bool) else UNKNOWN_VALUE


def _searchable(fact_type: FactType, value: str) -> str:
	"""The text a pattern searches: whitespace as for comparison, but the case as given, which the pattern ignores."""
	return " ".join(value.split()) if fact_type == FactType.TEXT else "".join(value.split())


@dataclass(frozen=True)
class _CompiledRow:
	fact: str
	type: FactType
	operator: Operator
	operand: object

	def evaluate(self, facts: Mapping[str, object]) -> Truth:
		if self.fact not in facts:
			return Truth.UNKNOWN
		raw = facts[self.fact]
		if raw is None:
			return Truth.TRUE if self.operator == Operator.IS_NOT_SET else Truth.FALSE
		value = _scalar(self.type, raw)
		if value is UNKNOWN_VALUE:
			return Truth.UNKNOWN
		if self.operator in _PRESENCE:
			return Truth.TRUE if self.operator == Operator.IS_SET else Truth.FALSE
		if self.operator == Operator.REGEX:
			pattern: Pattern = self.operand  # type: ignore[assignment]
			found = pattern.search(_searchable(self.type, raw))  # type: ignore[arg-type]
			return Truth.UNKNOWN if found is None else _truth(found)
		return _truth(_compare(self.operator, value, self.operand))


def _truth(value: bool) -> Truth:
	return Truth.TRUE if value else Truth.FALSE


def _compare(operator: Operator, value: Any, operand: Any) -> bool:
	"""Compilation made the operand fit the type of the value, so the comparison is defined."""
	match operator:
		case Operator.EQUALS:
			return value == operand
		case Operator.NOT_EQUALS:
			return value != operand
		case Operator.IN:
			return value in operand
		case Operator.NOT_IN:
			return value not in operand
		case Operator.STARTS_WITH:
			return value.startswith(operand)
		case Operator.ENDS_WITH:
			return value.endswith(operand)
		case Operator.CONTAINS:
			return operand in value
		case Operator.BETWEEN:
			low, high = operand
			return low <= value <= high
		case Operator.GREATER_THAN:
			return value > operand
		case _:
			return value < operand


@dataclass(frozen=True)
class Evaluation:
	"""The result of conditions over the facts of a case: the truth, the facts the conditions read, those of them
	that were unknown, and for an unknown result whether it is supported by what is known."""

	truth: Truth
	facts_used: frozenset[str]
	unknown: frozenset[str]
	supported: bool = False


@dataclass(frozen=True)
class CompiledConditions:
	"""Conditions checked against the fact types, ready to evaluate."""

	conditions: Conditions
	groups: tuple[tuple[_CompiledRow, ...], ...]

	@property
	def facts(self) -> frozenset[str]:
		"""The keys of every fact the conditions read."""
		return frozenset(row.fact for group in self.groups for row in group)

	def evaluate(self, facts: object) -> Evaluation:
		"""The three-valued result over the facts of a case. Never raises: what is not a mapping has no known fact."""
		known: Mapping[str, object] = facts if isinstance(facts, Mapping) else {}
		group_truths = []
		unknown = set()
		supported = False
		for group in self.groups:
			truths = []
			for row in group:
				truth = row.evaluate(known)
				if truth == Truth.UNKNOWN:
					unknown.add(row.fact)
				truths.append(truth)
			group_truth = _all(truths)
			if group_truth == Truth.UNKNOWN and truths.count(Truth.TRUE) > truths.count(Truth.UNKNOWN):
				supported = True
			group_truths.append(group_truth)
		truth = _any(group_truths)
		return Evaluation(truth, self.facts, frozenset(unknown), supported and truth == Truth.UNKNOWN)


def _all(truths: list[Truth]) -> Truth:
	if Truth.FALSE in truths:
		return Truth.FALSE
	return Truth.UNKNOWN if Truth.UNKNOWN in truths else Truth.TRUE


def _any(truths: list[Truth]) -> Truth:
	if Truth.TRUE in truths:
		return Truth.TRUE
	return Truth.UNKNOWN if Truth.UNKNOWN in truths else Truth.FALSE


def _operand(fact_type: FactType, operator: Operator, value: object) -> object:
	"""The compiled value of a row; raises _RowError with the problem when the value does not fit."""
	if operator in _PRESENCE:
		if value is not None:
			raise _RowError("value_not_allowed", f"'{operator}' takes no value", operator)
		return None
	if operator == Operator.REGEX:
		try:
			return compile_pattern(value)
		except PatternError as error:
			raise _RowError("pattern_invalid", f"the pattern is not usable: {error}", value) from None
	if operator in _LISTS or operator == Operator.BETWEEN:
		if not isinstance(value, list | tuple) or not value:
			raise _RowError("list_needed", f"'{operator}' takes a list of values", operator)
		items = tuple(_value(fact_type, item) for item in value)
		if operator in _LISTS:
			return frozenset(items)
		if len(items) != 2:
			raise _RowError("between_needs_two", "'between' takes two values, the lowest and the highest")
		if items[0] > items[1]:  # type: ignore[operator]
			raise _RowError("between_order", "'between' takes the lowest value first")
		return items
	return _value(fact_type, value)


def _value(fact_type: FactType, value: object) -> object:
	compiled = _scalar(fact_type, value)
	if compiled is UNKNOWN_VALUE:
		raise _RowError(
			"value_invalid", f"the value {value!r} does not fit a fact of the type {fact_type}", value
		)
	return compiled


def compile_conditions(conditions: object, fact_types: Mapping[str, FactType]) -> CompiledConditions:
	"""Checks conditions against the fact types of a trigger and compiles them; raises `InvalidConditions` with every
	problem found."""
	if (
		not isinstance(conditions, Conditions)
		or not isinstance(conditions.groups, tuple)
		or not conditions.groups
	):
		raise InvalidConditions(
			(Problem(None, None, "a rule needs at least one group of conditions", "conditions_empty"),)
		)
	problems: list[Problem] = []
	groups = []
	for group_index, group in enumerate(conditions.groups):
		if not isinstance(group, Group) or not isinstance(group.rows, tuple) or not group.rows:
			problems.append(Problem(group_index, None, f"group {group_index + 1} has no rows", "group_empty"))
			continue
		rows = []
		for row_index, row in enumerate(group.rows):
			try:
				rows.append(_compile_row(row, fact_types))
			except _RowError as error:
				problems.append(
					Problem(
						group_index,
						row_index,
						f"group {group_index + 1}, row {row_index + 1}: {error}",
						error.code,
						error.subject,
					)
				)
		groups.append(tuple(rows))
	if problems:
		raise InvalidConditions(tuple(problems))
	return CompiledConditions(conditions, tuple(groups))


def _compile_row(row: object, fact_types: Mapping[str, FactType]) -> _CompiledRow:
	if not isinstance(row, Row):
		raise _RowError("not_a_row", "this is not a row")
	if not isinstance(row.fact, str) or row.fact not in fact_types:
		raise _RowError("fact_unknown", f"the fact {row.fact!r} is not declared for this trigger", row.fact)
	try:
		fact_type = FactType(fact_types[row.fact])
	except ValueError:
		raise _RowError("fact_type_unknown", f"the fact {row.fact!r} has no known type", row.fact) from None
	try:
		operator = Operator(row.operator)
	except ValueError:
		raise _RowError("operator_unknown", f"{row.operator!r} is not an operator", row.operator) from None
	if operator not in OPERATORS[fact_type]:
		raise _RowError(
			"operator_not_for_type",
			f"'{operator}' does not apply to the {fact_type} fact {row.fact!r}",
			operator,
		)
	return _CompiledRow(row.fact, fact_type, operator, _operand(fact_type, operator, row.value))
