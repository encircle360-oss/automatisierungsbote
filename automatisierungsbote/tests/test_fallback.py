"""Fallback actions: a rule whose action is a fallback takes part in a case only when no other rule matches or could
match it, yields to such a rule and is named with `fallback_yields`, is at best a proposal whatever its mode, and
never becomes automatic. Two fallback rules that match are not unique, as any two rules. A case without a fallback
rule, or with one that does not match, is decided exactly as before. The actions here are registered only in these
tests; of the app's packs only the proposal from history is a fallback."""

from decimal import Decimal
from unittest import TestCase

from automatisierungsbote import messages
from automatisierungsbote.core.conditions import Row, Truth
from automatisierungsbote.core.evaluation import ReleasedRule
from automatisierungsbote.core.lifecycle import (
	MANAGER,
	Mode,
	RuleState,
	TransitionRefused,
	mode_allowed,
	mode_transition,
)
from automatisierungsbote.core.outcome import Outcome, RuleEvaluation, derive_outcome
from automatisierungsbote.core.recheck import differs
from automatisierungsbote.core.registry import Action, InvalidEntry, Kind, build
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import Rule, RuleRef
from automatisierungsbote.packs import PACKS
from automatisierungsbote.records.presentation import CORE_REASONS, RULE_REASONS
from automatisierungsbote.tests.test_evaluation import (
	AMOUNT,
	DESCRIPTION,
	REFERENCE,
	STEP,
	Document,
	codes,
	execute,
	make_registry,
	released,
	rule,
	run,
	undo,
)
from automatisierungsbote.tests.test_evaluation import (
	build as build_preview,
)

FALLBACK = "todo.fallback"
OTHER_FALLBACK = "todo.fallback_other"
HISTORY = RuleRef("bank.history", 1, "0" * 64)


def fallback_build(facts, parameters):
	return {"fallback": f"{facts.get(DESCRIPTION, '')}".strip()}


def registry(**options):
	"""The registry of the evaluation tests with two fallback actions beside its ordinary one."""
	made = make_registry(**options)
	made.declare(Action(FALLBACK, fallback_build, execute, undo, fallback=True), pack="test")
	made.declare(Action(OTHER_FALLBACK, fallback_build, execute, undo, fallback=True), pack="test")
	return made


def fallback_rule(key="bank.history", *, action=FALLBACK, rows=None, **changes) -> Rule:
	"""A fallback rule that matches every row with a description, unless rows are given."""
	return rule(key, action=action, rows=rows or (Row(DESCRIPTION, "is_set"),), **changes)


def evaluate(rules, document=None, **options):
	return run(rules, registry=registry(), document=document, **options).decision


class FallbackActionTest(TestCase):
	def test_an_action_is_no_fallback_unless_it_says_so(self):
		self.assertFalse(Action("todo.create", build_preview, execute, undo).fallback)
		self.assertTrue(Action(FALLBACK, build_preview, execute, undo, fallback=True).fallback)

	def test_a_fallback_that_is_not_true_or_false_is_refused(self):
		for value in (1, "yes", None):
			with self.subTest(value=value), self.assertRaises(InvalidEntry):
				Action(FALLBACK, build_preview, execute, undo, fallback=value)

	def test_the_proposal_from_history_is_the_one_fallback_of_the_packs_of_the_app(self):
		actions = build(PACKS).entries(Kind.ACTION)
		self.assertTrue(actions)
		self.assertEqual(
			[entry.name for entry in actions if entry.declaration.fallback], ["bank.history_proposal"]
		)


class FallbackModeTest(TestCase):
	def test_a_fallback_never_becomes_automatic(self):
		with self.assertRaises(TransitionRefused) as refused:
			mode_transition(
				RuleState.RELEASED,
				Mode.SHADOW,
				Mode.AUTOMATIC,
				role=MANAGER,
				reason="the gate passed",
				gate_passed=True,
				fallback=True,
			)
		self.assertEqual(refused.exception.code, "fallback_not_automatic")
		with self.assertRaises(TransitionRefused) as refused:
			mode_allowed(Mode.AUTOMATIC, fallback=True)
		self.assertEqual(refused.exception.code, "fallback_not_automatic")

	def test_a_fallback_takes_every_other_mode_and_any_other_action_automatic(self):
		for mode in (Mode.OFF, Mode.SHADOW, Mode.PROPOSAL):
			with self.subTest(mode=mode):
				mode_allowed(mode, fallback=True)
				mode_transition(
					RuleState.RELEASED, Mode.AUTOMATIC, mode, role=MANAGER, reason="x", fallback=True
				)
		mode_allowed(Mode.AUTOMATIC, fallback=False)
		change = mode_transition(
			RuleState.RELEASED, Mode.SHADOW, Mode.AUTOMATIC, role=MANAGER, reason="x", gate_passed=True
		)
		self.assertEqual(change.target, Mode.AUTOMATIC)

	def test_the_refusal_has_a_sentence(self):
		self.assertIn("fallback", messages.TRANSITION_REFUSALS["fallback_not_automatic"])


def evaluation(mode, *, fallback=True, checks=(), confirmation=frozenset()) -> RuleEvaluation:
	return RuleEvaluation(
		HISTORY,
		RuleState.RELEASED,
		mode,
		Truth.TRUE,
		checks=checks,
		confirmation_checks=confirmation,
		fallback=fallback,
	)


class FallbackOutcomeTest(TestCase):
	def test_a_fallback_in_automatic_is_a_proposal_whatever_the_master_switch(self):
		for allowed in (True, False):
			with self.subTest(automatic_allowed=allowed):
				verdict = derive_outcome([evaluation(Mode.AUTOMATIC)], automatic_allowed=allowed)
				self.assertEqual(
					(verdict.outcome, verdict.mode, verdict.execute, verdict.rules),
					(Outcome.PROPOSAL, Mode.PROPOSAL, False, (HISTORY,)),
				)
				self.assertEqual(verdict.reasons, (Reason("fallback_proposal_only"),))

	def test_a_fallback_in_shadow_is_a_proposal_not_certain(self):
		passed = CheckResult("amount.cap", False, Reason("too_high"))
		verdict = derive_outcome(
			[evaluation(Mode.SHADOW, checks=(passed,), confirmation=frozenset({"amount.cap"}))],
			automatic_allowed=True,
		)
		self.assertEqual(
			(verdict.outcome, verdict.mode, verdict.execute), (Outcome.PROPOSAL, Mode.SHADOW, False)
		)
		self.assertEqual(
			verdict.reasons, (Reason("fallback_proposal_only"), Reason("confirmation_needed", "amount.cap"))
		)

	def test_a_fallback_in_proposal_reads_as_any_rule_in_proposal(self):
		verdict = derive_outcome([evaluation(Mode.PROPOSAL)], automatic_allowed=True)
		self.assertEqual(
			verdict, derive_outcome([evaluation(Mode.PROPOSAL, fallback=False)], automatic_allowed=True)
		)

	def test_a_failed_check_of_a_fallback_reads_as_for_any_rule(self):
		failed = (CheckResult("todo.described", False, Reason("description_missing")),)
		for mode in (Mode.SHADOW, Mode.AUTOMATIC):
			with self.subTest(mode=mode):
				self.assertEqual(
					derive_outcome([evaluation(mode, checks=failed)], automatic_allowed=True),
					derive_outcome([evaluation(mode, checks=failed, fallback=False)], automatic_allowed=True),
				)


class FallbackEvaluationTest(TestCase):
	def test_a_fallback_rule_alone_is_proposed_with_its_preview_and_never_executed(self):
		history = fallback_rule()
		evaluated = run([released(history)], registry=registry())
		decision = evaluated.decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute, decision.rules),
			(Outcome.PROPOSAL, Mode.PROPOSAL, False, (history.ref,)),
		)
		self.assertEqual(decision.preview["fallback"], "Account fee November")
		self.assertEqual(codes(decision), ["fallback_proposal_only"])
		self.assertIsNone(evaluated.action)

	def test_a_fallback_rule_yields_to_a_rule_that_matches(self):
		fees, history = rule(), fallback_rule()
		alone = evaluate([released(fees)])
		decision = evaluate([released(fees), released(history)])
		self.assertEqual(
			(decision.outcome, decision.execute, decision.rules, decision.preview, decision.checks),
			(alone.outcome, alone.execute, alone.rules, alone.preview, alone.checks),
		)
		self.assertEqual(decision.reasons, (Reason("certain"), Reason("fallback_yields", "bank.history v1")))

	def test_a_fallback_rule_yields_to_a_rule_that_could_match(self):
		rows = (
			Row(DESCRIPTION, "starts_with", "Account fee"),
			Row(AMOUNT, "equals", Decimal("7.50")),
			Row(REFERENCE, "equals", "RE-1001"),
		)
		candidate = rule(rows=rows)
		decision = evaluate([released(candidate, Mode.PROPOSAL), released(fallback_rule())])
		self.assertEqual(
			(decision.outcome, decision.rules, decision.preview), (Outcome.CANDIDATE, (candidate.ref,), None)
		)
		self.assertEqual(
			decision.reasons,
			(Reason("facts_unknown", REFERENCE), Reason("fallback_yields", "bank.history v1")),
		)

	def test_a_fallback_rule_yields_to_a_rule_with_a_model_step_and_to_an_invalid_rule(self):
		pending = rule("bank.kinds", rows=(Row("party_kind", "equals", "supplier"),), model_step=STEP)
		invalid = ReleasedRule(RuleRef("bank.broken", 1, "0" * 64), Mode.AUTOMATIC, None)
		for other in (released(pending), invalid):
			with self.subTest(other=other.ref.key):
				decision = evaluate([other, released(fallback_rule())])
				self.assertNotIn(fallback_rule().ref, decision.rules)
				self.assertIn("fallback_yields", codes(decision))
				self.assertFalse(decision.execute)

	def test_a_fallback_rule_takes_part_beside_a_rule_that_does_not_or_cannot_match(self):
		unsupported = rule("bank.reference", rows=(Row(REFERENCE, "equals", "RE-1001"),))
		other = rule("bank.interest", rows=(Row(DESCRIPTION, "starts_with", "Interest"),))
		for beside in (other, unsupported):
			with self.subTest(beside=beside.key):
				decision = evaluate([released(beside), released(fallback_rule())])
				self.assertEqual(
					(decision.outcome, decision.rules, decision.execute),
					(Outcome.PROPOSAL, (fallback_rule().ref,), False),
				)
				self.assertEqual(codes(decision), ["fallback_proposal_only"])

	def test_two_fallback_rules_that_match_are_not_unique(self):
		first, second = fallback_rule("bank.history"), fallback_rule("bank.learned", action=OTHER_FALLBACK)
		decision = evaluate([released(first), released(second)])
		self.assertEqual(
			(decision.outcome, decision.execute, decision.preview, decision.rules),
			(Outcome.PROPOSAL, False, None, (first.ref, second.ref)),
		)
		self.assertEqual(codes(decision), ["several_rules_match"])

	def test_a_fallback_rule_with_a_mode_but_proposal_still_only_proposes(self):
		for mode in (Mode.SHADOW, Mode.AUTOMATIC):
			with self.subTest(mode=mode):
				decision = evaluate([released(fallback_rule(), mode)])
				self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
				self.assertEqual(codes(decision), ["fallback_proposal_only"])
		decision = evaluate([released(fallback_rule(), Mode.PROPOSAL)])
		self.assertEqual(codes(decision), ["mode_proposal"])


DOCUMENTS = (
	Document(),
	Document(description="Interest for the quarter", amount=Decimal("1.20")),
	Document(description="Account fee December", reference="RE-1001"),
	Document(description="Transfer to savings", amount=Decimal("-500.00")),
	Document(description="", amount=Decimal("0.00")),
)
"""Rows of every shape the rules below decide: certain, a proposal of two rules, a candidate, and none."""


def existing_rules() -> list[ReleasedRule]:
	return [
		released(rule()),
		released(rule("bank.interest", rows=(Row(DESCRIPTION, "starts_with", "Interest"),)), Mode.SHADOW),
		released(rule("bank.fee_reference", rows=(Row(DESCRIPTION, "contains", "fee"),)), Mode.PROPOSAL),
		released(
			rule(
				"bank.savings",
				rows=(
					Row(DESCRIPTION, "starts_with", "Transfer"),
					Row(AMOUNT, "less_than", Decimal("0")),
					Row(REFERENCE, "equals", "RE-2002"),
				),
			)
		),
	]


class FallbackReplayTest(TestCase):
	def test_decisions_are_the_same_with_and_without_a_fallback_rule_that_does_not_match(self):
		unrelated = fallback_rule(rows=(Row(AMOUNT, "greater_than", Decimal("1000000")),))
		outcomes = set()
		for document in DOCUMENTS:
			with self.subTest(description=document.description):
				before = evaluate(existing_rules(), document)
				after = evaluate([*existing_rules(), released(unrelated)], document)
				self.assertEqual(after.canonical_json(), before.canonical_json())
				self.assertEqual(after.digest(), before.digest())
				outcomes.add(before.outcome)
		self.assertEqual(outcomes, set(Outcome))

	def test_a_fallback_rule_that_matches_every_row_only_adds_that_it_yielded_or_proposes_what_nothing_took(
		self,
	):
		for document in DOCUMENTS:
			with self.subTest(description=document.description):
				before = evaluate(existing_rules(), document)
				after = evaluate(
					[*existing_rules(), released(fallback_rule(rows=(Row(AMOUNT, "is_set"),)))], document
				)
				if before.outcome == Outcome.NONE or before.mode == Mode.SHADOW:
					self.assertEqual((after.outcome, after.execute), (Outcome.PROPOSAL, False))
					self.assertEqual(codes(after), ["fallback_proposal_only"])
					continue
				self.assertEqual(
					(after.outcome, after.mode, after.execute, after.rules, after.preview, after.checks),
					(
						before.outcome,
						before.mode,
						before.execute,
						before.rules,
						before.preview,
						before.checks,
					),
				)
				self.assertEqual(
					after.reasons, (*before.reasons, Reason("fallback_yields", "bank.history v1"))
				)


class FallbackPresentationTest(TestCase):
	def test_the_reasons_of_a_fallback_have_sentences(self):
		self.assertIn("{detail}", CORE_REASONS["fallback_yields"])
		self.assertIn("fallback", CORE_REASONS["fallback_proposal_only"])


class FallbackRecheckTest(TestCase):
	def test_that_a_fallback_rule_now_yields_is_no_change_the_sweep_records(self):
		for document in DOCUMENTS[:4]:
			with self.subTest(description=document.description):
				stored = evaluate(existing_rules(), document)
				if stored.mode == Mode.SHADOW:
					continue
				fresh = evaluate(
					[*existing_rules(), released(fallback_rule(rows=(Row(AMOUNT, "is_set"),)))], document
				)
				self.assertIn("fallback_yields", codes(fresh))
				self.assertIs(differs(stored.canonical_json(), fresh), False)

	def test_a_proposal_of_a_fallback_rule_that_now_yields_is_a_change(self):
		document = Document(description="Transfer to savings", amount=Decimal("-500.00"))
		history = released(fallback_rule())
		stored = evaluate([history], document)
		fresh = evaluate(
			[released(rule(rows=(Row(DESCRIPTION, "starts_with", "Transfer"),))), history], document
		)
		self.assertIs(differs(stored.canonical_json(), fresh), True)


DECLINING = "todo.fallback_declining"


def declines(preview):
	"""Nothing to propose for a preview without a description."""
	return None if preview.get("fallback") else Reason("nothing_earlier", "count=0")


def explain_decline(code, detail):
	return f"Nothing earlier ({detail})." if code == "nothing_earlier" else None


def declining_registry(declined=declines):
	made = registry()
	made.declare(
		Action(
			DECLINING,
			fallback_build,
			execute,
			undo,
			fallback=True,
			declines=declined,
			explain_decline=explain_decline,
		),
		pack="test",
	)
	return made


class FallbackDeclineTest(TestCase):
	"""A fallback action may decline: its preview has nothing to propose. The case is then decided as if its rule had
	not matched, with the reason `fallback_declined` naming the rule and the action's own reason after it, so that a
	person who asks why nothing was found reads it; no preview and no checks are kept, and nothing waits for a person."""

	def test_only_a_fallback_may_decline_and_only_with_a_function(self):
		self.assertIsNone(Action(FALLBACK, build_preview, execute, undo, fallback=True).declines)
		with self.assertRaises(InvalidEntry):
			Action("todo.create", build_preview, execute, undo, declines=declines)
		for value in ("no", 1):
			with self.subTest(value=value), self.assertRaises(InvalidEntry):
				Action(DECLINING, build_preview, execute, undo, fallback=True, declines=value)
			with self.subTest(value=value), self.assertRaises(InvalidEntry):
				Action(DECLINING, build_preview, execute, undo, fallback=True, explain_decline=value)

	def evaluate(self, document, declined=declines):
		history = fallback_rule(action=DECLINING, rows=(Row(AMOUNT, "is_set"),))
		return run([released(history)], registry=declining_registry(declined), document=document).decision

	def test_a_fallback_that_declines_leaves_the_case_as_if_no_rule_matched(self):
		document = Document(description="")
		alone = run([], registry=registry(), document=document).decision
		decision = self.evaluate(document)
		self.assertEqual(
			(decision.outcome, decision.execute, decision.rules, decision.preview, decision.checks),
			(Outcome.NONE, False, (), None, ()),
		)
		self.assertEqual(alone.outcome, Outcome.NONE)
		self.assertEqual(
			decision.reasons,
			(
				*alone.reasons,
				Reason("fallback_declined", "bank.history v1"),
				Reason("nothing_earlier", "count=0"),
			),
		)

	def test_a_fallback_that_proposes_something_is_proposed_as_before(self):
		decision = self.evaluate(Document(description="Account fee November"))
		self.assertEqual((decision.outcome, codes(decision)), (Outcome.PROPOSAL, ["fallback_proposal_only"]))
		self.assertEqual(decision.preview["fallback"], "Account fee November")

	def test_a_decline_that_fails_or_answers_with_no_reason_declines_nothing(self):
		def failing_decline(preview):
			raise RuntimeError("Example Supplies Ltd")

		for declined in (failing_decline, lambda preview: "nothing", lambda preview: None):
			with self.subTest(declined=declined):
				decision = self.evaluate(Document(description=""), declined)
				self.assertEqual(decision.outcome, Outcome.PROPOSAL)
				self.assertNotIn("fallback_declined", codes(decision))

	def test_the_reason_reads_with_the_rule_and_the_explanation_of_the_action(self):
		self.assertIn("{detail}", CORE_REASONS["fallback_declined"])
		self.assertIn("fallback_declined", RULE_REASONS)
