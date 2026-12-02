"""The confirmation of a proposal: a rule whose model step is declared a cross-check is asked when the deterministic
rules left a proposal for the case, and what its answer leads to decides how the case is handled. Without a site: the
facts that take the proposal, the comparer that says whether two previews book the same, and the model are stand-ins."""

import json
from unittest import TestCase

from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.decision import CrossCheck
from automatisierungsbote.core.evaluation import Case, ReleasedRule, evaluate_case
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.outcome import Outcome, Proposed, RuleEvaluation, confirmed_by
from automatisierungsbote.core.questions import Classification, Question, RawAnswer
from automatisierungsbote.core.registry import (
	Action,
	Check,
	Comparer,
	Fact,
	FactProvider,
	FactType,
	PromptTemplate,
	Registry,
	Trigger,
)
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import ModelStep, confirms_key
from automatisierungsbote.tests.test_evaluation import (
	AMOUNT,
	DESCRIPTION,
	SUBJECT,
	TRIGGER,
	Document,
	codes,
	described,
	failing,
	released,
	rule,
)

CANDIDATES = "candidates.list"
CREATE, CHOOSE = "todo.create", "todo.choose"
SMALL = "amount.small"
CHOICE = ModelStep("party.kind", 1, "choice", cross_check=True)
BOOKS = "invoice_1"
MODEL = "example-model (custom/example-1)"


def amount_is_small(facts, preview):
	if facts.get(AMOUNT) is not None and facts[AMOUNT] < 100:
		return CheckResult(SMALL, True, Reason("amount_small"))
	return CheckResult(SMALL, False, Reason("amount_large"))


def bank_facts(document):
	return {DESCRIPTION: document.description, AMOUNT: document.amount}


def without_proposal(document):
	return {CANDIDATES: "1: invoice_1, 2: invoice_2"}


def with_proposal(document, proposed):
	return {CANDIDATES: f"1: invoice_1, 2: invoice_2, 3: proposal of {proposed.rule.key}"}


def build_create(facts, parameters):
	return {"action": CREATE, "books": parameters.get("books", BOOKS), "description": facts.get(DESCRIPTION)}


def build_choose(facts, parameters):
	return {"action": CHOOSE, "books": facts.get(parameters["rule"]["answer_as"])}


def same_booking(proposed, other):
	return other.get("books") == proposed.get("books")


def render(facts):
	return "prompt"


def registry(*, same=same_booking, fallback=False, providing=with_proposal, comparer=True) -> Registry:
	built = Registry()
	built.declare(
		Trigger(TRIGGER, "Bank Transaction", "on_submit", lambda document: True, date_field="date"),
		pack="test",
	)
	built.declare(
		FactProvider(
			"bank.transaction",
			(TRIGGER,),
			(Fact(DESCRIPTION, FactType.TEXT, "Description"), Fact(AMOUNT, FactType.NUMBER, "Amount")),
			bank_facts,
		),
		pack="test",
	)
	built.declare(
		FactProvider(
			"bank.candidates",
			(TRIGGER,),
			(Fact(CANDIDATES, FactType.TEXT, "Candidates"),),
			without_proposal,
			with_proposal=providing,
		),
		pack="test",
	)
	built.declare(
		Action(
			CREATE,
			build_create,
			lambda preview: {"doctype": "ToDo", "name": "TODO-1"},
			lambda *a: None,
			fallback=fallback,
		),
		pack="test",
	)
	built.declare(Action(CHOOSE, build_choose, lambda preview: None, lambda *a: None), pack="test")
	built.declare(Check("todo.described", described, (CREATE,)), pack="test")
	built.declare(Check(SMALL, amount_is_small), pack="test")
	built.declare(
		PromptTemplate(
			"party.kind",
			1,
			(CANDIDATES,),
			render,
			answer=Classification((BOOKS, "invoice_2", "none")),
			required=(CANDIDATES,),
		),
		pack="test",
	)
	if comparer:
		built.declare(
			Comparer("bank.compared", TRIGGER, lambda document, preview: None, same_booking=same), pack="test"
		)
	return built


class Model:
	"""Stands in for the adapter of the model: answers every call with its text and keeps the questions."""

	def __init__(self, *answers: str):
		self.answers, self.questions = list(answers), []

	def __call__(self, question: Question) -> RawAnswer:
		self.questions.append(question)
		return RawAnswer(self.answers.pop(0), MODEL, 100)


def deterministic(mode=Mode.PROPOSAL, key="bank.history", **changes):
	return released(rule(key, action=CREATE, **changes), mode)


def crosscheck(mode=Mode.AUTOMATIC, key="bank.cross", *, rows=None, **changes):
	made = rule(
		key,
		action=CHOOSE,
		rows=rows,
		parameters={},
		model_step=CHOICE,
		**changes,
	)
	return released(made, mode)


def run(
	rules, answer="invoice_1", *, built=None, automatic_allowed=True, model_steps_allowed=True, **options
):
	built = built or registry()
	text = answer if answer in (None, "not json") else json.dumps({"answer": answer})
	model = Model(*([text, text] if text == "not json" else [text] if text is not None else []))
	case = Case(
		subject=SUBJECT,
		generation=1,
		triggers=(built.trigger(TRIGGER),),
		document=Document(),
		automatic_allowed=automatic_allowed,
		model=MODEL,
		ask=model,
		model_steps_allowed=model_steps_allowed,
		**options,
	)
	return evaluate_case(case, built, rules), model


class ConfirmedTest(TestCase):
	def test_the_answer_that_books_what_the_proposal_books_confirms_it_in_the_mode_proposal(self):
		det, cross = deterministic(), crosscheck(Mode.PROPOSAL)
		evaluated, model = run([det, cross])
		decision = evaluated.decision
		self.assertEqual(len(model.questions), 1)
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(decision.rules, (det.ref,))
		self.assertEqual(codes(decision), ["mode_proposal", "proposal_confirmed"])
		self.assertEqual(decision.reasons[-1].detail, "bank.cross v1")
		self.assertEqual((evaluated.action, evaluated.preview), (None, None))
		self.assertEqual(dict(decision.preview)["books"], BOOKS)

	def test_the_decision_records_both_rules_the_readings_and_the_answer_facts(self):
		det, cross = deterministic(), crosscheck(Mode.PROPOSAL)
		decision = run([det, cross])[0].decision
		self.assertEqual(
			decision.cross_check,
			CrossCheck(
				det.ref,
				cross.ref,
				True,
				(Reason("mode_proposal"),),
				{"action": CHOOSE, "books": BOOKS},
			),
		)
		call = decision.model_call
		self.assertEqual((call.template, str(call.answer), call.model), ("party.kind", "valid", MODEL))
		self.assertEqual(len(call.readings), 1)
		self.assertEqual(decision.facts["choice"], BOOKS)
		self.assertIs(decision.facts[confirms_key("choice")], True)

	def test_the_question_is_asked_with_the_proposal_among_the_candidates(self):
		model = run([deterministic(), crosscheck(Mode.PROPOSAL)])[1]
		self.assertEqual(
			dict(model.questions[0].facts_sent)[CANDIDATES],
			"1: invoice_1, 2: invoice_2, 3: proposal of bank.history",
		)

	def test_in_the_mode_automatic_the_confirmed_proposal_is_executed_with_the_action_of_the_proposal(self):
		det, cross = deterministic(), crosscheck()
		evaluated, _model = run([det, cross])
		decision = evaluated.decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.CERTAIN, Mode.AUTOMATIC, True)
		)
		self.assertEqual(decision.rules, (det.ref,))
		self.assertEqual(codes(decision), ["certain", "proposal_confirmed"])
		self.assertEqual((evaluated.action, evaluated.preview), (CREATE, decision.preview))

	def test_in_the_mode_shadow_the_proposal_stays_and_the_confirmation_is_recorded_beside_it(self):
		det, cross = deterministic(), crosscheck(Mode.SHADOW)
		evaluated = run([det, cross])[0]
		decision = evaluated.decision
		self.assertEqual(decision, run([det])[0].decision)
		self.assertIsNone(decision.cross_check)
		(result,) = evaluated.shadows
		self.assertEqual((result.outcome, result.mode, result.execute), (Outcome.CERTAIN, Mode.SHADOW, False))
		self.assertEqual(result.rules, (cross.ref,))
		self.assertEqual(codes(result), ["shadow", "proposal_confirmed"])
		self.assertEqual(dict(result.preview)["action"], CREATE)
		self.assertEqual((result.cross_check.proposal, result.cross_check.check), (det.ref, cross.ref))
		self.assertTrue(result.cross_check.confirmed)
		self.assertEqual(result.model_call.template, "party.kind")

	def test_in_the_mode_shadow_an_answer_that_does_not_confirm_is_recorded_beside_the_proposal(self):
		det, cross = deterministic(), crosscheck(Mode.SHADOW)
		evaluated = run([det, cross], "invoice_2")[0]
		self.assertEqual(evaluated.decision, run([det])[0].decision)
		(result,) = evaluated.shadows
		self.assertEqual(
			(result.outcome, result.mode, result.rules), (Outcome.NONE, Mode.SHADOW, (cross.ref,))
		)
		self.assertEqual(result.reasons, (Reason("cross_check_not_confirmed", "differs"),))
		self.assertIsNone(result.preview)
		self.assertEqual(result.model_call.template, "party.kind")

	def test_a_cross_check_in_the_mode_shadow_is_not_asked_where_nothing_is_proposed(self):
		evaluated, _model = run([crosscheck(Mode.SHADOW)], "invoice_1")
		self.assertEqual(evaluated.shadows, ())

	def test_a_cross_check_the_gate_has_no_record_for_is_recorded_beside_the_proposal_and_says_so(self):
		cross = ReleasedRule(crosscheck().ref, Mode.SHADOW, crosscheck().rule, unproven=MODEL)
		evaluated = run([deterministic(), cross])[0]
		self.assertEqual(evaluated.decision, run([deterministic()])[0].decision)
		(result,) = evaluated.shadows
		self.assertEqual(codes(result), ["shadow", "proposal_confirmed", "gate_not_met_for_models"])
		self.assertEqual(result.reasons[-1].detail, MODEL)

	def test_the_master_switch_and_a_failed_check_keep_a_confirmed_proposal_a_proposal(self):
		evaluated, _model = run([deterministic(), crosscheck()], automatic_allowed=False)
		decision = evaluated.decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(codes(decision), ["automatic_not_allowed", "proposal_confirmed"])
		self.assertEqual((evaluated.action, evaluated.preview), (None, None))
		failed = deterministic(Mode.AUTOMATIC, checks=(SMALL,))
		evaluated, _model = run([failed, crosscheck()], built=registry(), automatic_allowed=True)
		self.assertTrue(evaluated.decision.execute)
		big = Document(amount=Document().amount * 100)
		case = Case(
			subject=SUBJECT,
			generation=1,
			triggers=(registry().trigger(TRIGGER),),
			document=big,
			automatic_allowed=True,
			model=MODEL,
			ask=Model('{"answer": "invoice_1"}'),
			model_steps_allowed=True,
		)
		decision = evaluate_case(
			case, registry(), [deterministic(Mode.PROPOSAL, checks=(SMALL,)), crosscheck()]
		).decision
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		self.assertEqual(codes(decision), ["check_failed", "proposal_confirmed"])
		self.assertEqual(decision.rules, (deterministic(Mode.PROPOSAL, checks=(SMALL,)).ref,))

	def test_a_fallback_proposal_that_is_confirmed_is_no_longer_capped_at_a_proposal(self):
		built = registry(fallback=True)
		det = deterministic(Mode.AUTOMATIC)
		evaluated, _model = run([det], built=built)
		self.assertEqual(codes(evaluated.decision), ["fallback_proposal_only"])
		evaluated, model = run([det, crosscheck()], built=built)
		self.assertEqual(len(model.questions), 1)
		decision = evaluated.decision
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.CERTAIN, Mode.AUTOMATIC, True)
		)
		self.assertEqual(codes(decision), ["certain", "proposal_confirmed"])
		self.assertEqual(decision.rules, (det.ref,))

	def test_a_condition_of_the_cross_check_on_the_confirmation_is_tested_with_the_answer(self):
		from automatisierungsbote.core.conditions import Row

		rows = (Row(confirms_key("choice"), "equals", True),)
		decision = run([deterministic(), crosscheck(Mode.PROPOSAL, rows=rows)])[0].decision
		self.assertEqual(codes(decision), ["mode_proposal", "proposal_confirmed"])
		rows = (Row(confirms_key("choice"), "equals", False),)
		decision = run([deterministic(), crosscheck(Mode.PROPOSAL, rows=rows)])[0].decision
		self.assertEqual(codes(decision), ["mode_proposal", "cross_check_not_confirmed"])
		self.assertEqual(decision.reasons[-1].detail, "conditions")
		self.assertFalse(decision.cross_check.confirmed)


class NotConfirmedTest(TestCase):
	def stays(self, decision, detail, det):
		self.assertEqual(
			(decision.outcome, decision.mode, decision.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(decision.rules, (det.ref,))
		self.assertEqual(codes(decision)[0], "mode_proposal")
		self.assertEqual(decision.reasons[-1], Reason("cross_check_not_confirmed", detail))
		self.assertFalse(decision.cross_check.confirmed)
		self.assertEqual(dict(decision.preview)["books"], BOOKS)

	def test_an_answer_that_books_something_else_leaves_the_proposal_as_it_was(self):
		det = deterministic()
		decision = run([det, crosscheck()], "invoice_2")[0].decision
		self.stays(decision, "differs", det)
		self.assertEqual(decision.cross_check.check_preview, {"action": CHOOSE, "books": "invoice_2"})
		self.assertIs(decision.facts[confirms_key("choice")], False)

	def test_the_answer_none_does_not_confirm(self):
		det = deterministic()
		self.stays(run([det, crosscheck()], "none")[0].decision, "differs", det)

	def test_an_answer_that_cannot_be_used_does_not_confirm_and_its_reason_is_kept(self):
		det = deterministic()
		decision = run([det, crosscheck()], "not json")[0].decision
		self.stays(decision, "no_answer", det)
		self.assertIn("model_answer_invalid", codes(decision))
		self.assertEqual(str(decision.model_call.answer), "no_answer")

	def test_a_model_that_cannot_be_asked_does_not_confirm(self):
		det = deterministic()
		decision = run([det, crosscheck()], model_steps_allowed=False)[0].decision
		self.stays(decision, "no_answer", det)
		self.assertIn("model_steps_not_allowed", codes(decision))

	def test_a_proposal_provider_that_fails_leaves_the_candidates_out_and_the_model_unasked(self):
		det = deterministic()
		evaluated, model = run([det, crosscheck()], built=registry(providing=failing))
		self.stays(evaluated.decision, "no_answer", det)
		self.assertEqual(model.questions, [])
		self.assertEqual(codes(evaluated.decision)[1:3], ["fact_provider_failed", "model_facts_missing"])
		self.assertEqual(evaluated.decision.reasons[1].detail, "bank.candidates")

	def test_a_provider_that_gives_nothing_unusable_for_a_proposal_fails_as_a_whole(self):
		det = deterministic()
		evaluated, model = run([det, crosscheck()], built=registry(providing=lambda document, proposed: [1]))
		self.assertEqual(model.questions, [])
		self.assertEqual(evaluated.decision.reasons[1], Reason("fact_provider_failed", "bank.candidates"))

	def test_a_cross_check_on_a_trigger_whose_comparer_cannot_tell_is_invalid(self):
		det = deterministic()
		for built in (registry(same=None), registry(comparer=False)):
			with self.subTest(comparer=built.comparer_for(TRIGGER)):
				decision = run([det, crosscheck()], None, built=built)[0].decision
				self.assertEqual(codes(decision)[:1], ["mode_proposal"])
				self.assertIn(Reason("rule_invalid", "bank.cross v1"), decision.reasons)
				self.assertIsNone(decision.cross_check)

	def test_a_comparer_that_fails_or_answers_with_no_truth_value_says_they_differ(self):
		det = deterministic()
		for same in (failing, lambda proposed, other: "yes", lambda proposed, other: None):
			with self.subTest(same=same):
				self.stays(run([det, crosscheck()], built=registry(same=same))[0].decision, "differs", det)

	def test_a_cross_check_whose_action_builds_no_preview_does_not_confirm(self):
		def broken(facts, parameters):
			raise RuntimeError("no")

		built = registry()
		built.declare(Action("todo.broken", broken, lambda preview: None, lambda *a: None), pack="test")
		made = rule("bank.cross", action="todo.broken", parameters={}, model_step=CHOICE)
		det = deterministic()
		decision = run([det, released(made)], built=built)[0].decision
		self.stays(decision, "differs", det)
		self.assertIsNone(decision.cross_check.check_preview)


class AskedOnceTest(TestCase):
	def test_only_the_first_cross_check_in_the_order_of_the_rules_is_asked(self):
		det, second, first = deterministic(), crosscheck(key="bank.cross_b"), crosscheck(key="bank.cross_a")
		evaluated, model = run([det, second, first])
		decision = evaluated.decision
		self.assertEqual(len(model.questions), 1)
		self.assertEqual(decision.cross_check.check, first.ref)
		self.assertEqual(
			[reason for reason in decision.reasons if reason.code == "cross_check_yields"],
			[Reason("cross_check_yields", "bank.cross_b v1")],
		)

	def test_a_cross_check_whose_conditions_wait_for_its_answer_is_a_candidate_for_confirming(self):
		from automatisierungsbote.core.conditions import Row

		rows = (Row("choice", "equals", BOOKS),)
		decision = run([deterministic(), crosscheck(Mode.PROPOSAL, rows=rows)])[0].decision
		self.assertEqual(codes(decision), ["mode_proposal", "proposal_confirmed"])
		decision = run([deterministic(), crosscheck(Mode.PROPOSAL, rows=rows)], "invoice_2")[0].decision
		self.assertEqual(decision.reasons[-1], Reason("cross_check_not_confirmed", "differs"))

	def test_a_cross_check_whose_conditions_do_not_match_is_not_asked(self):
		from automatisierungsbote.core.conditions import Row

		rows = (Row(DESCRIPTION, "starts_with", "Interest"),)
		evaluated, model = run([deterministic(), crosscheck(rows=rows)], None)
		self.assertEqual(model.questions, [])
		self.assertIsNone(evaluated.decision.cross_check)
		self.assertEqual(codes(evaluated.decision), ["mode_proposal"])


class NotAskedTest(TestCase):
	def yields(self, rules, expected, **options):
		evaluated, model = run(rules, None, **options)
		self.assertEqual(model.questions, [])
		self.assertIsNone(evaluated.decision.cross_check)
		self.assertIsNone(evaluated.decision.model_call)
		self.assertEqual(codes(evaluated.decision), expected)
		return evaluated

	def test_a_case_a_deterministic_rule_executes_is_not_cross_checked(self):
		det = deterministic(Mode.AUTOMATIC)
		evaluated = self.yields([det, crosscheck()], ["certain", "model_step_yields"])
		self.assertTrue(evaluated.decision.execute)
		self.assertEqual(evaluated.decision.rules, (det.ref,))

	def test_a_deterministic_rule_in_shadow_leaves_the_cross_check_what_it_is_without_it(self):
		evaluated, _model = run([deterministic(Mode.SHADOW), crosscheck()])
		self.assertEqual(evaluated.decision, run([crosscheck()])[0].decision)

	def test_several_deterministic_rules_leave_nothing_to_confirm(self):
		rules = [deterministic(), deterministic(key="bank.other"), crosscheck()]
		self.yields(rules, ["several_rules_match", "model_step_yields"])

	def test_a_proposal_without_a_preview_is_not_cross_checked(self):
		def broken(facts, parameters):
			raise RuntimeError("no")

		built = registry()
		built.declare(Action("todo.broken", broken, lambda preview: None, lambda *a: None), pack="test")
		det = released(rule("bank.history", action="todo.broken"), Mode.PROPOSAL)
		evaluated, model = run([det, crosscheck()], None, built=built)
		self.assertEqual(model.questions, [])
		self.assertEqual(codes(evaluated.decision), ["check_failed", "model_step_yields"])

	def test_a_rule_with_a_model_step_that_is_no_cross_check_still_yields_to_a_deterministic_rule(self):
		ordinary = released(
			rule("bank.cross", action=CHOOSE, parameters={}, model_step=ModelStep("party.kind", 1, "choice"))
		)
		self.yields([deterministic(), ordinary], ["mode_proposal", "model_step_yields"])


class NoProposalTest(TestCase):
	def test_without_a_matching_deterministic_rule_a_cross_check_is_a_rule_with_a_model_step_as_any_other(
		self,
	):
		cross = crosscheck(Mode.PROPOSAL)
		evaluated, model = run([cross])
		decision = evaluated.decision
		self.assertEqual(len(model.questions), 1)
		self.assertEqual(dict(model.questions[0].facts_sent)[CANDIDATES], "1: invoice_1, 2: invoice_2")
		self.assertEqual((decision.outcome, decision.rules), (Outcome.PROPOSAL, (cross.ref,)))
		self.assertIsNone(decision.cross_check)
		self.assertIs(decision.facts[confirms_key("choice")], False)

	def test_a_condition_on_the_confirmation_does_not_hold_without_a_proposal(self):
		from automatisierungsbote.core.conditions import Row

		rows = (Row(confirms_key("choice"), "equals", True),)
		decision = run([crosscheck(Mode.PROPOSAL, rows=rows)])[0].decision
		self.assertEqual(decision.outcome, Outcome.NONE)
		self.assertIsNone(decision.cross_check)

	def test_a_cross_check_without_an_answer_adds_no_confirmation(self):
		decision = run([crosscheck(Mode.PROPOSAL)], "not json")[0].decision
		self.assertNotIn(confirms_key("choice"), decision.facts)

	def test_a_fallback_proposal_does_not_yield_to_a_cross_check(self):
		built = registry(fallback=True)
		det = deterministic(Mode.PROPOSAL, key="bank.history")
		evaluated, model = run([det, crosscheck(Mode.PROPOSAL)], built=built)
		self.assertEqual(len(model.questions), 1)
		self.assertNotIn("fallback_yields", codes(evaluated.decision))
		self.assertEqual(evaluated.decision.rules, (det.ref,))
		self.assertEqual(codes(evaluated.decision), ["mode_proposal", "proposal_confirmed"])

	def test_a_fallback_proposal_still_yields_to_a_rule_that_is_no_cross_check(self):
		built = registry(fallback=True)
		other = released(rule("bank.fee", action=CHOOSE, parameters={}), Mode.PROPOSAL)
		built.declare(Action("todo.fee", build_create, lambda preview: None, lambda *a: None), pack="test")
		evaluated, _model = run([deterministic(Mode.PROPOSAL), other], built=built)
		self.assertIn("fallback_yields", codes(evaluated.decision))


class OutcomeTest(TestCase):
	def test_the_evaluation_of_a_confirmed_proposal_takes_the_mode_of_the_cross_check_and_no_fallback_cap(
		self,
	):
		det = deterministic().ref
		before = RuleEvaluation(det, RuleState.RELEASED, Mode.PROPOSAL, Truth.TRUE, fallback=True)
		after = confirmed_by(before, Mode.AUTOMATIC)
		self.assertEqual((after.mode, after.fallback, after.rule), (Mode.AUTOMATIC, False, det))

	def test_what_the_rules_proposed(self):
		ref = deterministic().ref
		proposed = Proposed(ref, CREATE, {"books": BOOKS}, (Reason("mode_proposal"),))
		self.assertEqual(
			(proposed.rule, proposed.action, proposed.reasons), (ref, CREATE, (Reason("mode_proposal"),))
		)
		self.assertEqual(Proposed(ref, CREATE, {}).reasons, ())
