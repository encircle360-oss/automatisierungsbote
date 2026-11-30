"""The options of the select fields and the JSON of the values the core stores.

The select fields hold words, such as "Released" or "No Answer", that the desk shows and translates; the mappings of
this module turn them into the members of the core and back. Facts, previews and the facts sent to a model are stored
as the canonical JSON of the core, with tags for decimals and dates, and `restore` reads them back exactly.
Parameters are JSON written by a person, read with every number as a `Decimal`."""

import json
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from automatisierungsbote.core.canonical import DATE_TAG, DATETIME_TAG, DECIMAL_TAG, CanonicalError, plain
from automatisierungsbote.core.decision import Origin
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.outcome import ModelAnswer, Outcome


class StoredValueError(ValueError):
	"""A stored value that does not read back; `code` is a plain name the desk translates."""

	def __init__(self, code: str) -> None:
		super().__init__(code)
		self.code = code


class Review(StrEnum):
	"""What a person did with a proposal."""

	CONFIRMED = "confirmed"
	CHANGED = "changed"
	REJECTED = "rejected"


STATES: Mapping[RuleState, str] = {
	RuleState.DRAFT: "Draft",
	RuleState.RELEASED: "Released",
	RuleState.SUSPENDED: "Suspended",
	RuleState.RETIRED: "Retired",
}
MODES: Mapping[Mode, str] = {
	Mode.OFF: "Off",
	Mode.SHADOW: "Shadow",
	Mode.PROPOSAL: "Proposal",
	Mode.AUTOMATIC: "Automatic",
}
OUTCOMES: Mapping[Outcome, str] = {
	Outcome.CERTAIN: "Certain",
	Outcome.PROPOSAL: "Proposal",
	Outcome.CANDIDATE: "Candidate",
	Outcome.NONE: "None",
}
ORIGINS: Mapping[Origin, str] = {Origin.RULE: "Rule", Origin.PERSON: "Person"}
"""Who took a decision: the rules through the engine, or a person by hand."""
ANSWERS: Mapping[ModelAnswer, str] = {ModelAnswer.VALID: "Valid", ModelAnswer.NO_ANSWER: "No Answer"}
AGREEMENTS: Mapping[bool | None, str] = {None: "Unknown", True: "Agreed", False: "Disagreed"}
"""Whether what a rule would have done in shadow agreed with what was done: not known yet, agreed, disagreed."""
REVIEWS: Mapping[Review, str] = {
	Review.CONFIRMED: "Confirmed",
	Review.CHANGED: "Changed",
	Review.REJECTED: "Rejected",
}


def to_stored[Member](mapping: Mapping[Member, str], value: object) -> str:
	"""The option of a member, given as the member or as its value in the core."""
	for member, option in mapping.items():
		if value == member:
			return option
	raise StoredValueError("option_unknown")


def from_stored[Member](mapping: Mapping[Member, str], option: object) -> Member:
	"""The member of an option; anything that is not exactly one of the options is refused."""
	for member, stored in mapping.items():
		if option == stored:
			return member
	raise StoredValueError("option_unknown")


_TAGS = {
	DECIMAL_TAG: Decimal,
	DATE_TAG: date.fromisoformat,
	DATETIME_TAG: datetime.fromisoformat,
}


def restore(value: object) -> object:
	"""A value of the canonical JSON as the core built it: tagged decimals, dates and datetimes come back as such."""
	if isinstance(value, Mapping):
		if any(key.startswith("$") for key in value):
			return _tagged(value)
		return {key: restore(item) for key, item in value.items()}
	if isinstance(value, list):
		return [restore(item) for item in value]
	if isinstance(value, float):
		raise StoredValueError("stored_value_invalid")
	return value


def _tagged(value: Mapping) -> object:
	if len(value) != 1:
		raise StoredValueError("stored_value_invalid")
	((tag, text),) = value.items()
	read = _TAGS.get(tag)
	if read is None or not isinstance(text, str):
		raise StoredValueError("stored_value_invalid")
	try:
		restored = read(text)
	except ValueError, InvalidOperation:
		raise StoredValueError("stored_value_invalid") from None
	return restored


def _refuse_constant(name: str) -> object:
	raise ValueError(name)


def parse_object(text: str | None) -> dict[str, object]:
	"""The JSON object a person wrote, with every number with a fraction as a Decimal; nothing is an empty object.
	What is not an object, or has no canonical form, is refused."""
	if text is None or not text.strip():
		return {}
	try:
		value = json.loads(text, parse_float=Decimal, parse_constant=_refuse_constant)
		if not isinstance(value, dict):
			raise ValueError("not an object")
		plain(value)
	except ValueError, CanonicalError:
		raise StoredValueError("parameters_invalid") from None
	return value
