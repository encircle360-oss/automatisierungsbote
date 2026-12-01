"""A decision as the trial of a setup reads it back, without Frappe: the facts the question was asked with, the answer
it got or why it got none, and the setup it was asked with, from the canonical JSON the decision stores."""

import json
from collections.abc import Mapping

from automatisierungsbote.core.trial import Old
from automatisierungsbote.records.values import StoredValueError, restore

NO_ANSWER = "no_answer"
"""The reason of a decision whose call gave no answer and recorded no reading that says why."""


def _reason(call: Mapping[str, object]) -> str:
	if call.get("answer") == "valid":
		return ""
	readings = call.get("readings")
	if isinstance(readings, list):
		for reading in readings:
			if isinstance(reading, dict) and reading.get("reason"):
				return str(reading["reason"])
	return NO_ANSWER


def old_from_json(name: str, text: object, booked: str = "") -> Old | None:
	"""What a decision stored of its model call, or None when it has none or does not read as one. `booked` says what
	was finally booked, as the caller found it. The values of the facts come back as the core built them."""
	try:
		call = json.loads(text)["model_call"]  # type: ignore[arg-type]
		if not isinstance(call, dict):
			return None
		sent, answer = call["facts_sent"], call.get("answer_facts", {})
		question = call.get("question", {})
		if not all(isinstance(item, dict) for item in (sent, answer, question)):
			return None
		setup = question.get("setup")
		return Old(
			name=name,
			facts_sent=restore(sent),  # type: ignore[arg-type]
			answer=restore(answer),  # type: ignore[arg-type]
			reason=_reason(call),
			setup=setup if isinstance(setup, dict) else None,
			booked=booked,
		)
	except ValueError, TypeError, KeyError, StoredValueError:
		return None
