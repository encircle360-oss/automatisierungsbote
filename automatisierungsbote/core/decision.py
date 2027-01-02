"""The decision record: the immutable value of one evaluation of one case.

A decision holds everything needed to understand it later without recomputing anything: the subject, the
generation of the evaluation, the rules it rests on with version and hash, the facts it used, the results of the
checks with their reasons, the outcome and mode, the preview of the action, and for a model step the call as it
happened. Its canonical form (`canonical_json`) is what is stored; `duplicate_key` is unique per subject and
generation, so one evaluation can never be recorded twice.

A decision of a case whose proposal was cross-checked also records both rules (`CrossCheck`); its canonical form has
that section only then.

A decision has an origin. The engine makes a decision of a rule; a decision a person took (`Decision.by_hand`)
records the document a person posted or assigned by hand, outside the rules: it rests on no rule, asks no model,
runs no check, executes nothing, and its preview holds what the person did and was shown. Its canonical form names
the origin; that of a rule's decision does not, so it reads as it always has.

Facts, previews, reasons' details and the model call can name people and accounts. They are stored with the
decision and never logged: `log_fields` gives what may be logged, only ids and classes, and the representation of a
decision shows the same."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from automatisierungsbote.core.canonical import CanonicalError, canonical_json, digest, freeze
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.outcome import ModelAnswer, Outcome, Verdict
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import RuleRef

DECISION_FORMAT = 4
"""The version of the canonical form of a decision; 2 added the question and the facts the answer added to the
model call, 3 the limits of the call to the question, 4 the readings of the call."""


BY_HAND = "recorded_by_hand"
"""The reason code every decision a person took starts with."""


class InvalidDecision(ValueError):
	"""A decision record that is not well formed."""


class Origin(StrEnum):
	"""Who took a decision: the rules, through the engine, or a person by hand."""

	RULE = "rule"
	PERSON = "person"


def _text(value: object) -> bool:
	return isinstance(value, str) and bool(value.strip())


def _count(value: object, minimum: int) -> bool:
	return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


@dataclass(frozen=True)
class Subject:
	"""The document a decision is about, by its type and name: ids, never content."""

	document_type: str
	name: str

	def __post_init__(self) -> None:
		if not _text(self.document_type) or ":" in self.document_type or not _text(self.name):
			raise InvalidDecision("a subject is a document type without ':' and a name, both not empty")

	@property
	def key(self) -> str:
		return f"{self.document_type}:{self.name}"


@dataclass(frozen=True)
class ReadingRecord:
	"""One reading of a model step as it happened: its name, the model that was asked, how long it took, whether it
	gave a valid answer or why not (`reason` and `detail`), the raw answer verbatim, for a tolerant record what was
	repaired in reading it, the tokens the provider reported, and whether it was read again from an earlier call
	(`reused`), which asked no model."""

	name: str
	model: str
	duration_ms: int
	answer: ModelAnswer
	raw_answer: str = field(repr=False)
	reason: str = ""
	detail: str = field(default="", repr=False)
	repairs: tuple[str, ...] = field(default=(), repr=False)
	tokens_in: int | None = None
	tokens_out: int | None = None
	reused: bool = False

	def __post_init__(self) -> None:
		if any(value is not None and not _count(value, 0) for value in (self.tokens_in, self.tokens_out)):
			raise InvalidDecision("the tokens of a reading are whole numbers from 0 up, or not reported")
		if not isinstance(self.reused, bool):
			raise InvalidDecision("whether a reading was read again is true or false")
		if not is_name(self.name) or not _text(self.model) or not _count(self.duration_ms, 0):
			raise InvalidDecision(
				"a reading names itself and the model, with a duration in milliseconds from 0"
			)
		if not isinstance(self.raw_answer, str) or not isinstance(self.detail, str):
			raise InvalidDecision("the raw answer and the detail of a reading are text")
		object.__setattr__(self, "answer", ModelAnswer(self.answer))
		if (self.answer == ModelAnswer.VALID) != (self.reason == ""):
			raise InvalidDecision(
				"a reading that is no answer names its reason, and one that is valid has none"
			)
		if self.reason and not is_name(self.reason):
			raise InvalidDecision("the reason of a reading is a plain code")
		if isinstance(self.repairs, str) or not isinstance(self.repairs, list | tuple):
			raise InvalidDecision("the repairs of a reading are a list of texts")
		repairs = tuple(self.repairs)
		if not all(_text(item) for item in repairs):
			raise InvalidDecision("the repairs of a reading are a list of texts")
		object.__setattr__(self, "repairs", repairs)

	def content(self) -> dict[str, object]:
		return {
			"reading": self.name,
			"model": self.model,
			"duration_ms": self.duration_ms,
			"answer": str(self.answer),
			"reason": self.reason,
			"detail": self.detail,
			"raw_answer": self.raw_answer,
			"repairs": list(self.repairs),
		} | self._usage()

	def _usage(self) -> dict[str, object]:
		"""The tokens the provider reported, and that the reading was read again from an earlier call instead of being
		asked; each only where it is so, so that a reading recorded before is recorded as it was."""
		found: dict[str, object] = {}
		if self.tokens_in is not None:
			found["tokens_in"] = self.tokens_in
		if self.tokens_out is not None:
			found["tokens_out"] = self.tokens_out
		if self.reused:
			found["reused"] = True
		return found


@dataclass(frozen=True)
class ModelCall:
	"""The calls of a model step as they happened: the template and its version, the models (one, or the set of
	both, as `model`), the facts sent, the raw answer, whether the answer is valid, the duration in milliseconds, the
	question's kind, allowed answers and limits (`questions.Question.form`), and the facts a valid answer added. With
	one reading and one model, `raw_answer` and `duration_ms` are those of the one call; with several they are those of the
	first reading and the sum of all. `readings` keeps every reading that was asked, in order. The stored answer is
	authoritative: it is never asked again or read again."""

	template: str
	template_version: int
	model: str
	facts_sent: Mapping[str, object] = field(repr=False)
	raw_answer: str = field(repr=False)
	answer: ModelAnswer
	duration_ms: int
	question: Mapping[str, object] = field(default_factory=dict, repr=False)
	answer_facts: Mapping[str, object] = field(default_factory=dict, repr=False)
	readings: tuple[ReadingRecord, ...] = field(default=(), repr=False)
	then: ModelCall | None = field(default=None, repr=False)
	sent_before: tuple[ReadingRecord, ...] = field(default=(), repr=False)
	text_version: str = ""
	"""The version of a text the template sent that its own version does not count (`PromptTemplate.text_version`)."""
	"""The requests an evaluation of the same case sent a moment before and let go, which this call did not read again:
	they were sent and count, but nothing of the decision rests on them."""

	def __post_init__(self) -> None:
		if not is_name(self.template) or not _count(self.template_version, 1) or not _text(self.model):
			raise InvalidDecision("a model call names its template, the template's version and the model")
		if not isinstance(self.raw_answer, str) or not _count(self.duration_ms, 0):
			raise InvalidDecision(
				"a model call has its raw answer as text and a duration from 0 milliseconds"
			)
		object.__setattr__(self, "answer", ModelAnswer(self.answer))
		object.__setattr__(self, "facts_sent", _frozen("the facts sent", self.facts_sent))
		object.__setattr__(self, "question", _frozen("the question", self.question))
		object.__setattr__(self, "answer_facts", _frozen("the facts of the answer", self.answer_facts))
		if isinstance(self.readings, str | Mapping) or not isinstance(self.readings, list | tuple):
			raise InvalidDecision("the readings of a model call are a list of readings")
		readings = tuple(self.readings)
		if not all(isinstance(item, ReadingRecord) for item in readings):
			raise InvalidDecision("the readings of a model call are readings")
		object.__setattr__(self, "readings", readings)
		if not isinstance(self.text_version, str):
			raise InvalidDecision("the text version of a model call is text")
		sent = tuple(self.sent_before) if isinstance(self.sent_before, list | tuple) else None
		if sent is None or not all(isinstance(item, ReadingRecord) for item in sent):
			raise InvalidDecision("the requests sent before a model call are readings")
		object.__setattr__(self, "sent_before", sent)
		if self.then is not None and (not isinstance(self.then, ModelCall) or self.then.then is not None):
			raise InvalidDecision(
				"the follow-up of a model call is a model call without a follow-up of its own"
			)

	def content(self) -> dict[str, object]:
		"""The call as plain data, for the canonical form of a decision; the follow-up is there only when the call has
		one, so that the form of a call without one stays as it was."""
		found: dict[str, object] = {
			"template": self.template,
			"template_version": self.template_version,
			"model": self.model,
			"facts_sent": self.facts_sent,
			"raw_answer": self.raw_answer,
			"answer": str(self.answer),
			"duration_ms": self.duration_ms,
			"question": self.question,
			"answer_facts": self.answer_facts,
			"readings": [reading.content() for reading in self.readings],
		}
		if self.then is not None:
			found["then"] = self.then.content()
		if self.text_version:
			found["text_version"] = self.text_version
		if self.sent_before:
			found["sent_before"] = [reading.content() for reading in self.sent_before]
		return found


@dataclass(frozen=True)
class StoredCall:
	"""What an earlier decision of a case recorded of its model call, as far as a later evaluation may use it again:
	the template and its version, the facts it sent as canonical JSON, the readings it kept, and the setup it was asked
	with as canonical JSON ("" for a call without one, such as a template that takes none or a call made before there
	were setups)."""

	template: str
	template_version: int
	facts_sent: str
	readings: tuple[ReadingRecord, ...]
	setup: str = ""
	then: StoredCall | None = None

	@classmethod
	def of(cls, call: ModelCall) -> StoredCall:
		"""The stored form of a call that was just made, for an evaluation of the same case that follows at once."""
		setup = call.question.get("setup")
		kept = canonical_json(setup) if isinstance(setup, Mapping) else ""
		follow = cls.of(call.then) if call.then is not None else None
		return cls(
			call.template, call.template_version, canonical_json(call.facts_sent), call.readings, kept, follow
		)

	@classmethod
	def from_json(cls, text: object) -> StoredCall | None:
		"""The model call of a decision from its canonical JSON, or None when it has none or does not read as one. A
		decision of the form before readings has its one valid answer as a reading named `text`. The follow-up call,
		where there is one, is read the same way."""
		try:
			call = json.loads(text)["model_call"]  # type: ignore[arg-type]
			return None if call is None else cls._from_call(call)
		except ValueError, TypeError, KeyError, InvalidDecision:
			return None

	@classmethod
	def _from_call(cls, call: dict) -> StoredCall | None:
		try:
			facts_sent = call["facts_sent"]
			if not isinstance(facts_sent, dict):
				return None
			if "readings" in call:
				readings = tuple(_stored_reading(item) for item in call["readings"])
			elif call["answer"] == str(ModelAnswer.VALID):
				readings = (
					ReadingRecord(
						"text", call["model"], call["duration_ms"], call["answer"], call["raw_answer"]
					),
				)
			else:
				readings = ()
			stored = json.dumps(
				facts_sent, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
			)
			setup = call.get("question", {}).get("setup")
			kept = (
				""
				if not isinstance(setup, dict)
				else json.dumps(
					setup, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
				)
			)
			follow = call.get("then")
			return cls(
				call["template"],
				call["template_version"],
				stored,
				readings,
				kept,
				cls._from_call(follow) if isinstance(follow, dict) else None,
			)
		except ValueError, TypeError, KeyError, InvalidDecision:
			return None


def _stored_reading(item: Mapping[str, object]) -> ReadingRecord:
	return ReadingRecord(
		name=item["reading"],  # type: ignore[arg-type]
		model=item["model"],  # type: ignore[arg-type]
		duration_ms=item["duration_ms"],  # type: ignore[arg-type]
		answer=item["answer"],  # type: ignore[arg-type]
		raw_answer=item["raw_answer"],  # type: ignore[arg-type]
		reason=item["reason"],  # type: ignore[arg-type]
		detail=item["detail"],  # type: ignore[arg-type]
		repairs=item["repairs"],  # type: ignore[arg-type]
		tokens_in=item.get("tokens_in"),  # type: ignore[arg-type]
		tokens_out=item.get("tokens_out"),  # type: ignore[arg-type]
		reused=item.get("reused", False),  # type: ignore[arg-type]
	)


def _frozen(label: str, value: object) -> object:
	if not isinstance(value, Mapping):
		raise InvalidDecision(f"{label} are not a mapping")
	try:
		return freeze(value)
	except CanonicalError as error:
		raise InvalidDecision(f"{label} have no canonical form: {error}") from None


@dataclass(frozen=True)
class CrossCheck:
	"""The two rules of a case whose proposal was cross-checked: the deterministic rule whose proposal it was, with the
	reasons it left it with, and the cross-check rule that was asked, whether its answer confirmed the proposal, and
	the preview its action built from the answer, if it built one. The readings of the cross-check are the model
	call of the decision; the preview of the proposal is its preview."""

	proposal: RuleRef
	check: RuleRef
	confirmed: bool
	proposal_reasons: tuple[Reason, ...] = ()
	check_preview: Mapping[str, object] | None = field(default=None, repr=False)

	def __post_init__(self) -> None:
		if not isinstance(self.proposal, RuleRef) or not isinstance(self.check, RuleRef):
			raise InvalidDecision("a cross-check names the rule of the proposal and the rule that checked it")
		if not isinstance(self.confirmed, bool):
			raise InvalidDecision("a cross-check says whether it confirmed the proposal")
		reasons = self.proposal_reasons
		if not isinstance(reasons, tuple) or not all(isinstance(item, Reason) for item in reasons):
			raise InvalidDecision("the reasons of a proposal are a tuple of Reason")
		if self.check_preview is not None:
			object.__setattr__(
				self, "check_preview", _frozen("the preview of a cross-check", self.check_preview)
			)

	def content(self) -> dict[str, object]:
		return {
			"proposal": {
				"key": self.proposal.key,
				"version": self.proposal.version,
				"hash": self.proposal.hash,
			},
			"check": {"key": self.check.key, "version": self.check.version, "hash": self.check.hash},
			"confirmed": self.confirmed,
			"proposal_reasons": [
				{"code": item.code, "detail": item.detail} for item in self.proposal_reasons
			],
			"check_preview": self.check_preview,
		}


@dataclass(frozen=True, repr=False)
class Decision:
	subject: Subject
	generation: int
	outcome: Outcome
	mode: Mode
	execute: bool
	rules: tuple[RuleRef, ...]
	facts: Mapping[str, object]
	checks: tuple[CheckResult, ...]
	reasons: tuple[Reason, ...]
	preview: Mapping[str, object] | None = None
	model_call: ModelCall | None = None
	origin: Origin = Origin.RULE
	cross_check: CrossCheck | None = None

	def __post_init__(self) -> None:
		if not isinstance(self.subject, Subject) or not _count(self.generation, 1):
			raise InvalidDecision("a decision has a subject and a generation from 1 up")
		object.__setattr__(self, "outcome", Outcome(self.outcome))
		object.__setattr__(self, "mode", Mode(self.mode))
		if not isinstance(self.execute, bool) or (self.execute and self.outcome != Outcome.CERTAIN):
			raise InvalidDecision("only a certain decision may be executed")
		for label, items, kind in (
			("rules", self.rules, RuleRef),
			("checks", self.checks, CheckResult),
			("reasons", self.reasons, Reason),
		):
			if not isinstance(items, tuple) or not all(isinstance(item, kind) for item in items):
				raise InvalidDecision(f"the {label} of a decision are a tuple of {kind.__name__}")
		object.__setattr__(self, "facts", _frozen("the facts", self.facts))
		if self.preview is not None:
			object.__setattr__(self, "preview", _frozen("the preview", self.preview))
		if self.model_call is not None and not isinstance(self.model_call, ModelCall):
			raise InvalidDecision("the model call of a decision is not a model call")
		if self.cross_check is not None and not isinstance(self.cross_check, CrossCheck):
			raise InvalidDecision("the cross-check of a decision is not a cross-check")
		object.__setattr__(self, "origin", Origin(self.origin))
		if self.origin == Origin.PERSON and (
			self.outcome != Outcome.NONE
			or self.mode != Mode.OFF
			or self.rules
			or self.checks
			or self.model_call is not None
			or self.cross_check is not None
			or self.preview is None
			or not self.reasons
			or self.reasons[0].code != BY_HAND
		):
			raise InvalidDecision(
				"a decision by hand rests on no rule, check or model, holds what the person did and starts with "
				f"the reason {BY_HAND}"
			)

	@classmethod
	def from_verdict(
		cls,
		subject: Subject,
		generation: int,
		verdict: Verdict,
		*,
		facts: Mapping[str, object],
		checks: tuple[CheckResult, ...] = (),
		preview: Mapping[str, object] | None = None,
		model_call: ModelCall | None = None,
		cross_check: CrossCheck | None = None,
	) -> Decision:
		"""The decision that records a verdict with what the verdict rests on."""
		return cls(
			subject=subject,
			generation=generation,
			outcome=verdict.outcome,
			mode=verdict.mode,
			execute=verdict.execute,
			rules=verdict.rules,
			facts=facts,
			checks=tuple(checks),
			reasons=verdict.reasons,
			preview=preview,
			model_call=model_call,
			cross_check=cross_check,
		)

	@classmethod
	def by_hand(
		cls,
		subject: Subject,
		generation: int,
		*,
		facts: Mapping[str, object],
		preview: Mapping[str, object],
		reasons: tuple[Reason, ...] = (),
	) -> Decision:
		"""The decision that records what a person did by hand with a document: the facts of the document, and as
		its preview what the person did and was shown; further reasons follow the one of the origin."""
		return cls(
			subject=subject,
			generation=generation,
			outcome=Outcome.NONE,
			mode=Mode.OFF,
			execute=False,
			rules=(),
			facts=facts,
			checks=(),
			reasons=(Reason(BY_HAND), *reasons),
			preview=preview,
			origin=Origin.PERSON,
		)

	@property
	def duplicate_key(self) -> str:
		"""Unique per subject and generation of the evaluation: `<document type>:<name>:<generation>`."""
		return f"{self.subject.key}:{self.generation}"

	def content(self) -> dict[str, object]:
		"""The decision as plain data, for its canonical form."""
		call = self.model_call
		origin = {"origin": str(self.origin)} if self.origin == Origin.PERSON else {}
		crossed = {} if self.cross_check is None else {"cross_check": self.cross_check.content()}
		return (
			origin
			| crossed
			| {
				"format": DECISION_FORMAT,
				"subject": {"document_type": self.subject.document_type, "name": self.subject.name},
				"generation": self.generation,
				"outcome": str(self.outcome),
				"mode": str(self.mode),
				"execute": self.execute,
				"rules": [{"key": ref.key, "version": ref.version, "hash": ref.hash} for ref in self.rules],
				"facts": self.facts,
				"checks": [
					{
						"check": item.check,
						"passed": item.passed,
						"code": item.reason.code,
						"detail": item.reason.detail,
					}
					for item in self.checks
				],
				"reasons": [{"code": item.code, "detail": item.detail} for item in self.reasons],
				"preview": self.preview,
				"model_call": None if call is None else call.content(),
			}
		)

	def canonical_json(self) -> str:
		"""The canonical JSON of the decision, as it is stored."""
		return canonical_json(self.content())

	def digest(self) -> str:
		"""The SHA-256 of the canonical JSON."""
		return digest(self.content())

	def log_fields(self) -> dict[str, str]:
		"""What may be logged of a decision: ids and classes, never facts, previews, details or answers."""
		fields = {
			"decision": self.duplicate_key,
			"outcome": str(self.outcome),
			"mode": str(self.mode),
			"execute": "yes" if self.execute else "no",
			"rules": ",".join(f"{ref.key}@{ref.version}" for ref in self.rules),
			"checks": ",".join(
				f"{item.check}={'passed' if item.passed else 'failed'}" for item in self.checks
			),
			"reasons": ",".join(item.code for item in self.reasons),
		}
		if self.origin == Origin.PERSON:
			fields["origin"] = str(self.origin)
		if self.model_call is not None:
			fields["model_step"] = f"{self.model_call.template}@{self.model_call.template_version}"
			fields["model_answer"] = str(self.model_call.answer)
		if self.cross_check is not None:
			fields["cross_check"] = "confirmed" if self.cross_check.confirmed else "not_confirmed"
		return fields

	def __repr__(self) -> str:
		return "Decision(" + ", ".join(f"{key}={value!r}" for key, value in self.log_fields().items()) + ")"
