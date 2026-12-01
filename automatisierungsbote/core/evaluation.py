"""The evaluation of one case: from a document and the released rules of its company to the decision that records it.

1. Facts: every fact provider of the triggers that apply is asked once. A provider that raises, answers with
   something that is no mapping, or gives a value without a canonical form fails as a whole: its facts are unknown,
   and the decision names it with the reason `fact_provider_failed`.
2. Rules: each released rule that is not off is evaluated on the facts with its compiled conditions. A rule that
   cannot be read, does not fit the hash it was released with, or no longer fits the registry is invalid: it is
   taken as one that could match (unknown), named with `rule_invalid`, and nothing is executed beside it. Whether
   unknown conditions are supported by what is known goes to the outcome with them; a rule with a model step that
   waits only for its answer counts as supported, and so does a rule that lacks a fact because its provider failed,
   so that the failure reaches a person.
3. Fallback: a rule whose action is a fallback (`Action.fallback`) yields to every rule with another action that
   matches or could match, a rule that is invalid included: it takes no part then, and the decision names it with
   `fallback_yields`. Only when no such rule takes part do the fallback rules take part, as any rules do; two that
   match are several rules that match, and one that matches is at best a proposal (`outcome.py`). A fallback rule
   that does not match, or could match only on facts that nothing known supports, yields nothing and is not named.
   A fallback whose action declines its preview (`Action.declines`) has nothing to propose: the case is decided as
   if the rule had not matched, without its preview and checks, and the decision names it with `fallback_declined`
   followed by the reason of the action. A test that fails or answers with anything but a reason declines nothing.
4. Model step: a rule with a model step yields to a rule without one that matches; it takes no part then, and the
   decision names it with `model_step_yields`. For exactly one matching rule with a model step, or for exactly one
   whose conditions are unknown only because they test the facts its answer adds, the model is asked once
   through the adapter of the case (`Case.ask`), never for a rule that does not match, and not at all when the
   company does not allow model steps. The question sends only the facts the template names, or what its
   redaction makes of them, and is not asked while a fact the template requires is unknown or empty. A valid
   answer adds its facts; the conditions of a rule that tests them are evaluated again with them. No valid answer
   leaves the case at most a proposal, with the reason. The call is recorded as it happened (`ModelCall`).
5. Preview and checks: for exactly one matching rule its action builds the preview from the rule's parameters and,
   under `rule`, the key, version and company of the rule it runs for and, for a model step, the name of its answer
   (`with_rule`), and the checks of the action and those the rule adds run on the facts and the preview. A check
   that raises or answers with something else than its own check result has failed (`check_error`); a preview that
   cannot be built fails the check `engine.preview` and leaves no preview.
6. Verdict and decision: the core's `derive_outcome` decides, with the names of the checks the registry declares as
   only deciding whether a person confirms, and `Decision.from_verdict` records it, with the facts the answer added
   among the facts.

Every call into a pack runs through a guard. Without a site the guard is `isolated`; the engine of the site passes
one that runs the call in a savepoint of its own. The guard raises `StepFailed`, which names the step and the
class of the error and nothing else, because an error message can carry facts.

A failure of a provider makes its facts unknown for every rule, also for one that does not read them: the action and
the checks may read any fact of the trigger, so a matching rule is then at most a proposal."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial

from automatisierungsbote.core.canonical import freeze
from automatisierungsbote.core.conditions import CompiledConditions, Truth
from automatisierungsbote.core.decision import Decision, ModelCall, Subject
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.names import is_name
from automatisierungsbote.core.outcome import ModelAnswer, Outcome, RuleEvaluation, derive_outcome
from automatisierungsbote.core.questions import (
	Choice,
	Classification,
	Question,
	RawAnswer,
	allowed_values,
	images_of,
	read_answer,
)
from automatisierungsbote.core.registry import PromptTemplate, Registry, Trigger
from automatisierungsbote.core.results import CheckResult, Comparison, Reason
from automatisierungsbote.core.rules import (
	InvalidRule,
	ModelStep,
	Rule,
	RuleRef,
	answer_facts,
	rule_hash,
	validate_rule,
)

ENGINE_EVENTS = ("on_submit", "after_insert")
"""The document events the engine is hooked to; a trigger on another event never fires. `after_insert` is for
documents that are never submitted."""
PREVIEW_CHECK = "engine.preview"
"""The check that fails when the action of the one matching rule builds no usable preview."""
FAILURE_CODES = frozenset({"fact_provider_failed", "rule_invalid", "execution_failed"})
"""The reason codes of a decision that mark something that went wrong, rather than something the rules decided."""
LOG_FIELDS = (
	"subject",
	"generation",
	"company",
	"trigger",
	"step",
	"record",
	"decision",
	"outcome",
	"mode",
	"execute",
	"rules",
	"checks",
	"reasons",
	"model_step",
	"model_answer",
	"model",
	"duration_ms",
	"max_tokens",
	"timeout_seconds",
	"agreement",
	"reason",
	"count",
	"error",
)
"""The fields a line of the engine's log may hold, in this order: ids, classes, codes and counts, never values."""


class StepFailed(Exception):
	"""A call into a pack failed: the step it was in and the class of the error, without its message."""

	def __init__(self, step: str, error: str) -> None:
		super().__init__(f"{step}: {error}")
		self.step = step
		self.error = error


type Guard = Callable[[str, Callable[[], object]], object]


def isolated(step: str, call: Callable[[], object]) -> object:
	"""The guard without a database: the result of the call, or `StepFailed` for any error it raises."""
	try:
		return call()
	except Exception as error:
		raise StepFailed(step, type(error).__name__) from None


@dataclass(frozen=True)
class ReleasedRule:
	"""A released rule version of the company as the site stores it: the key, version and hash it was released
	with, its mode, and the rule read from its fields, or None when they no longer read as a rule."""

	ref: RuleRef
	mode: Mode
	rule: Rule | None = None


type Ask = Callable[[Question], RawAnswer]
"""The model adapter as the evaluation sees it: a question in, the raw answer out; it never raises."""


@dataclass(frozen=True)
class Case:
	"""One evaluation: the document, its subject and generation, the triggers that apply to it, the master switch of
	its company, the model of the company for the record of a model step that asks nothing, the adapter that asks
	the model, and whether the company allows model steps."""

	subject: Subject
	generation: int
	triggers: tuple[Trigger, ...]
	document: object
	automatic_allowed: bool
	model: str = ""
	company: str = ""
	ask: Ask | None = None
	model_steps_allowed: bool = False


@dataclass(frozen=True)
class Collected:
	"""The facts of a case, read-only; the keys of the facts that are unknown because their provider failed; and the
	names of the providers that failed."""

	facts: Mapping[str, object]
	unknown: frozenset[str]
	failed: tuple[str, ...]


@dataclass(frozen=True)
class Evaluated:
	"""The decision of a case and, when it is to be executed, the action and the preview to execute."""

	decision: Decision
	action: str | None = None
	preview: Mapping[str, object] | None = None


def _attempt(guard: Guard, step: str, call: Callable[[], object]) -> tuple[bool, object]:
	try:
		return True, guard(step, call)
	except StepFailed:
		return False, None


def collect_facts(
	registry: Registry, triggers: Iterable[Trigger], document: object, guard: Guard = isolated
) -> Collected:
	"""The facts of every fact provider of the triggers, each provider asked once, in the order of their names."""
	providers = {
		provider.name: provider
		for trigger in triggers
		for provider in registry.fact_providers_for(trigger.name)
	}
	facts: dict[str, object] = {}
	unknown: set[str] = set()
	failed: list[str] = []
	for name in sorted(providers):
		provider = providers[name]
		declared = {fact.key for fact in provider.facts}
		ok, provided = _attempt(guard, "facts", partial(provider.provide, document))
		chosen = None
		if ok and isinstance(provided, Mapping):
			try:
				chosen = {key: value for key, value in provided.items() if key in declared}
				freeze(chosen)
			except Exception:
				chosen = None
		if chosen is None:
			failed.append(name)
			unknown |= declared
			continue
		facts.update(chosen)
	return Collected(freeze(facts), frozenset(unknown), tuple(failed))  # type: ignore[arg-type]


def _compiled(released: ReleasedRule, registry: Registry, triggers: set[str]) -> CompiledConditions | None:
	"""The compiled conditions of a released rule, or None when it is invalid now."""
	rule, ref = released.rule, released.ref
	if rule is None or (rule.key, rule.version) != (ref.key, ref.version) or rule.trigger not in triggers:
		return None
	if rule_hash(rule) != ref.hash:
		return None
	try:
		return validate_rule(rule, registry)
	except InvalidRule:
		return None


def with_rule(
	parameters: Mapping[str, object], ref: RuleRef, company: str, answer_as: str | None = None
) -> Mapping[str, object]:
	"""The parameters an action is built with: those of the rule, and under `rule` the key, version and company of
	the rule it runs for and, for a rule with a model step, the name its answer takes (`answer_as`), read-only."""
	rule: dict[str, object] = {"key": ref.key, "version": ref.version, "company": company}
	if answer_as is not None:
		rule["answer_as"] = answer_as
	return freeze({**parameters, "rule": rule})  # type: ignore[return-value]


def _preview_and_checks(
	registry: Registry, released: ReleasedRule, facts: Mapping[str, object], guard: Guard, company: str
) -> tuple[Mapping[str, object] | None, tuple[CheckResult, ...]]:
	rule: Rule = released.rule  # type: ignore[assignment]
	action = registry.action(rule.action)
	step = rule.model_step
	parameters = with_rule(rule.parameters, released.ref, company, step.answer_as if step else None)
	ok, built = _attempt(guard, "preview", partial(action.build, facts, parameters))
	preview = None
	if ok and isinstance(built, Mapping):
		try:
			preview = freeze(built)
		except Exception:
			preview = None
	if preview is None:
		return None, (CheckResult(PREVIEW_CHECK, False, Reason("preview_failed")),)
	names = sorted(set(rule.checks) | {check.name for check in registry.checks_for(rule.action)})
	results = []
	for name in names:
		check = registry.check(name)
		ok, result = _attempt(guard, "check", partial(check.evaluate, facts, preview))
		if not ok or not isinstance(result, CheckResult) or result.check != name:
			result = CheckResult(name, False, Reason("check_error"))
		results.append(result)
	return preview, tuple(results)  # type: ignore[return-value]


def _declined(
	registry: Registry, name: str, preview: Mapping[str, object] | None, guard: Guard
) -> Reason | None:
	"""The reason a fallback action has nothing to propose for its preview, or None."""
	test = registry.action(name).declines
	if test is None or preview is None:
		return None
	ok, found = _attempt(guard, "decline", partial(test, preview))
	return found if ok and isinstance(found, Reason) else None


@dataclass(frozen=True)
class _Asked:
	"""What a model step gave: the facts a valid answer adds, the call as it happened, and why there is no answer."""

	facts: Mapping[str, object]
	call: ModelCall
	reason: Reason | None = None


def _question(
	template: PromptTemplate, facts: Mapping[str, object], parameters: Mapping[str, object], guard: Guard
) -> Question | Reason:
	"""The question of a template on the facts of a case, or the reason it cannot be asked."""
	answer = template.answer
	allowed: tuple[str, ...] | None = ()
	fields = ()
	if isinstance(answer, Classification):
		allowed = answer.labels
	elif isinstance(answer, Choice):
		source = facts.get(answer.fact) if answer.fact else parameters.get(answer.parameter)  # type: ignore[arg-type]
		allowed = allowed_values(source)
		if allowed is None:
			return Reason("model_choices_unknown", answer.fact or answer.parameter or "")
	else:
		fields = answer.fields  # type: ignore[union-attr]
	sent: object = freeze({key: facts[key] for key in template.facts if key in facts})
	if template.redact is not None:
		ok, sent = _attempt(guard, "prompt", partial(template.redact, sent))
		try:
			sent = freeze(dict(sent))  # type: ignore[call-overload]
		except Exception:
			ok = False
		if not ok:
			return Reason("model_prompt_failed", "redact")
	ok, prompt = _attempt(guard, "prompt", partial(template.render, sent))
	if not ok or not isinstance(prompt, str) or not prompt.strip():
		return Reason("model_prompt_failed", "render")
	images = images_of(template.images, sent)  # type: ignore[arg-type]
	if images is None:
		return Reason("model_prompt_failed", "images")
	return Question(
		template=template.name,
		template_version=template.version,
		kind=answer.kind,  # type: ignore[union-attr]
		facts_sent=sent,  # type: ignore[arg-type]
		prompt=prompt,
		allowed=allowed,
		fields=fields,
		max_tokens=template.max_tokens,
		timeout_seconds=template.timeout_seconds,
		evidence=answer.evidence if isinstance(answer, Choice) else None,
		images=images,
	)


def _model_step(
	case: Case, registry: Registry, rule: Rule, facts: Mapping[str, object], guard: Guard
) -> _Asked:
	"""Asks the model of the case the question of the rule's model step once, and reads the answer strictly."""
	step: ModelStep = rule.model_step  # type: ignore[assignment]
	template = registry.prompt_template(step.template)

	def unanswered(reason: Reason, question: Question | None = None, raw: RawAnswer | None = None) -> _Asked:
		call = ModelCall(
			template=step.template,
			template_version=step.template_version,
			model=raw.model if raw else case.model or "none",
			facts_sent=question.facts_sent if question else {},
			raw_answer=raw.text if raw else "",
			answer=ModelAnswer.NO_ANSWER,
			duration_ms=raw.duration_ms if raw else 0,
			question=question.form() if question else {},
		)
		return _Asked({}, call, reason)

	if case.ask is None:
		return unanswered(Reason("model_adapter_missing", step.template))
	if not case.model_steps_allowed:
		return unanswered(Reason("model_steps_not_allowed"))
	missing = [key for key in template.required if facts.get(key) is None]
	if missing:
		return unanswered(Reason("model_facts_missing", ", ".join(missing)))
	question = _question(template, facts, rule.parameters, guard)
	if isinstance(question, Reason):
		return unanswered(question)
	ok, raw = _attempt(guard, "model", partial(case.ask, question))
	if not ok or not isinstance(raw, RawAnswer):
		return unanswered(Reason("model_call_failed"), question)
	if raw.failure:
		return unanswered(Reason(raw.failure), question, raw)
	reading = read_answer(question, raw.text, step.answer_as)
	if not reading.valid:
		return unanswered(Reason("model_answer_invalid", reading.problem), question, raw)
	call = ModelCall(
		template=step.template,
		template_version=step.template_version,
		model=raw.model,
		facts_sent=question.facts_sent,
		raw_answer=raw.text,
		answer=ModelAnswer.VALID,
		duration_ms=raw.duration_ms,
		question=question.form(),
		answer_facts=reading.facts,  # type: ignore[arg-type]
	)
	return _Asked(reading.facts, call)  # type: ignore[arg-type]


type _Candidate = tuple[ReleasedRule, int, CompiledConditions]


def _takes_part(evaluation: RuleEvaluation) -> bool:
	"""Whether a rule takes part in the outcome of a case: it matches, or it could match."""
	return evaluation.match == Truth.TRUE or (evaluation.match == Truth.UNKNOWN and evaluation.supported)


def evaluate_case(
	case: Case, registry: Registry, rules: Sequence[ReleasedRule], guard: Guard = isolated
) -> Evaluated:
	"""The decision of one case; it never raises for anything a pack, a stored rule or the model adapter does."""
	collected = collect_facts(registry, case.triggers, case.document, guard)
	reasons = [Reason("fact_provider_failed", name) for name in collected.failed]
	names = {trigger.name for trigger in case.triggers}
	evaluations: list[RuleEvaluation] = []
	matching: list[_Candidate] = []
	pending: list[_Candidate] = []
	invalid = False
	for released in sorted(rules, key=lambda item: (item.ref.key, item.ref.version)):
		if released.mode == Mode.OFF:
			continue
		compiled = _compiled(released, registry, names)
		if compiled is None:
			invalid = True
			reasons.append(Reason("rule_invalid", f"{released.ref.key} v{released.ref.version}"))
			evaluations.append(
				RuleEvaluation(
					released.ref, RuleState.RELEASED, released.mode, Truth.UNKNOWN, collected.unknown
				)
			)
			continue
		result = compiled.evaluate(collected.facts)
		rule: Rule = released.rule  # type: ignore[assignment]
		fallback = registry.action(rule.action).fallback
		if result.truth == Truth.TRUE:
			matching.append((released, len(evaluations), compiled))
		waits = (
			result.truth == Truth.UNKNOWN
			and rule.model_step is not None
			and result.unknown <= answer_facts(rule.model_step, registry, rule.trigger).keys()
		)
		if waits:
			pending.append((released, len(evaluations), compiled))
		evaluations.append(
			RuleEvaluation(
				released.ref,
				RuleState.RELEASED,
				released.mode,
				result.truth,
				result.unknown | collected.unknown,
				supported=result.supported or waits or bool(result.unknown & collected.unknown),
				fallback=fallback,
			)
		)
	yielded: set[int] = set()
	if any(_takes_part(item) for item in evaluations if not item.fallback):
		for index, item in enumerate(evaluations):
			if item.fallback and _takes_part(item):
				yielded.add(index)
				reasons.append(Reason("fallback_yields", f"{item.rule.key} v{item.rule.version}"))
		matching = [item for item in matching if item[1] not in yielded]
		pending = [item for item in pending if item[1] not in yielded]
	deterministic = [item for item in matching if item[0].rule.model_step is None]  # type: ignore[union-attr]
	if deterministic:
		for released, index, _compiled_conditions in sorted(
			(item for item in matching + pending if item not in deterministic), key=lambda item: item[1]
		):
			yielded.add(index)
			reasons.append(Reason("model_step_yields", f"{released.ref.key} v{released.ref.version}"))
		matching, pending = deterministic, []
	single = matching[0] if len(matching) == 1 else pending[0] if not matching and len(pending) == 1 else None
	facts: Mapping[str, object] = collected.facts
	preview, checks, model_call = None, (), None
	if single is not None:
		released, index, compiled = single
		evaluation = evaluations[index]
		rule = released.rule  # type: ignore[assignment]
		if rule.model_step is not None:
			asked = _model_step(case, registry, rule, collected.facts, guard)
			model_call = asked.call
			if asked.reason is not None:
				reasons.append(asked.reason)
			facts = freeze({**collected.facts, **asked.facts})  # type: ignore[assignment]
			if evaluation.match != Truth.TRUE:
				again = compiled.evaluate(facts)
				evaluation = replace(
					evaluation, match=again.truth, unknown_facts=again.unknown | collected.unknown
				)
			evaluation = replace(evaluation, model_step=True, model_answer=asked.call.answer)
		if evaluation.match == Truth.TRUE:
			preview, checks = _preview_and_checks(registry, released, facts, guard, case.company)
			evaluation = replace(
				evaluation, checks=checks, confirmation_checks=registry.confirmation_checks()
			)
			declined = _declined(registry, rule.action, preview, guard) if evaluation.fallback else None
			if declined is not None:
				yielded.add(index)
				reasons += [
					Reason("fallback_declined", f"{released.ref.key} v{released.ref.version}"),
					declined,
				]
				preview, checks = None, ()
		evaluations[index] = evaluation
	verdict = derive_outcome(
		[item for index, item in enumerate(evaluations) if index not in yielded],
		automatic_allowed=case.automatic_allowed,
	)
	verdict = replace(verdict, reasons=verdict.reasons + tuple(reasons))
	decision = Decision.from_verdict(
		case.subject,
		case.generation,
		verdict,
		facts=facts,
		checks=checks,
		preview=preview,
		model_call=model_call,
	)
	if decision.execute and invalid:
		decision = withheld(decision)
	if not decision.execute:
		return Evaluated(decision)
	return Evaluated(decision, single[0].rule.action, decision.preview)  # type: ignore[index, union-attr]


def withheld(decision: Decision, *reasons: Reason) -> Decision:
	"""A decision that was to be executed, as a proposal for a person instead, with the reasons why; everything else
	of it stays, so that the person can still confirm it."""
	kept = tuple(reason for reason in decision.reasons if reason.code != "certain")
	return replace(
		decision, outcome=Outcome.PROPOSAL, mode=Mode.PROPOSAL, execute=False, reasons=kept + tuple(reasons)
	)


def compare_shadow(
	registry: Registry, trigger: str, document: object, preview: Mapping[str, object], guard: Guard = isolated
) -> Comparison | None:
	"""What the comparer of the trigger says about a subject and the preview of its shadow decision, or None when the
	trigger has no comparer; raises `StepFailed` when the comparer fails or answers with no comparison."""
	comparer = registry.comparer_for(trigger)
	if comparer is None:
		return None
	result = guard("comparison", partial(comparer.compare, document, preview))
	if not isinstance(result, Comparison):
		raise StepFailed("comparison", type(result).__name__)
	return result


def _log_value(value: object) -> str:
	text = " ".join(str(value).split())
	if text and not any(character in text for character in ' "=\\'):
		return text
	return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def log_line(event: str, **fields: object) -> str:
	"""One line of the engine's log: the event and the fields of `LOG_FIELDS` that are given, in that order, each
	value on one line. A field outside `LOG_FIELDS` is refused, so that no fact, amount or text slips in."""
	if not is_name(event):
		raise ValueError(f"the event {event!r} is not a plain name")
	unknown = sorted(set(fields) - set(LOG_FIELDS))
	if unknown:
		raise ValueError(f"the log takes no field {', '.join(unknown)}")
	parts = [f"event={event}"] + [
		f"{key}={_log_value(fields[key])}" for key in LOG_FIELDS if fields.get(key) is not None
	]
	return "automatisierungsbote " + " ".join(parts)
