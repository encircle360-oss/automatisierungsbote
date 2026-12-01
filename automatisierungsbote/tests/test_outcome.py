"""The outcome of an evaluation: certain only for exactly one released rule matching on known facts with every
check passed and, for a model step, a valid answer; capped by the mode and the master switch; executed only when
certain and automatic."""

import random
from itertools import product
from unittest import TestCase

from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.outcome import ModelAnswer, Outcome, RuleEvaluation, Verdict, derive_outcome
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import RuleRef

FEES = RuleRef("bank.fees", 2, "a" * 64)
OTHER = RuleRef("bank.interest", 1, "b" * 64)
PASSED = CheckResult("amount_matches", True, Reason("amount_matches"))
FAILED = CheckResult("not_stopped", False, Reason("counterparty_stopped", "on the stop list"))


def evaluation(**changes) -> RuleEvaluation:
	values = {
		"rule": FEES,
		"state": RuleState.RELEASED,
		"mode": Mode.AUTOMATIC,
		"match": Truth.TRUE,
		"checks": (PASSED,),
	}
	return RuleEvaluation(**(values | changes))


def codes(verdict: Verdict) -> list[str]:
	return [reason.code for reason in verdict.reasons]


class CertainTest(TestCase):
	def test_one_automatic_rule_with_every_check_passed_is_certain_and_executed(self):
		verdict = derive_outcome([evaluation()], automatic_allowed=True)
		self.assertEqual(
			verdict, Verdict(Outcome.CERTAIN, Mode.AUTOMATIC, True, (FEES,), (Reason("certain"),))
		)

	def test_a_model_step_with_a_valid_answer_can_be_certain(self):
		verdict = derive_outcome([evaluation(model_step=True, model_answer="valid")], automatic_allowed=True)
		self.assertTrue(verdict.execute)

	def test_a_rule_without_checks_can_be_certain(self):
		self.assertTrue(derive_outcome([evaluation(checks=())], automatic_allowed=True).execute)


class CapTest(TestCase):
	def test_the_master_switch_caps_automatic_at_proposal(self):
		verdict = derive_outcome([evaluation()], automatic_allowed=False)
		self.assertEqual(
			(verdict.outcome, verdict.mode, verdict.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(codes(verdict), ["automatic_not_allowed"])

	def test_the_mode_proposal_proposes(self):
		verdict = derive_outcome([evaluation(mode="proposal")], automatic_allowed=True)
		self.assertEqual(
			(verdict.outcome, verdict.mode, verdict.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(codes(verdict), ["mode_proposal"])

	def test_shadow_keeps_the_class_the_rule_reaches_and_executes_nothing(self):
		for allowed in (True, False):
			with self.subTest(automatic_allowed=allowed):
				verdict = derive_outcome([evaluation(mode="shadow")], automatic_allowed=allowed)
				self.assertEqual(
					(verdict.outcome, verdict.mode, verdict.execute), (Outcome.CERTAIN, Mode.SHADOW, False)
				)
				self.assertEqual(codes(verdict), ["shadow"])
		failed = derive_outcome([evaluation(mode="shadow", checks=(FAILED,))], automatic_allowed=True)
		self.assertEqual((failed.outcome, failed.mode), (Outcome.PROPOSAL, Mode.SHADOW))

	def test_a_failed_check_makes_a_proposal_that_names_it(self):
		verdict = derive_outcome([evaluation(checks=(PASSED, FAILED))], automatic_allowed=True)
		self.assertEqual(
			(verdict.outcome, verdict.mode, verdict.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(verdict.reasons, (Reason("check_failed", "not_stopped"),))

	def test_an_unknown_fact_makes_a_proposal(self):
		verdict = derive_outcome(
			[evaluation(unknown_facts={"mandate_reference", "creditor_id"})], automatic_allowed=True
		)
		self.assertEqual(verdict.outcome, Outcome.PROPOSAL)
		self.assertEqual(verdict.reasons, (Reason("facts_unknown", "creditor_id, mandate_reference"),))

	def test_a_model_step_without_a_valid_answer_makes_a_proposal(self):
		for answer in (None, ModelAnswer.NO_ANSWER):
			with self.subTest(answer=answer):
				verdict = derive_outcome(
					[evaluation(model_step=True, model_answer=answer)], automatic_allowed=True
				)
				self.assertEqual((verdict.outcome, codes(verdict)), (Outcome.PROPOSAL, ["model_no_answer"]))

	def test_all_reasons_are_named_and_the_mode_is_capped(self):
		verdict = derive_outcome(
			[evaluation(mode="proposal", checks=(FAILED,), unknown_facts={"x"}, model_step=True)],
			automatic_allowed=False,
		)
		self.assertEqual(codes(verdict), ["check_failed", "facts_unknown", "model_no_answer"])
		self.assertEqual(verdict.mode, Mode.PROPOSAL)


class SeveralTest(TestCase):
	def test_two_matching_rules_are_a_proposal_naming_both(self):
		verdict = derive_outcome(
			[evaluation(), evaluation(rule=OTHER, mode="shadow")], automatic_allowed=True
		)
		self.assertEqual(
			(verdict.outcome, verdict.mode, verdict.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(verdict.rules, (FEES, OTHER))
		self.assertEqual(verdict.reasons, (Reason("several_rules_match", "bank.fees v2, bank.interest v1"),))

	def test_several_shadow_rules_stay_in_shadow(self):
		verdict = derive_outcome(
			[evaluation(mode="shadow"), evaluation(rule=OTHER, mode="shadow")], automatic_allowed=True
		)
		self.assertEqual((verdict.outcome, verdict.mode), (Outcome.PROPOSAL, Mode.SHADOW))

	def test_a_rule_that_matches_wins_over_one_that_might(self):
		verdict = derive_outcome(
			[evaluation(), evaluation(rule=OTHER, match="unknown")], automatic_allowed=True
		)
		self.assertEqual(verdict.outcome, Outcome.CERTAIN)


class CandidateAndNoneTest(TestCase):
	def test_a_rule_whose_conditions_are_unknown_is_a_candidate(self):
		verdict = derive_outcome(
			[
				evaluation(match="unknown", unknown_facts={"counterparty_iban"}),
				evaluation(rule=OTHER, match="false"),
			],
			automatic_allowed=True,
		)
		self.assertEqual(
			(verdict.outcome, verdict.mode, verdict.execute), (Outcome.CANDIDATE, Mode.PROPOSAL, False)
		)
		self.assertEqual(verdict.rules, (FEES,))
		self.assertEqual(verdict.reasons, (Reason("facts_unknown", "counterparty_iban"),))

	def test_a_candidate_of_shadow_rules_stays_in_shadow(self):
		verdict = derive_outcome([evaluation(match="unknown", mode="shadow")], automatic_allowed=True)
		self.assertEqual((verdict.outcome, verdict.mode), (Outcome.CANDIDATE, Mode.SHADOW))

	def test_no_match_is_none(self):
		for evaluations in ([], [evaluation(match="false")]):
			with self.subTest(evaluations=evaluations):
				verdict = derive_outcome(evaluations, automatic_allowed=True)
				self.assertEqual(
					verdict, Verdict(Outcome.NONE, Mode.OFF, False, (), (Reason("no_rule_matches"),))
				)

	def test_only_released_rules_that_are_not_off_take_part(self):
		for state, mode in (
			("draft", "automatic"),
			("suspended", "automatic"),
			("retired", "automatic"),
			("released", "off"),
		):
			with self.subTest(state=state, mode=mode):
				verdict = derive_outcome([evaluation(state=state, mode=mode)], automatic_allowed=True)
				self.assertEqual(verdict.outcome, Outcome.NONE)


class PropertyTest(TestCase):
	def test_only_a_certain_automatic_verdict_executes(self):
		randomness = random.Random(11)  # noqa: S311  invented data, not secrets
		refs = [RuleRef(f"rule_{index}", 1, f"{index}" * 64) for index in range(4)]
		for _ in range(3000):
			evaluations = [
				evaluation(
					rule=randomness.choice(refs),
					state=randomness.choice(list(RuleState)),
					mode=randomness.choice(list(Mode)),
					match=randomness.choice(list(Truth)),
					unknown_facts=randomness.choice([set(), {"x"}]),
					checks=randomness.choice([(), (PASSED,), (PASSED, FAILED)]),
					model_step=randomness.random() < 0.3,
					model_answer=randomness.choice([None, *ModelAnswer]),
				)
				for _ in range(randomness.randint(0, 3))
			]
			allowed = randomness.random() < 0.5
			verdict = derive_outcome(evaluations, automatic_allowed=allowed)
			if verdict.execute:
				self.assertEqual(
					(verdict.outcome, verdict.mode, allowed), (Outcome.CERTAIN, Mode.AUTOMATIC, True)
				)
				self.assertEqual(len(verdict.rules), 1)
			if verdict.outcome != Outcome.CERTAIN:
				self.assertLessEqual(verdict.mode.rank, Mode.PROPOSAL.rank)

	def test_the_inputs_are_coerced_to_their_types(self):
		for state, mode, match in product(("draft", "released"), ("off", "automatic"), ("true", "unknown")):
			with self.subTest(state=state, mode=mode, match=match):
				item = evaluation(state=state, mode=mode, match=match, unknown_facts=["x"], checks=[PASSED])
				self.assertIsInstance(item.state, RuleState)
				self.assertIsInstance(item.mode, Mode)
				self.assertIsInstance(item.match, Truth)
				self.assertEqual(item.unknown_facts, frozenset({"x"}))
				self.assertEqual(item.checks, (PASSED,))
		with self.assertRaises(ValueError):
			evaluation(model_answer="perhaps")


class SupportTest(TestCase):
	"""A rule whose conditions are unknown is a candidate only when what is known supports it; otherwise it is named
	as a rule that could not be evaluated, with the facts it lacked."""

	def test_an_unsupported_rule_is_no_candidate_but_is_named(self):
		verdict = derive_outcome(
			[evaluation(match="unknown", unknown_facts={"counterparty_iban"}, supported=False)],
			automatic_allowed=True,
		)
		self.assertEqual(
			verdict,
			Verdict(
				Outcome.NONE,
				Mode.OFF,
				False,
				(),
				(Reason("no_rule_matches"), Reason("rule_not_evaluated", "bank.fees v2: counterparty_iban")),
			),
		)

	def test_a_supported_rule_stays_a_candidate_beside_an_unsupported_one(self):
		verdict = derive_outcome(
			[
				evaluation(match="unknown", unknown_facts={"reference"}),
				evaluation(
					rule=OTHER, match="unknown", unknown_facts={"creditor_id", "iban"}, supported=False
				),
			],
			automatic_allowed=True,
		)
		self.assertEqual((verdict.outcome, verdict.rules), (Outcome.CANDIDATE, (FEES,)))
		self.assertEqual(
			verdict.reasons,
			(
				Reason("facts_unknown", "reference"),
				Reason("rule_not_evaluated", "bank.interest v1: creditor_id, iban"),
			),
		)

	def test_beside_a_matching_rule_an_unsupported_one_is_not_named(self):
		"""As a rule that could match never was: the decision rests on the rule that matches."""
		verdict = derive_outcome(
			[evaluation(), evaluation(rule=OTHER, match="unknown", unknown_facts={"iban"}, supported=False)],
			automatic_allowed=True,
		)
		self.assertEqual((verdict.outcome, verdict.execute, verdict.rules), (Outcome.CERTAIN, True, (FEES,)))
		self.assertEqual(codes(verdict), ["certain"])

	def test_a_rule_that_does_not_take_part_is_not_named(self):
		verdict = derive_outcome(
			[evaluation(match="unknown", supported=False, mode="off", unknown_facts={"iban"})],
			automatic_allowed=True,
		)
		self.assertEqual(codes(verdict), ["no_rule_matches"])


class ConfirmationTest(TestCase):
	"""A check that only decides whether a person confirms does not lower the class of a shadow decision: the
	decision says that a person would confirm it."""

	CAP = CheckResult("bank.amount_cap", False, Reason("amount_cap_not_set"))

	def test_in_shadow_a_failed_confirmation_check_keeps_the_decision_certain(self):
		verdict = derive_outcome(
			[evaluation(mode="shadow", checks=(PASSED, self.CAP), confirmation_checks={"bank.amount_cap"})],
			automatic_allowed=False,
		)
		self.assertEqual(
			verdict,
			Verdict(
				Outcome.CERTAIN,
				Mode.SHADOW,
				False,
				(FEES,),
				(Reason("shadow"), Reason("confirmation_needed", "bank.amount_cap")),
			),
		)

	def test_outside_shadow_a_failed_confirmation_check_makes_a_proposal(self):
		for mode in ("automatic", "proposal"):
			with self.subTest(mode=mode):
				verdict = derive_outcome(
					[evaluation(mode=mode, checks=(self.CAP,), confirmation_checks={"bank.amount_cap"})],
					automatic_allowed=True,
				)
				self.assertEqual((verdict.outcome, verdict.execute), (Outcome.PROPOSAL, False))
				self.assertEqual(verdict.reasons, (Reason("check_failed", "bank.amount_cap"),))

	def test_in_shadow_any_other_failure_makes_a_proposal_that_names_every_failed_check(self):
		verdict = derive_outcome(
			[evaluation(mode="shadow", checks=(FAILED, self.CAP), confirmation_checks={"bank.amount_cap"})],
			automatic_allowed=True,
		)
		self.assertEqual((verdict.outcome, verdict.mode), (Outcome.PROPOSAL, Mode.SHADOW))
		self.assertEqual(
			verdict.reasons,
			(Reason("check_failed", "not_stopped"), Reason("check_failed", "bank.amount_cap")),
		)
		unknown = derive_outcome(
			[
				evaluation(
					mode="shadow",
					checks=(self.CAP,),
					confirmation_checks={"bank.amount_cap"},
					unknown_facts={"x"},
				)
			],
			automatic_allowed=True,
		)
		self.assertEqual(codes(unknown), ["check_failed", "facts_unknown"])

	def test_a_passed_confirmation_check_is_not_named(self):
		verdict = derive_outcome(
			[evaluation(mode="shadow", checks=(PASSED,), confirmation_checks={"amount_matches"})],
			automatic_allowed=True,
		)
		self.assertEqual(codes(verdict), ["shadow"])


class InvariantTest(TestCase):
	"""Random evaluations with support and confirmation checks: nothing uncertain is executed, a candidate rests only on
	supported rules, and every rule that takes part and is not decided is named."""

	def test_the_invariants_hold(self):
		randomness = random.Random(23)  # noqa: S311  invented data, not secrets
		refs = [RuleRef(f"rule_{index}", 1, f"{index}" * 64) for index in range(4)]
		for _ in range(3000):
			evaluations = [
				evaluation(
					rule=refs[index],
					mode=randomness.choice(list(Mode)),
					match=randomness.choice(list(Truth)),
					unknown_facts=randomness.choice([set(), {"x"}]),
					checks=randomness.choice([(), (PASSED,), (PASSED, FAILED)]),
					supported=randomness.random() < 0.5,
					confirmation_checks=randomness.choice([set(), {"not_stopped"}]),
				)
				for index in range(randomness.randint(0, 3))
			]
			verdict = derive_outcome(evaluations, automatic_allowed=randomness.random() < 0.5)
			if verdict.execute:
				self.assertEqual((verdict.outcome, verdict.mode), (Outcome.CERTAIN, Mode.AUTOMATIC))
				self.assertTrue(
					all(
						result.passed
						for item in evaluations
						for result in item.checks
						if item.rule in verdict.rules
					)
				)
			active = [item for item in evaluations if item.mode != Mode.OFF]
			if verdict.outcome == Outcome.CANDIDATE:
				chosen = [item for item in active if item.rule in verdict.rules]
				self.assertTrue(all(item.match == Truth.UNKNOWN and item.supported for item in chosen))
			named = {
				reason.detail.split(":")[0]
				for reason in verdict.reasons
				if reason.code == "rule_not_evaluated"
			}
			undecided = verdict.outcome in (Outcome.NONE, Outcome.CANDIDATE)
			for item in active:
				if undecided and item.match == Truth.UNKNOWN and not item.supported:
					self.assertIn(f"{item.rule.key} v{item.rule.version}", named)
			if not undecided:
				self.assertEqual(named, set())


class CrossCheckTest(TestCase):
	def test_a_rule_says_whether_its_model_step_is_a_cross_check(self):
		self.assertFalse(evaluation().cross_check)
		self.assertTrue(evaluation(cross_check=True).cross_check)
