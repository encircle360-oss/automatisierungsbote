"""The outcome of an evaluation: which class a case gets, in which mode, and whether anything is done.

The classes, from strongest to weakest:

- certain: exactly one released rule matches on known facts, every check passed, and a model step, if the rule has
  one, gave a valid answer. Only a certain case may be executed, and only in the mode `automatic`.
- proposal: a rule matched, but something keeps it from being certain (a check failed, a fact it read is unknown,
  the model gave no valid answer, several rules match), or its mode or the master switch caps it.
- candidate: no rule matches on known facts, but a rule could match: its conditions are unknown. Never executed.
- none: no rule matches.

Only rules that are released and not off take part. The effective mode is the mode of the matching rule, capped at
`proposal` by the master switch of the company (when it does not allow automatic execution) and always capped at
`proposal` for a case that is not certain. In `shadow` the class is the one the rule reaches on its own, without
the cap of the master switch, so that shadow decisions measure what automatic execution would do; nothing in
`shadow` is executed or shown as a proposal."""

from collections.abc import Iterable
from dataclasses import dataclass, field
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
	which facts it read were unknown, the results of its checks, and the answer of its model step if it has one."""

	rule: RuleRef
	state: RuleState
	mode: Mode
	match: Truth
	unknown_facts: frozenset[str] = frozenset()
	checks: tuple[CheckResult, ...] = ()
	model_step: bool = False
	model_answer: ModelAnswer | None = None

	def __post_init__(self) -> None:
		object.__setattr__(self, "state", RuleState(self.state))
		object.__setattr__(self, "mode", Mode(self.mode))
		object.__setattr__(self, "match", Truth(self.match))
		object.__setattr__(self, "unknown_facts", frozenset(self.unknown_facts))
		object.__setattr__(self, "checks", tuple(self.checks))
		if self.model_answer is not None:
			object.__setattr__(self, "model_answer", ModelAnswer(self.model_answer))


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
	matching = [item for item in active if item.match == Truth.TRUE]
	possible = [item for item in active if item.match == Truth.UNKNOWN]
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
	reasons = [Reason("check_failed", result.check) for result in evaluation.checks if not result.passed]
	if evaluation.unknown_facts:
		reasons.append(Reason("facts_unknown", ", ".join(sorted(evaluation.unknown_facts))))
	if evaluation.model_step and evaluation.model_answer != ModelAnswer.VALID:
		reasons.append(Reason("model_no_answer"))
	mode = evaluation.mode
	rules = (evaluation.rule,)
	if reasons:
		return Verdict(Outcome.PROPOSAL, _capped(mode), execute=False, rules=rules, reasons=tuple(reasons))
	if mode == Mode.SHADOW:
		return Verdict(Outcome.CERTAIN, mode, execute=False, rules=rules, reasons=(Reason("shadow"),))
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
