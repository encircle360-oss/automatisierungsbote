"""The trial of a setup on the latest cases, without Frappe: a case that was decided is asked again from the facts its
decision stored, with the setup that is tried, and the new answer is set beside the old one and beside what was
booked. A trial asks and compares; it executes nothing and writes no decision.

What it costs is one call for each case, each reading of the template and each model (`calls`), so the number of cases
is bounded (`clamp`). A block of the tried setup that the stored facts cannot make content for is reported as not
available for that case: the case did not have it when it was decided."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from functools import partial

from automatisierungsbote.core.canonical import decimal_text, freeze
from automatisierungsbote.core.context import Setup
from automatisierungsbote.core.evaluation import (
	Ask,
	Guard,
	_attempt,
	asked_readings,
	build_questions,
	comparable_readings,
	isolated,
)
from automatisierungsbote.core.questions import RawAnswer, read_answer
from automatisierungsbote.core.readings import Given, settle
from automatisierungsbote.core.registry import ContextBlock, PromptTemplate
from automatisierungsbote.core.results import Reason

DEFAULT_CASES = 50
"""How many of the latest cases a trial takes unless it is asked for another number."""
MAX_CASES = 200
"""The most cases one trial takes."""
SHOWN = 300
"""The most characters of an answer that a trial shows."""


def clamp(count: object) -> int:
	"""The number of cases of a trial: what is asked for from 1 up to `MAX_CASES`, and `DEFAULT_CASES` for anything
	that is no such number."""
	if isinstance(count, str) and count.strip().isdecimal():
		count = int(count)
	if isinstance(count, bool) or not isinstance(count, int) or count < 1:
		return DEFAULT_CASES
	return min(count, MAX_CASES)


def calls(cases: int, readings: int, models: int) -> int:
	"""How many model calls a trial makes: one for each case, reading and model."""
	return cases * readings * models


def _shown(value: object) -> object:
	if isinstance(value, Decimal):
		return decimal_text(value)
	if isinstance(value, Mapping):
		return {key: _shown(item) for key, item in value.items()}
	if isinstance(value, list | tuple):
		return [_shown(item) for item in value]
	return value


def answer_text(facts: Mapping[str, object] | None, answer_as: str) -> str:
	"""An answer as a short text for a person: the chosen value of a choice or a classification, or the fields of an
	extraction or a record as JSON in a fixed order; empty for no answer. The evidence of a choice is not shown."""
	if not facts:
		return ""
	if answer_as in facts:
		text = str(facts[answer_as])
	else:
		prefix = f"{answer_as}."
		fields = {key[len(prefix) :]: _shown(value) for key, value in facts.items() if key.startswith(prefix)}
		text = json.dumps(fields, sort_keys=True, ensure_ascii=False)
	return text if len(text) <= SHOWN else text[: SHOWN - 1] + "…"


@dataclass(frozen=True)
class Old:
	"""What a decided case stored of its model call: the facts it sent, the facts of its valid answer (none when it
	had no answer, then `reason` says why), the setup it was asked with where it recorded one, and what was finally
	booked as the caller names it."""

	name: str
	facts_sent: Mapping[str, object]
	answer: Mapping[str, object]
	reason: str = ""
	setup: Mapping[str, object] | None = None
	booked: str = ""


@dataclass(frozen=True)
class Result:
	"""One case of a trial: the old answer and the new one as texts, why there is no new answer, what was booked, the
	titles of the blocks of the tried setup the case cannot show, whether the answers are the same, the version of the
	setup the old answer was asked with (None where it recorded none), and how many calls were made."""

	name: str
	old_answer: str
	new_answer: str
	new_reason: str
	booked: str
	unavailable: tuple[str, ...]
	same: bool
	old_setup_version: int | None
	calls: int


def _unavailable(
	setup: Setup, declared: Mapping[str, ContextBlock], sent: Mapping[str, object]
) -> tuple[str, ...]:
	missing = []
	for name in setup.blocks:
		try:
			empty = declared[name].piece(sent) is None
		except Exception:
			empty = True
		if empty:
			missing.append(declared[name].title)
	return tuple(missing)


def _version(setup: Mapping[str, object] | None) -> int | None:
	version = setup.get("text_version") if setup is not None else None
	return version if isinstance(version, int) and not isinstance(version, bool) else None


def run_case(
	template: PromptTemplate,
	declared: Mapping[str, ContextBlock],
	setup: Setup,
	old: Old,
	models: Sequence[tuple[str, Ask]],
	answer_as: str,
	guard: Guard = isolated,
	parameters: Mapping[str, object] | None = None,
) -> Result:
	"""Asks one decided case again: every reading of the template of every model, from the stored facts with the
	setup that is tried, one after the other and each on its own, and settles the answer from them as the engine
	does. Nothing is recorded and nothing executed; a call that fails is a case without a new answer."""
	sent = freeze(dict(old.facts_sent))
	missing = _unavailable(setup, declared, sent)  # type: ignore[arg-type]
	old_answer = answer_text(old.answer, answer_as)

	def result(new: str, reason: str, made: int, *, same: bool = False) -> Result:
		return Result(old.name, old_answer, new, reason, old.booked, missing, same, _version(old.setup), made)

	questions = build_questions(
		template,
		sent,  # type: ignore[arg-type]
		sent,  # type: ignore[arg-type]
		parameters or {},
		guard,
		setup,
		declared,
		len(models),
	)
	if isinstance(questions, Reason):
		return result("", questions.code, 0)
	readings = asked_readings(template, sent, len(models), guard)  # type: ignore[arg-type]
	given: list[Given] = []
	made = 0
	for slot, (_model, ask) in enumerate(models, 1):
		for reading, question in zip(readings, questions, strict=True):
			label = reading.name + (f"#{slot}" if len(models) > 1 else "")
			made += 1
			ok, raw = _attempt(guard, "model", partial(ask, question))
			if not ok or not isinstance(raw, RawAnswer):
				return result("", "model_call_failed", made)
			if raw.failure:
				return result("", raw.failure, made)
			read = read_answer(question, raw.text, answer_as)
			if not read.valid:
				return result("", "model_answer_invalid", made)
			given.append(Given(label, read.facts))  # type: ignore[arg-type]
	brought = comparable_readings(template, given, sent, guard)  # type: ignore[arg-type]
	settled = settle(questions[0].kind, answer_as, brought, template.core_fields, template.ignored_fields)
	if not settled.settled:
		return result("", "readings_disagree", made)
	new = answer_text(settled.facts, answer_as)
	return result(new, "", made, same=bool(old_answer) and old_answer == new)
