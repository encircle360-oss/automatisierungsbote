"""The evaluation of one case: from a document and the released rules of its company to the decision that records it.

1. Facts: every fact provider of the triggers that apply is asked once. A provider that raises, answers with
   something that is no mapping, or gives a value without a canonical form fails as a whole: its facts are unknown,
   and the decision names it with the reason `fact_provider_failed`.
2. Rules: each released rule that is not off is evaluated on the facts with its compiled conditions. A rule that
   cannot be read, does not fit the hash it was released with, or no longer fits the registry is invalid: it is
   taken as one that could match (unknown), named with `rule_invalid`, and nothing is executed beside it.
3. Preview and checks: for exactly one matching rule its action builds the preview from the rule's parameters and,
   under `rule`, the key, version and company of the rule it runs for (`with_rule`), and the checks of the action
   and those the rule adds run on the facts and the preview. A check that raises or answers with something else
   than its own check result has failed (`check_error`); a preview that cannot be built fails the check
   `engine.preview` and leaves no preview.
4. Model step: no model adapter exists yet, so a rule with a model step gets no answer and is at most a proposal.
5. Verdict and decision: the core's `derive_outcome` decides, and `Decision.from_verdict` records it.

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
from automatisierungsbote.core.registry import Registry, Trigger
from automatisierungsbote.core.results import CheckResult, Comparison, Reason
from automatisierungsbote.core.rules import InvalidRule, Rule, RuleRef, rule_hash, validate_rule

ENGINE_EVENTS = ("on_submit",)
"""The document events the engine is hooked to; a trigger on another event never fires."""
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


@dataclass(frozen=True)
class Case:
	"""One evaluation: the document, its subject and generation, the triggers that apply to it, the master switch of
	its company, and the model of the company for the record of a model step."""

	subject: Subject
	generation: int
	triggers: tuple[Trigger, ...]
	document: object
	automatic_allowed: bool
	model: str = ""
	company: str = ""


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


def with_rule(parameters: Mapping[str, object], ref: RuleRef, company: str) -> Mapping[str, object]:
	"""The parameters an action is built with: those of the rule, and under `rule` the key, version and company of
	the rule it runs for, read-only."""
	rule = {"key": ref.key, "version": ref.version, "company": company}
	return freeze({**parameters, "rule": rule})  # type: ignore[return-value]


def _preview_and_checks(
	registry: Registry, released: ReleasedRule, facts: Mapping[str, object], guard: Guard, company: str
) -> tuple[Mapping[str, object] | None, tuple[CheckResult, ...]]:
	rule: Rule = released.rule  # type: ignore[assignment]
	action = registry.action(rule.action)
	parameters = with_rule(rule.parameters, released.ref, company)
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


def evaluate_case(
	case: Case, registry: Registry, rules: Sequence[ReleasedRule], guard: Guard = isolated
) -> Evaluated:
	"""The decision of one case; it never raises for anything a pack does or a stored rule holds."""
	collected = collect_facts(registry, case.triggers, case.document, guard)
	reasons = [Reason("fact_provider_failed", name) for name in collected.failed]
	names = {trigger.name for trigger in case.triggers}
	evaluations: list[RuleEvaluation] = []
	matching: list[tuple[ReleasedRule, int]] = []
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
		if result.truth == Truth.TRUE:
			matching.append((released, len(evaluations)))
		evaluations.append(
			RuleEvaluation(
				released.ref,
				RuleState.RELEASED,
				released.mode,
				result.truth,
				result.unknown | collected.unknown,
			)
		)
	single = matching[0][0] if len(matching) == 1 else None
	preview, checks, model_call = None, (), None
	if single is not None:
		index = matching[0][1]
		preview, checks = _preview_and_checks(registry, single, collected.facts, guard, case.company)
		step = single.rule.model_step  # type: ignore[union-attr]
		evaluations[index] = replace(
			evaluations[index],
			checks=checks,
			model_step=step is not None,
			model_answer=None if step is None else ModelAnswer.NO_ANSWER,
		)
		if step is not None:
			reasons.append(Reason("model_adapter_missing", step.template))
			model_call = ModelCall(
				template=step.template,
				template_version=step.template_version,
				model=case.model or "none",
				facts_sent={},
				raw_answer="",
				answer=ModelAnswer.NO_ANSWER,
				duration_ms=0,
			)
	verdict = derive_outcome(evaluations, automatic_allowed=case.automatic_allowed)
	verdict = replace(verdict, reasons=verdict.reasons + tuple(reasons))
	decision = Decision.from_verdict(
		case.subject,
		case.generation,
		verdict,
		facts=collected.facts,
		checks=checks,
		preview=preview,
		model_call=model_call,
	)
	if decision.execute and invalid:
		decision = withheld(decision)
	if not decision.execute:
		return Evaluated(decision)
	return Evaluated(decision, single.rule.action, decision.preview)  # type: ignore[union-attr]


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
