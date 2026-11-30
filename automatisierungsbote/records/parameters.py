"""The parameters of a rule as the form of a rule edits them.

Each parameter the action declares (`core.registry.Parameter`) has a control: a check is on or off, a number is text
read exactly, a list of lines is text with one entry per line, and a text is text. Everything else the parameters
hold stays beside the controls as a JSON object, so that nothing a person wrote by hand is lost. A stored value that
a control would change, such as a number written as a string, stays there too.

On the way back an empty control and a check that is off leave their parameter out; a number written without a
fraction is an integer and one with a fraction a `Decimal`, never a float; and the parameters are written as
`core.canonical.written_json` writes them. Every problem is named with the parameter it is in and a code the desk
translates."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal

from automatisierungsbote.core.canonical import CanonicalError, decimal_text, plain, written_json
from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.records.values import StoredValueError, parse_object

NUMBER = re.compile(r"[+-]?[0-9]+(?:[.,][0-9]+)?")
"""A number as a person types it: digits with at most one decimal point or comma, and no thousands separators."""
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
OTHER = ""
"""The place of a problem of the other parameters, which have no key of their own."""
ON, OFF = (True, 1, "1"), (False, 0, "0", "", None)


@dataclass(frozen=True)
class ParameterProblem:
	key: str
	code: str
	detail: str = ""


class InvalidParameters(ValueError):
	def __init__(self, problems: tuple[ParameterProblem, ...]) -> None:
		super().__init__("; ".join(f"{problem.key}: {problem.code}" for problem in problems))
		self.problems = problems


def _fits(parameter: Parameter, value: object) -> bool:
	"""Whether a control shows the value so that it comes back the same."""
	match parameter.type:
		case ParameterType.CHECK:
			return isinstance(value, bool)
		case ParameterType.NUMBER:
			return isinstance(value, Decimal) or (isinstance(value, int) and not isinstance(value, bool))
		case ParameterType.LINES:
			return (
				isinstance(value, list)
				and bool(value)
				and all(isinstance(item, str) and _line(item) for item in value)
			)
		case _:
			return isinstance(value, str) and bool(value) and value == value.strip()


def _line(item: str) -> bool:
	return bool(item) and item == item.strip() and "\n" not in item and "\r" not in item


def _shown(parameter: Parameter, value: object) -> object:
	match parameter.type:
		case ParameterType.CHECK:
			return value is True
		case ParameterType.NUMBER:
			if value is None:
				return ""
			if isinstance(value, Decimal):
				text = decimal_text(value)
				return text if "." in text else f"{text}.0"
			return str(value)
		case ParameterType.LINES:
			return "\n".join(value) if isinstance(value, list) else ""
		case _:
			return value if isinstance(value, str) else ""


def editor_values(
	declared: Iterable[Parameter], stored: str | None
) -> tuple[dict[str, object], dict[str, object]]:
	"""The value of each declared parameter for its control, and the other parameters as they are stored. Raises
	`StoredValueError` when the stored parameters are no JSON object with exact numbers."""
	other = parse_object(stored)
	values: dict[str, object] = {}
	for parameter in declared:
		value = other.get(parameter.key)
		if parameter.key in other and _fits(parameter, value):
			del other[parameter.key]
		else:
			value = None
		values[parameter.key] = _shown(parameter, value)
	return values, other


def _number(value: object) -> int | Decimal | None:
	if value is None:
		return None
	if isinstance(value, int) and not isinstance(value, bool):
		return value
	if not isinstance(value, str):
		raise ValueError
	text = value.strip()
	if not text:
		return None
	if NUMBER.fullmatch(text) is None:
		raise ValueError
	if "." in text or "," in text:
		return Decimal(text.replace(",", "."))
	return int(text)


def _lines(value: object) -> list[str] | None:
	if value is None:
		return None
	if isinstance(value, str):
		items = value.splitlines()
	elif isinstance(value, list) and all(isinstance(item, str) for item in value):
		items = list(value)
	else:
		raise ValueError
	lines = [item.strip() for item in items if item.strip()]
	return lines or None


def _text_problems(parameter: Parameter, text: str) -> list[ParameterProblem]:
	if not parameter.placeholders:
		return []
	found = [
		ParameterProblem(parameter.key, "placeholder_unknown", name)
		for name in PLACEHOLDER.findall(text)
		if name not in parameter.placeholders
	]
	rest = PLACEHOLDER.sub("", text)
	if not found and ("{" in rest or "}" in rest):
		found.append(ParameterProblem(parameter.key, "brace_invalid", text))
	return found


def _read(parameter: Parameter, value: object) -> tuple[object, list[ParameterProblem]]:
	"""The value of a control as the parameter stores it, `None` to leave it out, and its problems."""
	invalid = [ParameterProblem(parameter.key, f"{parameter.type.value}_invalid", str(value))]
	match parameter.type:
		case ParameterType.CHECK:
			if value in ON and not isinstance(value, float):
				return True, []
			if value in OFF and not isinstance(value, float):
				return None, []
			return None, invalid
		case ParameterType.NUMBER:
			try:
				return _number(value), []
			except ValueError:
				return None, invalid
		case ParameterType.LINES:
			try:
				return _lines(value), []
			except ValueError:
				return None, invalid
		case _:
			if value is None:
				return None, []
			if not isinstance(value, str):
				return None, invalid
			text = value.strip()
			return (text or None), _text_problems(parameter, text)


def _other(other: object) -> dict[str, object] | None:
	if other is None or isinstance(other, str):
		try:
			return parse_object(other)
		except StoredValueError:
			return None
	if not isinstance(other, Mapping):
		return None
	try:
		plain(other)
	except CanonicalError:
		return None
	return dict(other)


def build_parameters(
	declared: Iterable[Parameter], values: Mapping[str, object], other: object = None
) -> dict[str, object]:
	"""The parameters from the values of the controls and the other parameters, as JSON text or as an object.
	Raises `InvalidParameters` with every problem."""
	declared = tuple(declared)
	by_key = {parameter.key: parameter for parameter in declared}
	problems = [ParameterProblem(key, "parameter_unknown", key) for key in values if key not in by_key]
	built: dict[str, object] = {}
	for parameter in declared:
		value, found = _read(parameter, values.get(parameter.key))
		problems += found
		if value is not None and not found:
			built[parameter.key] = value
	rest = _other(other)
	if rest is None:
		problems.append(ParameterProblem(OTHER, "other_invalid"))
	else:
		problems += [
			ParameterProblem(OTHER, "other_repeats", parameter.key)
			for parameter in declared
			if parameter.key in rest and parameter.key in built
		]
	if problems:
		raise InvalidParameters(tuple(problems))
	return {**built, **(rest or {})}


def parameters_text(parameters: Mapping[str, object]) -> str:
	"""The text of the field Parameters: the JSON a person would write, or nothing for no parameters."""
	return written_json(parameters) if parameters else ""
