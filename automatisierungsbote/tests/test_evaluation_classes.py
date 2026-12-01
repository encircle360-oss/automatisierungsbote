"""Facts derived from a settled answer, and rules that wait for the same answer: a template may declare facts that
follow from its answer and the facts of the case, which the conditions of a rule with its model step test like the
facts of the answer; several rules with one model step ask one question, and each is evaluated on the facts with the
answer. Without a site: the facts and the model are stand-ins."""

import json
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.conditions import Row
from automatisierungsbote.core.evaluation import Case, evaluate_case
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.outcome import Outcome
from automatisierungsbote.core.questions import Classification, Question, RawAnswer
from automatisierungsbote.core.registry import Comparer, Fact, FactType, InvalidEntry, PromptTemplate
from automatisierungsbote.core.rules import ModelStep, answer_facts
from automatisierungsbote.tests.test_evaluation import (
	AMOUNT,
	PARTY,
	SUBJECT,
	TRIGGER,
	Document,
	codes,
	make_registry,
	released,
	render,
	rule,
)

MODEL = "example-model (custom/example-1)"
STEP = ModelStep("party.kind", 1, "party_kind")
LARGE = "answer.large"
SIZE = "answer.size"


def derive(facts, answer_as):
	"""A fact that follows from the answer and the amount of the case."""
	answer = facts.get(answer_as)
	amount = facts.get(AMOUNT)
	if not isinstance(answer, str) or not isinstance(amount, Decimal):
		return {}
	return {LARGE: amount >= 100 and answer == "supplier", SIZE: "large" if amount >= 100 else "small"}


DERIVED = (Fact(LARGE, FactType.BOOLEAN, "Large"), Fact(SIZE, FactType.CODE, "Size"))


def template(derives=DERIVED, fn=derive):
	return PromptTemplate(
		"party.kind",
		1,
		(PARTY,),
		render,
		answer=Classification(("supplier", "other")),
		derives=derives,
		derive=fn,
	)


class Model:
	def __init__(self, *answers: str):
		self.answers, self.questions = list(answers), []

	def __call__(self, question: Question) -> RawAnswer:
		self.questions.append(question)
		return RawAnswer(self.answers.pop(0), MODEL, 100)


def run(rules, *answers, registry=None, document=None, model_steps_allowed=True):
	registry = registry or make_registry(template=template())
	model = Model(*(json.dumps({"answer": item}) for item in answers))
	case = Case(
		subject=SUBJECT,
		generation=1,
		triggers=(registry.trigger(TRIGGER),),
		document=document or Document(amount=Decimal("250.00")),
		automatic_allowed=True,
		model=MODEL,
		ask=model,
		model_steps_allowed=model_steps_allowed,
	)
	return evaluate_case(case, registry, rules), model


def waiting(key, *rows, mode=Mode.AUTOMATIC, **changes):
	return released(rule(key, rows=rows, model_step=STEP, **changes), mode)


class DerivedFactsTest(TestCase):
	def test_the_facts_the_template_derives_are_facts_a_condition_may_test(self):
		registry = make_registry(template=template())
		types = answer_facts(STEP, registry, TRIGGER)
		self.assertEqual(types[LARGE], FactType.BOOLEAN)
		self.assertEqual(types[SIZE], FactType.CODE)
		self.assertIn("party_kind", types)

	def test_a_template_without_derived_facts_adds_none(self):
		registry = make_registry()
		self.assertNotIn(LARGE, answer_facts(STEP, registry, TRIGGER))

	def test_a_derived_fact_of_a_name_the_trigger_declares_is_no_fact_of_the_answer(self):
		clash = template(derives=(Fact(AMOUNT, FactType.NUMBER, "Amount"),), fn=lambda facts, name: {})
		self.assertEqual(answer_facts(STEP, make_registry(template=clash), TRIGGER), {})

	def test_a_rule_that_tests_a_derived_fact_waits_for_the_answer_and_matches_on_it(self):
		made = waiting("bank.large", Row(LARGE, "equals", True))
		evaluated, model = run([made], "supplier")
		self.assertEqual(len(model.questions), 1)
		decision = evaluated.decision
		self.assertEqual(decision.rules, (made.ref,))
		self.assertEqual(decision.outcome, Outcome.CERTAIN)
		self.assertIs(decision.facts[LARGE], True)
		self.assertEqual(decision.facts[SIZE], "large")

	def test_the_derived_facts_follow_from_the_facts_of_the_case_and_the_answer(self):
		made = waiting("bank.large", Row(LARGE, "equals", True))
		evaluated, _model = run([made], "other")
		self.assertFalse(evaluated.decision.rules)
		self.assertIs(evaluated.decision.facts[LARGE], False)

	def test_a_derivation_that_fails_leaves_the_derived_facts_unknown_and_the_case_a_proposal(self):
		def failing(facts, answer_as):
			raise RuntimeError("Example Supplies Ltd")

		registry = make_registry(template=template(fn=failing))
		made = waiting("bank.large", Row(LARGE, "equals", True))
		evaluated, _model = run([made], "supplier", registry=registry)
		decision = evaluated.decision
		self.assertNotIn(LARGE, decision.facts)
		self.assertEqual(decision.facts["party_kind"], "supplier")
		self.assertFalse(decision.execute)

	def test_a_derivation_that_gives_a_fact_it_did_not_declare_is_ignored(self):
		registry = make_registry(template=template(fn=lambda facts, name: {LARGE: True, "stray": "x"}))
		decision = run([waiting("bank.large", Row(LARGE, "equals", True))], "supplier", registry=registry)[
			0
		].decision
		self.assertNotIn("stray", decision.facts)

	def test_a_derivation_that_gives_no_mapping_leaves_the_derived_facts_unknown(self):
		registry = make_registry(template=template(fn=lambda facts, name: "text"))
		decision = run([waiting("bank.large", Row(LARGE, "equals", True))], "supplier", registry=registry)[
			0
		].decision
		self.assertNotIn(LARGE, decision.facts)

	def test_a_template_declares_derived_facts_and_a_function_together(self):
		with self.assertRaises(InvalidEntry):
			template(derives=5)
		with self.assertRaises(InvalidEntry):
			template(fn=None)
		with self.assertRaises(InvalidEntry):
			template(derives=())
		with self.assertRaises(InvalidEntry):
			template(derives=("not a fact",))
		with self.assertRaises(InvalidEntry):
			template(derives=(Fact(LARGE, FactType.BOOLEAN, "A"), Fact(LARGE, FactType.BOOLEAN, "B")))


class OneQuestionTest(TestCase):
	def classes(self):
		return [
			waiting("bank.a.large", Row(LARGE, "equals", True)),
			waiting("bank.b.small", Row(SIZE, "equals", "small")),
			waiting("bank.c.rest", Row(LARGE, "equals", False), Row(SIZE, "equals", "large")),
		]

	def test_rules_with_one_model_step_ask_one_question_and_the_rule_the_answer_fits_decides(self):
		rules = self.classes()
		evaluated, model = run(rules, "supplier")
		self.assertEqual(len(model.questions), 1)
		self.assertEqual(evaluated.decision.rules, (rules[0].ref,))
		self.assertEqual(evaluated.decision.outcome, Outcome.CERTAIN)
		self.assertTrue(evaluated.decision.execute)

	def test_another_answer_is_decided_by_another_rule(self):
		rules = self.classes()
		evaluated, model = run(rules, "other")
		self.assertEqual(len(model.questions), 1)
		self.assertEqual(evaluated.decision.rules, (rules[2].ref,))

	def test_the_decision_records_the_one_call(self):
		decision = run(self.classes(), "supplier")[0].decision
		self.assertEqual(decision.model_call.template, "party.kind")
		self.assertEqual(len(decision.model_call.readings), 1)

	def test_rules_that_match_the_same_answer_are_several_rules_that_match(self):
		rules = [
			waiting("bank.a", Row(LARGE, "equals", True)),
			waiting("bank.b", Row(SIZE, "equals", "large")),
		]
		evaluated, model = run(rules, "supplier")
		self.assertEqual(len(model.questions), 1)
		self.assertFalse(evaluated.decision.execute)
		self.assertIn("several_rules_match", codes(evaluated.decision))

	def test_a_rule_that_waits_for_nothing_else_still_takes_the_question_of_the_others(self):
		rules = [
			waiting("bank.a", Row(SIZE, "equals", "large")),
			waiting("bank.b", Row(SIZE, "equals", "small")),
		]
		evaluated, model = run(rules, "supplier")
		self.assertEqual(len(model.questions), 1)
		self.assertEqual(evaluated.decision.rules, (rules[0].ref,))

	def test_rules_with_different_model_steps_are_not_asked_together(self):
		other = ModelStep("party.kind", 1, "other_kind")
		rules = [
			waiting("bank.a", Row(SIZE, "equals", "large")),
			released(rule("bank.b", rows=(Row(SIZE, "equals", "large"),), model_step=other), Mode.AUTOMATIC),
		]
		evaluated, model = run(rules, "supplier")
		self.assertEqual(model.questions, [])
		self.assertFalse(evaluated.decision.execute)

	def test_nothing_is_asked_where_model_steps_are_not_allowed(self):
		evaluated, model = run(self.classes(), "supplier", model_steps_allowed=False)
		self.assertEqual(model.questions, [])
		self.assertFalse(evaluated.decision.execute)
		self.assertIn("model_steps_not_allowed", codes(evaluated.decision))

	def test_a_deterministic_rule_that_matches_still_comes_first(self):
		deterministic = released(
			rule("bank.fixed", rows=(Row(AMOUNT, "greater_than", Decimal("10")),)), Mode.PROPOSAL
		)
		evaluated, model = run([deterministic, *self.classes()], "supplier")
		self.assertEqual(model.questions, [])
		self.assertEqual(evaluated.decision.rules, (deterministic.ref,))
		self.assertEqual(codes(evaluated.decision).count("model_step_yields"), 3)

	def test_a_rule_with_a_gate_that_is_not_met_is_named_when_it_decides(self):
		rules = self.classes()
		unproven = type(rules[0])(rules[0].ref, Mode.SHADOW, rules[0].rule, unproven=MODEL)
		evaluated, _model = run([unproven, *rules[1:]], "supplier")
		self.assertIn("gate_not_met_for_models", codes(evaluated.decision))
		self.assertFalse(evaluated.decision.execute)

	def test_an_answer_that_is_no_answer_leaves_every_rule_a_proposal(self):
		evaluated, model = run(self.classes(), "not offered")
		self.assertEqual(len(model.questions), 1)
		self.assertFalse(evaluated.decision.execute)
		self.assertIn("model_answer_invalid", codes(evaluated.decision))


def with_comparer():
	registry = make_registry(template=template())
	registry.declare(
		Comparer("bank.compared", TRIGGER, lambda document, preview: None, same_booking=lambda a, b: True),
		pack="test",
	)
	return registry


class CrossCheckInTheGroupTest(TestCase):
	"""Where no deterministic rule proposed anything, a cross-check is a rule like the others: its answer confirms
	nothing."""

	def test_a_cross_check_in_the_group_never_confirms_and_the_others_decide(self):
		from automatisierungsbote.core.rules import confirms_key

		cross = released(
			rule(
				"bank.a.cross",
				rows=(Row(confirms_key("party_kind"), "equals", True),),
				model_step=ModelStep("party.kind", 1, "party_kind", cross_check=True),
			),
			Mode.AUTOMATIC,
		)
		other = waiting("bank.b.large", Row(LARGE, "equals", True))
		evaluated, model = run([cross, other], "supplier", registry=with_comparer())
		self.assertEqual(len(model.questions), 1)
		self.assertEqual(evaluated.decision.rules, (other.ref,))
		self.assertIs(evaluated.decision.facts[confirms_key("party_kind")], False)

	def test_an_answer_that_is_no_answer_confirms_nothing_either(self):
		from automatisierungsbote.core.rules import confirms_key

		cross = released(
			rule(
				"bank.a.cross",
				rows=(Row(confirms_key("party_kind"), "equals", True),),
				model_step=ModelStep("party.kind", 1, "party_kind", cross_check=True),
			),
			Mode.AUTOMATIC,
		)
		evaluated, _model = run(
			[cross, waiting("bank.b.large", Row(LARGE, "equals", True))],
			"not offered",
			registry=with_comparer(),
		)
		self.assertNotIn(confirms_key("party_kind"), evaluated.decision.facts)
		self.assertFalse(evaluated.decision.execute)


class ShadowRulesTest(TestCase):
	"""A rule with a model step in the mode Shadow only measures: the decision is that of the other rules, and its own
	result is recorded beside it."""

	def fixed(self, mode=Mode.PROPOSAL):
		return released(rule("bank.fixed", rows=(Row(AMOUNT, "greater_than", Decimal("10")),)), mode)

	def test_beside_a_rule_with_a_result_the_decision_is_unchanged_and_the_result_is_beside_it(self):
		quiet = waiting("bank.a.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		without, _model = run([self.fixed()], "supplier")
		evaluated, model = run([self.fixed(), quiet], "supplier")
		self.assertEqual(evaluated.decision, without.decision)
		self.assertEqual(len(model.questions), 1)
		(result,) = evaluated.shadows
		self.assertEqual((result.mode, result.rules, result.execute), (Mode.SHADOW, (quiet.ref,), False))
		self.assertIs(result.facts[LARGE], True)
		self.assertEqual(result.model_call.template, "party.kind")

	def test_rules_that_share_a_question_ask_it_once_and_leave_a_result_for_the_one_that_matches(self):
		first = waiting("bank.a.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		second = waiting("bank.b.small", Row(SIZE, "equals", "small"), mode=Mode.SHADOW)
		evaluated, model = run([self.fixed(), first, second], "supplier")
		self.assertEqual(len(model.questions), 1)
		self.assertEqual([item.rules for item in evaluated.shadows], [(first.ref,)])

	def test_an_answer_that_is_no_answer_leaves_a_result_for_each_rule_that_asked(self):
		quiet = waiting("bank.a.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		evaluated, model = run([self.fixed(), quiet], "not offered")
		self.assertEqual(len(model.questions), 1)
		(result,) = evaluated.shadows
		self.assertEqual(result.outcome, Outcome.CANDIDATE)
		self.assertEqual(result.model_call.answer.value, "no_answer")

	def test_nothing_is_recorded_for_a_company_that_does_not_allow_model_steps(self):
		quiet = waiting("bank.a.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		evaluated, model = run([self.fixed(), quiet], "supplier", model_steps_allowed=False)
		self.assertEqual((model.questions, evaluated.shadows), ([], ()))

	def test_where_nothing_else_has_a_result_it_is_asked_once_and_decides_in_the_mode_shadow(self):
		first = waiting("bank.a.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		second = waiting("bank.b.small", Row(SIZE, "equals", "small"), mode=Mode.SHADOW)
		evaluated, model = run([first, second], "supplier")
		self.assertEqual(len(model.questions), 1)
		decision = evaluated.decision
		self.assertEqual(
			(decision.mode, decision.execute, decision.rules), (Mode.SHADOW, False, (first.ref,))
		)
		self.assertEqual(evaluated.shadows, ())

	def test_a_question_that_a_rule_of_another_mode_asked_is_not_asked_again(self):
		visible = waiting("bank.a.rest", Row(SIZE, "equals", "small"), mode=Mode.PROPOSAL)
		quiet = waiting("bank.b.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		evaluated, model = run([visible, quiet], "supplier")
		self.assertEqual(len(model.questions), 1)
		self.assertEqual(evaluated.decision.rules, (quiet.ref,))
		self.assertEqual(evaluated.decision.mode, Mode.SHADOW)

	def test_the_rules_of_the_other_modes_that_had_their_say_do_not_decide_the_shadow_case(self):
		visible = waiting("bank.a.rest", Row(SIZE, "equals", "small"), mode=Mode.PROPOSAL)
		quiet = waiting("bank.b.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		evaluated, _model = run([visible, quiet], "supplier")
		self.assertNotEqual(evaluated.decision.mode, Mode.PROPOSAL)

	def test_a_rule_with_a_result_keeps_it_whatever_the_rules_in_shadow(self):
		visible = waiting("bank.a.rest", Row(SIZE, "equals", "small"), mode=Mode.PROPOSAL)
		quiet = waiting("bank.b.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		without, _model = run([visible], "not offered")
		evaluated, _model = run([visible, quiet], "not offered")
		self.assertEqual(evaluated.decision, without.decision)

	def test_the_gate_of_a_rule_in_shadow_is_named_in_its_result(self):
		from automatisierungsbote.core.evaluation import ReleasedRule

		made = waiting("bank.a.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		unproven = ReleasedRule(made.ref, Mode.SHADOW, made.rule, unproven=MODEL)
		evaluated, _model = run([self.fixed(), unproven], "supplier")
		self.assertIn("gate_not_met_for_models", codes(evaluated.shadows[0]))

	def test_the_gate_of_the_rule_in_shadow_that_decides_the_case_is_named(self):
		from automatisierungsbote.core.evaluation import ReleasedRule

		made = waiting("bank.a.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		unproven = ReleasedRule(made.ref, Mode.SHADOW, made.rule, unproven=MODEL)
		other = waiting("bank.b.small", Row(SIZE, "equals", "small"), mode=Mode.SHADOW)
		evaluated, _model = run([unproven, other], "supplier")
		self.assertIn("gate_not_met_for_models", codes(evaluated.decision))

	def test_a_cross_check_in_the_mode_shadow_is_asked_about_a_proposal_and_not_without_one(self):
		from automatisierungsbote.core.rules import confirms_key

		cross = released(
			rule(
				"bank.a.cross",
				rows=(Row(confirms_key("party_kind"), "equals", True),),
				model_step=ModelStep("party.kind", 1, "party_kind", cross_check=True),
			),
			Mode.SHADOW,
		)
		evaluated, model = run([self.fixed(), cross], "supplier", registry=with_comparer())
		self.assertEqual(len(model.questions), 1)
		self.assertEqual([item.rules for item in evaluated.shadows], [(cross.ref,)])
		evaluated, _model = run([cross], "supplier", registry=with_comparer())
		self.assertEqual(evaluated.shadows, ())

	def test_a_cross_check_that_yields_to_another_leaves_no_result(self):
		from automatisierungsbote.core.rules import confirms_key

		def cross(key, mode):
			return released(
				rule(
					key,
					rows=(Row(confirms_key("party_kind"), "equals", True),),
					model_step=ModelStep("party.kind", 1, "party_kind", cross_check=True),
				),
				mode,
			)

		evaluated, _model = run(
			[self.fixed(), cross("bank.a.cross", Mode.PROPOSAL), cross("bank.b.cross", Mode.SHADOW)],
			"supplier",
			registry=with_comparer(),
		)
		self.assertEqual(evaluated.shadows, ())

	def test_a_cross_check_in_the_mode_shadow_without_a_usable_answer_leaves_a_result_only_when_asked(self):
		from automatisierungsbote.core.rules import confirms_key

		cross = released(
			rule(
				"bank.a.cross",
				rows=(Row(confirms_key("party_kind"), "equals", True),),
				model_step=ModelStep("party.kind", 1, "party_kind", cross_check=True),
			),
			Mode.SHADOW,
		)
		evaluated, _model = run([self.fixed(), cross], "not offered", registry=with_comparer())
		self.assertEqual([item.outcome for item in evaluated.shadows], [Outcome.NONE])
		evaluated, _model = run(
			[self.fixed(), cross], "supplier", registry=with_comparer(), model_steps_allowed=False
		)
		self.assertEqual(evaluated.shadows, ())

	def test_an_invalid_rule_in_the_mode_shadow_leaves_no_result(self):
		from automatisierungsbote.core.evaluation import ReleasedRule

		made = waiting("bank.a.large", Row(LARGE, "equals", True), mode=Mode.SHADOW)
		evaluated, _model = run([self.fixed(), ReleasedRule(made.ref, Mode.SHADOW, None)], "supplier")
		self.assertEqual(evaluated.shadows, ())
