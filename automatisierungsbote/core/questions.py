"""The bounded question of a model step and the strict reading of its answer.

A prompt template declares which of three kinds of question it asks, and with it the only answers it accepts:

- `Choice`: one value out of the allowed values, which come from a parameter of the rule or from a fact of the case,
  such as the account roles a rule allows or the numbers of the open invoices;
- `Classification`: one label out of a fixed set the template declares;
- `Extraction`: a fixed structure of typed fields, each with its bounds.

The model is asked to answer with one JSON object and nothing else. `read_answer` reads it strictly: the whole text is
the object (a single fenced code block around it is taken off), no key is missing or added, a choice or a label is
exactly one of the allowed values, and an extracted field has its type and lies within its bounds. Numbers are read
as exact decimals. Anything else is no valid answer, with the problem as a code. A valid answer becomes facts of the
case under the name the rule gives it (`answer_as`): the value of a choice or a label as the fact `answer_as` of
the type code, each extracted field as the fact `<answer_as>.<field>` of its type. An answer never widens what the
rule may do: it only selects within what the rule, its conditions and its checks allow.

A `Question` is what is asked: the template and its version, the facts sent, the rendered prompt, the allowed
answers, and the limits of the call the template declares: the output tokens the model may answer with and the
seconds it may take. Its canonical form (`Question.form`) holds the kind, the allowed answers and the limits; with the
template, its version and the facts sent it is part of the decision's canonical form, so that the record shows
exactly what was asked and within which limits."""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar

from automatisierungsbote.core.canonical import CanonicalError, decimal_text, freeze
from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.names import is_name

VALUE_LIMIT = 200
"""The longest allowed value, label or extracted text, in characters."""
VALUES_LIMIT = 200
"""The most allowed values or labels one question offers."""
ANSWER_LIMIT = 20000
"""The longest raw answer that is read at all, in characters."""
ANSWER_KEY = "answer"
"""The one key of the answer to a choice or a classification."""
FIELD_NAME = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")
"""The name of an extracted field: one plain word, without dots, so that `<answer_as>.<field>` is a plain name."""
MAX_TOKENS = 512
"""The output tokens a model may answer with, unless its template declares another limit."""
TIMEOUT_SECONDS = 30
"""The seconds a model may take to answer, unless its template declares another limit."""
MAX_TOKENS_LIMIT = 32768
"""The highest output limit a template may declare: room for a model that reasons before it answers, and still a
bound on what one call may cost."""
TIMEOUT_LIMIT = 120
"""The highest time limit a template may declare, in seconds: the call runs inside the evaluation job, which the
queue stops after a few minutes."""
ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
FENCED = re.compile(r"```(?:json)?[ \t]*\n(?P<body>.*)\n[ \t]*```", re.DOTALL)


class InvalidQuestion(ValueError):
	"""A declaration of a question or an answer that is not well formed."""


class QuestionKind(StrEnum):
	CHOICE = "choice"
	CLASSIFICATION = "classification"
	EXTRACTION = "extraction"


def _is_count(value: object, minimum: int) -> bool:
	return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def within_limits(max_tokens: object, timeout_seconds: object) -> bool:
	"""Whether the limits of a call are whole numbers from 1 up to `MAX_TOKENS_LIMIT` tokens and `TIMEOUT_LIMIT`
	seconds."""
	return (
		_is_count(max_tokens, 1)
		and _is_count(timeout_seconds, 1)
		and max_tokens <= MAX_TOKENS_LIMIT  # type: ignore[operator]
		and timeout_seconds <= TIMEOUT_LIMIT  # type: ignore[operator]
	)


def allowed_values(value: object) -> tuple[str, ...] | None:
	"""The allowed values of a choice as given by a parameter or a fact: a list of distinct texts, each without
	surrounding whitespace and at most `VALUE_LIMIT` characters, at most `VALUES_LIMIT` of them; None otherwise."""
	if isinstance(value, str) or not isinstance(value, list | tuple):
		return None
	values = tuple(value)
	if not 0 < len(values) <= VALUES_LIMIT or len(set(values)) != len(values):
		return None
	for item in values:
		if not isinstance(item, str) or not item or item != item.strip() or len(item) > VALUE_LIMIT:
			return None
	return values


@dataclass(frozen=True)
class Choice:
	"""One value out of the allowed values, which a parameter of the rule or a fact of the case gives; exactly one
	of the two is named. A fact named here is one the template sends."""

	parameter: str | None = None
	fact: str | None = None
	kind: ClassVar[QuestionKind] = QuestionKind.CHOICE

	def __post_init__(self) -> None:
		named = [name for name in (self.parameter, self.fact) if name is not None]
		if len(named) != 1 or not is_name(named[0]):
			raise InvalidQuestion("a choice takes its allowed values from one parameter or one fact, by name")


@dataclass(frozen=True)
class Classification:
	"""One label out of a fixed set of at least two plain names."""

	labels: tuple[str, ...]
	kind: ClassVar[QuestionKind] = QuestionKind.CLASSIFICATION

	def __post_init__(self) -> None:
		if isinstance(self.labels, str) or not isinstance(self.labels, list | tuple):
			raise InvalidQuestion("the labels of a classification are a list of plain names")
		labels = tuple(self.labels)
		if (
			not 2 <= len(labels) <= VALUES_LIMIT
			or not all(is_name(label) for label in labels)
			or len(set(labels)) != len(labels)
		):
			raise InvalidQuestion("a classification has at least two distinct labels, each a plain name")
		object.__setattr__(self, "labels", labels)


@dataclass(frozen=True)
class Field:
	"""One field of an extraction: its name, its type, whether the answer must give it, and its bounds. A text or
	code is at most `max_length` characters; a number lies between `minimum` and `maximum` and has at most `places`
	decimal places; a date lies between `earliest` and `latest`. A bound that is None does not bound."""

	name: str
	type: FactType
	required: bool = True
	max_length: int = VALUE_LIMIT
	minimum: Decimal | None = None
	maximum: Decimal | None = None
	places: int | None = None
	earliest: date | None = None
	latest: date | None = None

	def __post_init__(self) -> None:
		if not isinstance(self.name, str) or FIELD_NAME.fullmatch(self.name) is None:
			raise InvalidQuestion(f"the field {self.name!r} is not a plain word")
		try:
			object.__setattr__(self, "type", FactType(self.type))
		except ValueError:
			raise InvalidQuestion(f"the field {self.name!r} has the unknown type {self.type!r}") from None
		if not isinstance(self.required, bool) or not _is_count(self.max_length, 1):
			raise InvalidQuestion(
				f"the field {self.name!r} says whether it is required and how long it may be"
			)
		self._check_bounds()

	def _check_bounds(self) -> None:
		numbers = (self.minimum, self.maximum)
		dates = (self.earliest, self.latest)
		if self.type != FactType.NUMBER and (
			any(item is not None for item in numbers) or self.places is not None
		):
			raise InvalidQuestion(f"only a number field has a minimum, a maximum or places: {self.name!r}")
		if self.type != FactType.DATE and any(item is not None for item in dates):
			raise InvalidQuestion(f"only a date field has an earliest or a latest day: {self.name!r}")
		for bound in numbers:
			if bound is not None and not (isinstance(bound, Decimal) and bound.is_finite()):
				raise InvalidQuestion(f"the bounds of the field {self.name!r} are finite decimals")
		if self.places is not None and not _is_count(self.places, 0):
			raise InvalidQuestion(f"the places of the field {self.name!r} are a whole number from 0 up")
		for bound in dates:
			if bound is not None and (not isinstance(bound, date) or isinstance(bound, datetime)):
				raise InvalidQuestion(f"the bounds of the field {self.name!r} are dates")
		for low, high in (numbers, dates):
			if low is not None and high is not None and low > high:  # type: ignore[operator]
				raise InvalidQuestion(f"the field {self.name!r} has its lower bound above its upper bound")

	def form(self) -> dict[str, object]:
		"""The field as canonical values, with only the bounds it has."""
		bounds = {
			"max_length": self.max_length if self.type in (FactType.TEXT, FactType.CODE) else None,
			"minimum": self.minimum,
			"maximum": self.maximum,
			"places": self.places,
			"earliest": self.earliest,
			"latest": self.latest,
		}
		return {"name": self.name, "type": str(self.type), "required": self.required} | {
			key: value for key, value in bounds.items() if value is not None
		}


@dataclass(frozen=True)
class Extraction:
	"""A fixed structure of at least one typed field, each named once."""

	fields: tuple[Field, ...]
	kind: ClassVar[QuestionKind] = QuestionKind.EXTRACTION

	def __post_init__(self) -> None:
		if isinstance(self.fields, str) or not isinstance(self.fields, list | tuple):
			raise InvalidQuestion("the fields of an extraction are a list of fields")
		fields = tuple(self.fields)
		if not fields or not all(isinstance(item, Field) for item in fields):
			raise InvalidQuestion("an extraction has at least one field, and only fields")
		if len({item.name for item in fields}) != len(fields):
			raise InvalidQuestion("an extraction names each field once")
		object.__setattr__(self, "fields", fields)


type Answer = Choice | Classification | Extraction
ANSWER_TYPES = (Choice, Classification, Extraction)


def answer_fact_types(answer: Answer, answer_as: str) -> dict[str, FactType]:
	"""The facts a valid answer adds, by key, with their types."""
	if isinstance(answer, Extraction):
		return {f"{answer_as}.{item.name}": item.type for item in answer.fields}
	return {answer_as: FactType.CODE}


@dataclass(frozen=True)
class Question:
	"""What a model step asks: the template and its version, the facts sent (exactly those the template names, or
	what its redaction made of them), the rendered prompt, the allowed answers: the values of a choice or the
	labels of a classification in `allowed`, the fields of an extraction in `fields`; and the limits of the call:
	at most `max_tokens` output tokens within `timeout_seconds`."""

	template: str
	template_version: int
	kind: QuestionKind
	facts_sent: Mapping[str, object] = field(repr=False)
	prompt: str = field(repr=False)
	allowed: tuple[str, ...] = field(default=(), repr=False)
	fields: tuple[Field, ...] = ()
	max_tokens: int = MAX_TOKENS
	timeout_seconds: int = TIMEOUT_SECONDS

	def __post_init__(self) -> None:
		if not is_name(self.template) or not _is_count(self.template_version, 1):
			raise InvalidQuestion("a question names its template and the template's version")
		if not within_limits(self.max_tokens, self.timeout_seconds):
			raise InvalidQuestion("the limits of a question are within the bounds of the core")
		object.__setattr__(self, "kind", QuestionKind(self.kind))
		if not isinstance(self.prompt, str) or not self.prompt.strip():
			raise InvalidQuestion("a question has a prompt")
		if not isinstance(self.facts_sent, Mapping):
			raise InvalidQuestion("the facts sent are a mapping")
		try:
			object.__setattr__(self, "facts_sent", freeze(self.facts_sent))
		except CanonicalError as error:
			raise InvalidQuestion(f"the facts sent have no canonical form: {error}") from None
		if self.kind == QuestionKind.EXTRACTION:
			Extraction(self.fields)
			if self.allowed:
				raise InvalidQuestion("an extraction allows fields, not values")
		else:
			if self.fields:
				raise InvalidQuestion("a choice or a classification allows values, not fields")
			values = allowed_values(self.allowed)
			if values is None:
				raise InvalidQuestion("a choice or a classification allows a list of distinct values")
			object.__setattr__(self, "allowed", values)

	def form(self) -> dict[str, object]:
		"""The kind, the allowed answers and the limits of the call as canonical values: what the decision records of
		the question beside the template, its version and the facts sent."""
		limits = {"max_tokens": self.max_tokens, "timeout_seconds": self.timeout_seconds}
		if self.kind == QuestionKind.EXTRACTION:
			return {"kind": str(self.kind), "fields": [item.form() for item in self.fields]} | limits
		return {"kind": str(self.kind), "allowed": list(self.allowed)} | limits

	def instructions(self) -> str:
		"""The fixed instructions of the core that come before the prompt of the template: how to answer."""
		start = "Answer the question below with exactly one JSON object and nothing else: no text before or after it."
		if self.kind == QuestionKind.EXTRACTION:
			lines = [f"- {_describe(item)}" for item in self.fields]
			return "\n".join(
				(
					start,
					"The object has exactly these keys:",
					*lines,
					"Write null for an optional key the record does not state. Never guess a value.",
				)
			)
		what = "values" if self.kind == QuestionKind.CHOICE else "labels"
		return (
			f'{start}\nThe object has the one key "{ANSWER_KEY}", whose value is exactly one of these {what}, '
			f"written as it is given: {json.dumps(list(self.allowed), ensure_ascii=False)}"
		)

	def messages(self) -> list[dict[str, str]]:
		"""The messages of the request in the common chat format: the instructions, then the prompt."""
		return [
			{"role": "system", "content": self.instructions()},
			{"role": "user", "content": self.prompt},
		]

	def json_schema(self) -> dict[str, object]:
		"""The JSON schema of the answer, for a model that takes a structured output. It holds the keys, the types and
		the allowed values only: providers differ in the keywords they take, a schema holds the bounds of a number as
		floats, and `read_answer` checks every bound exactly anyway."""
		if self.kind == QuestionKind.EXTRACTION:
			properties = {item.name: _schema(item) for item in self.fields}
			required = [item.name for item in self.fields]
		else:
			properties = {ANSWER_KEY: {"type": "string", "enum": list(self.allowed)}}
			required = [ANSWER_KEY]
		return {
			"type": "object",
			"properties": properties,
			"required": required,
			"additionalProperties": False,
		}


def _describe(item: Field) -> str:
	parts = [f'"{item.name}": ', "required" if item.required else "optional"]
	if item.type in (FactType.TEXT, FactType.CODE):
		parts.append(f", a string of at most {item.max_length} characters")
	elif item.type == FactType.NUMBER:
		parts.append(", a JSON number")
		if item.places is not None:
			parts.append(f" with at most {item.places} decimal places")
		if item.minimum is not None:
			parts.append(f", at least {decimal_text(item.minimum)}")
		if item.maximum is not None:
			parts.append(f", at most {decimal_text(item.maximum)}")
	elif item.type == FactType.DATE:
		parts.append(", a date as a string YYYY-MM-DD")
		if item.earliest is not None:
			parts.append(f", not before {item.earliest.isoformat()}")
		if item.latest is not None:
			parts.append(f", not after {item.latest.isoformat()}")
	else:
		parts.append(", true or false")
	return "".join(parts)


_SCHEMA_TYPES = {
	FactType.TEXT: "string",
	FactType.CODE: "string",
	FactType.NUMBER: "number",
	FactType.DATE: "string",
	FactType.BOOLEAN: "boolean",
}


def _schema(item: Field) -> dict[str, object]:
	kind = _SCHEMA_TYPES[item.type]
	return {"type": kind if item.required else [kind, "null"]}


@dataclass(frozen=True)
class RawAnswer:
	"""What the adapter got from the model: the raw text (empty when there is none), the identity of the model, the
	duration in milliseconds, and the reason code of a failure (empty when the model answered). An answer cut at
	the length limit or one that came after the timeout has a failure and keeps the text that came back, so that the
	decision records it; it is never read."""

	text: str = field(repr=False)
	model: str
	duration_ms: int
	failure: str = ""

	def __post_init__(self) -> None:
		if not isinstance(self.text, str) or not isinstance(self.model, str) or not self.model.strip():
			raise InvalidQuestion("a raw answer has its text and names the model")
		if not _is_count(self.duration_ms, 0):
			raise InvalidQuestion("the duration of a raw answer is a whole number of milliseconds from 0 up")
		if self.failure and not is_name(self.failure):
			raise InvalidQuestion("the failure of a raw answer is a plain code")


@dataclass(frozen=True)
class Reading:
	"""The answer as read: the facts it adds when it is valid, or None with the problem as a code."""

	facts: Mapping[str, object] | None
	problem: str = ""

	@property
	def valid(self) -> bool:
		return self.facts is not None


def _invalid(problem: str) -> Reading:
	return Reading(None, problem)


class _NotJson(ValueError):
	pass


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
	keys = [key for key, _value in pairs]
	if len(set(keys)) != len(keys):
		raise _NotJson("a key comes twice")
	return dict(pairs)


def _refuse_constant(name: str) -> object:
	raise _NotJson(name)


def _parse(text: str) -> object:
	"""The JSON value of the whole text, with numbers as exact values; a fenced block around it is taken off."""
	stripped = text.strip()
	fenced = FENCED.fullmatch(stripped)
	body = fenced["body"] if fenced else stripped
	return json.loads(body, parse_float=Decimal, parse_constant=_refuse_constant, object_pairs_hook=_unique)


def read_answer(question: Question, text: object, answer_as: str) -> Reading:
	"""Reads a raw answer strictly against its question; never raises."""
	if not isinstance(text, str) or not text.strip():
		return _invalid("answer_empty")
	if len(text) > ANSWER_LIMIT:
		return _invalid("answer_too_long")
	try:
		value = _parse(text)
	except ValueError, RecursionError:
		return _invalid("answer_not_json")
	if not isinstance(value, dict):
		return _invalid("answer_not_an_object")
	if question.kind == QuestionKind.EXTRACTION:
		try:
			return _read_fields(question.fields, value, answer_as)
		except CanonicalError:
			return _invalid("answer_not_exact")
	if set(value) != {ANSWER_KEY}:
		return _invalid("answer_keys")
	chosen = value[ANSWER_KEY]
	if not isinstance(chosen, str) or chosen not in question.allowed:
		return _invalid("answer_not_allowed")
	return Reading(freeze({answer_as: chosen}))  # type: ignore[arg-type]


def _read_fields(fields: tuple[Field, ...], value: dict[str, object], answer_as: str) -> Reading:
	names = {item.name for item in fields}
	if not set(value) <= names:
		return _invalid("answer_keys")
	facts: dict[str, object] = {}
	for item in fields:
		given = value.get(item.name)
		if given is None:
			if item.required:
				return _invalid(f"field_missing.{item.name}")
			continue
		read = _read_field(item, given)
		if isinstance(read, Reading):
			return read
		facts[f"{answer_as}.{item.name}"] = read
	if not facts:
		return _invalid("answer_empty")
	return Reading(freeze(facts))  # type: ignore[arg-type]


def _read_field(item: Field, given: object) -> object:
	"""The value of one field, or the Reading that refuses it."""
	invalid = _invalid(f"field_invalid.{item.name}")
	outside = _invalid(f"field_out_of_bounds.{item.name}")
	if item.type in (FactType.TEXT, FactType.CODE):
		if not isinstance(given, str) or not given.strip():
			return invalid
		return given if len(given) <= item.max_length else outside
	if item.type == FactType.NUMBER:
		if isinstance(given, bool) or not isinstance(given, int | Decimal):
			return invalid
		number = Decimal(given)
		places = -int(number.as_tuple().exponent)
		if item.places is not None and places > item.places:
			return outside
		if (item.minimum is not None and number < item.minimum) or (
			item.maximum is not None and number > item.maximum
		):
			return outside
		return number
	if item.type == FactType.DATE:
		if not isinstance(given, str) or ISO_DATE.fullmatch(given) is None:
			return invalid
		try:
			day = date.fromisoformat(given)
		except ValueError:
			return invalid
		if (item.earliest is not None and day < item.earliest) or (
			item.latest is not None and day > item.latest
		):
			return outside
		return day
	return given if isinstance(given, bool) else invalid
