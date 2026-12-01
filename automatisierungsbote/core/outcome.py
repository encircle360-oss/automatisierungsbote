"""The outcome of an evaluation: which class a case gets, in which mode, and whether anything is done.

The classes, from strongest to weakest:

- certain: exactly one released rule matches on known facts, every check passed, and a model step, if the rule has
  one, gave a valid answer. Only a certain case may be executed, and only in the mode `automatic`.
- proposal: a rule matched, but something keeps it from being certain (a check failed, a fact it read is unknown,
  the model gave no valid answer, several rules match), or its mode or the master switch caps it.
- candidate: no rule matches on known facts, but a rule could match: its conditions are unknown and supported by
  what is known (`conditions.Evaluation.supported`), it waits for the answer of its model step, or it lacks a fact
  of a provider that failed (`evaluation.py`). Never executed.
- none: no rule matches, and none is a candidate.

A rule whose conditions are unknown and not supported is no candidate: nothing it tests is known to hold more than
it is missing, so the case is not worth a look for that rule. When no rule matches, the verdict names each such rule
with the facts it lacked (`rule_not_evaluated`); beside a rule that matches it is not named, as no rule that could
match is.

Only rules that are released and not off take part. The effective mode is the mode of the matching rule, capped at
`proposal` by the master switch of the company (when it does not allow automatic execution) and always capped at
`proposal` for a case that is not certain. In `shadow` the class is the one the rule reaches on its own, without
the caps of automatic execution: the master switch, and the checks that only decide whether a person confirms
(`confirmation_checks`), which the verdict names instead (`confirmation_needed`). So shadow decisions measure
whether the rule proposes the right result; nothing in `shadow` is executed or shown as a proposal.

A rule whose action is a fallback (`RuleEvaluation.fallback`) is at best a proposal, in every mode: where it would
be certain, it is a proposal with the reason `fallback_proposal_only`, in `shadow` as well, so that it never counts
as certain anywhere. In the mode `proposal` it reads as any rule in that mode. That it yields to every other rule
that matches or could match is decided before the outcome (`evaluation.py`).

A proposal of a deterministic rule that a cross-check confirms (`confirmed_by`) is judged again as if the cross-check
rule had given the mode: the mode of the deterministic rule and the cap that its action is a fallback no longer
apply, every check, every unknown fact and the master switch still do."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum

from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import RuleRef


class Outcome(StrEnum):
	CERTAIN = "certain"
	PROPOSAL = "proposal"
	CANDIDATE = "candidate"
	NONE = "none"


class ModelAnswer(StrEnum):
	"""What a model step gave: an answer inside the allowed set or structure, or none that can be used."""

	VALID = "valid"
	NO_ANSWER = "no_answer"


@dataclass(frozen=True)
class RuleEvaluation:
	"""What the engine learned about one rule for one case: its state and mode, whether its conditions matched,
	which facts it read were unknown, whether unknown conditions are supported by what is known, the results of its
	checks with the names of those that only decide whether a person confirms, and the answer of its model step if
	it has one, whether its action is a fallback and whether its model step is a cross-check. Without being told otherwise, unknown conditions count as
	supported."""

	rule: RuleRef
	state: RuleState
	mode: Mode
	match: Truth
	unknown_facts: frozenset[str] = frozenset()
	checks: tuple[CheckResult, ...] = ()
	model_step: bool = False
	model_answer: ModelAnswer | None = None
	supported: bool = True
	confirmation_checks: frozenset[str] = frozenset()
	fallback: bool = False
	cross_check: bool = False

	def __post_init__(self) -> None:
		object.__setattr__(self, "state", RuleState(self.state))
		object.__setattr__(self, "mode", Mode(self.mode))
		object.__setattr__(self, "match", Truth(self.match))
		object.__setattr__(self, "unknown_facts", frozenset(self.unknown_facts))
		object.__setattr__(self, "checks", tuple(self.checks))
		object.__setattr__(self, "confirmation_checks", frozenset(self.confirmation_checks))
		if self.model_answer is not None:
			object.__setattr__(self, "model_answer", ModelAnswer(self.model_answer))


@dataclass(frozen=True)
class Proposed:
	"""What the deterministic rules left for a case as a proposal: the rule, the action of the rule, the preview its
	action built and the reasons the verdict gave. It is what a fact provider is given for the question of a
	cross-check (`FactProvider.with_proposal`)."""

	rule: RuleRef
	action: str
	preview: Mapping[str, object]
	reasons: tuple[Reason, ...] = ()


def confirmed_by(evaluation: RuleEvaluation, mode: Mode) -> RuleEvaluation:
	"""The evaluation of the rule of a proposal that a cross-check in `mode` confirmed: the same, in that mode and
	without the cap of a fallback."""
	return replace(evaluation, mode=mode, fallback=False)


@dataclass(frozen=True)
class Verdict:
	"""The outcome class, the effective mode, whether to execute, the rules it rests on and why."""

	outcome: Outcome
	mode: Mode
	execute: bool
	rules: tuple[RuleRef, ...] = ()
	reasons: tuple[Reason, ...] = field(default=())


def _capped(mode: Mode) -> Mode:
	return mode if mode.rank <= Mode.PROPOSAL.rank else Mode.PROPOSAL


def _highest(evaluations: list[RuleEvaluation]) -> Mode:
	return max((evaluation.mode for evaluation in evaluations), key=lambda mode: mode.rank)


def _refs(evaluations: list[RuleEvaluation]) -> tuple[RuleRef, ...]:
	return tuple(
		sorted((evaluation.rule for evaluation in evaluations), key=lambda ref: (ref.key, ref.version))
	)


def derive_outcome(evaluations: Iterable[RuleEvaluation], *, automatic_allowed: bool) -> Verdict:
	"""The verdict for one case from the evaluations of its rules and the master switch of the company."""
	active = [item for item in evaluations if item.state == RuleState.RELEASED and item.mode != Mode.OFF]
	unevaluated = tuple(
		Reason(
			"rule_not_evaluated",
			f"{item.rule.key} v{item.rule.version}: {', '.join(sorted(item.unknown_facts))}",
		)
		for item in sorted(active, key=lambda item: (item.rule.key, item.rule.version))
		if item.match == Truth.UNKNOWN and not item.supported
	)
	verdict = _verdict(active, automatic_allowed=automatic_allowed)
	if verdict.outcome not in (Outcome.NONE, Outcome.CANDIDATE):
		return verdict
	return replace(verdict, reasons=verdict.reasons + unevaluated)


def _verdict(active: list[RuleEvaluation], *, automatic_allowed: bool) -> Verdict:
	matching = [item for item in active if item.match == Truth.TRUE]
	possible = [item for item in active if item.match == Truth.UNKNOWN and item.supported]
	if not matching and not possible:
		return Verdict(Outcome.NONE, Mode.OFF, execute=False, reasons=(Reason("no_rule_matches"),))
	if not matching:
		unknown = sorted(set().union(*(item.unknown_facts for item in possible)))
		return Verdict(
			Outcome.CANDIDATE,
			_capped(_highest(possible)),
			execute=False,
			rules=_refs(possible),
			reasons=(Reason("facts_unknown", ", ".join(unknown)),),
		)
	if len(matching) > 1:
		return Verdict(
			Outcome.PROPOSAL,
			_capped(_highest(matching)),
			execute=False,
			rules=_refs(matching),
			reasons=(
				Reason(
					"several_rules_match", ", ".join(f"{ref.key} v{ref.version}" for ref in _refs(matching))
				),
			),
		)
	return _single(matching[0], automatic_allowed=automatic_allowed)


def _single(evaluation: RuleEvaluation, *, automatic_allowed: bool) -> Verdict:
	mode = evaluation.mode
	failed = [result.check for result in evaluation.checks if not result.passed]
	confirm = (
		[name for name in failed if name in evaluation.confirmation_checks] if mode == Mode.SHADOW else []
	)
	reasons = [Reason("check_failed", name) for name in failed if name not in confirm]
	if evaluation.unknown_facts:
		reasons.append(Reason("facts_unknown", ", ".join(sorted(evaluation.unknown_facts))))
	if evaluation.model_step and evaluation.model_answer != ModelAnswer.VALID:
		reasons.append(Reason("model_no_answer"))
	rules = (evaluation.rule,)
	if reasons:
		named = [Reason("check_failed", name) for name in failed]
		reasons = named + [reason for reason in reasons if reason.code != "check_failed"]
		return Verdict(Outcome.PROPOSAL, _capped(mode), execute=False, rules=rules, reasons=tuple(reasons))
	needed = tuple(Reason("confirmation_needed", name) for name in confirm)
	if evaluation.fallback and mode != Mode.PROPOSAL:
		return Verdict(
			Outcome.PROPOSAL,
			_capped(mode),
			execute=False,
			rules=rules,
			reasons=(Reason("fallback_proposal_only"), *needed),
		)
	if mode == Mode.SHADOW:
		return Verdict(Outcome.CERTAIN, mode, execute=False, rules=rules, reasons=(Reason("shadow"), *needed))
	if mode == Mode.PROPOSAL:
		return Verdict(Outcome.PROPOSAL, mode, execute=False, rules=rules, reasons=(Reason("mode_proposal"),))
	if automatic_allowed is not True:
		return Verdict(
			Outcome.PROPOSAL,
			Mode.PROPOSAL,
			execute=False,
			rules=rules,
			reasons=(Reason("automatic_not_allowed"),),
		)
	return Verdict(Outcome.CERTAIN, Mode.AUTOMATIC, execute=True, rules=rules, reasons=(Reason("certain"),))
