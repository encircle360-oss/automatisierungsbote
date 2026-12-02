"""The trial of a setup on the latest cases: a decided case is asked again from the facts it stored, with another
setup, and nothing is executed. What a trial costs, how a stored decision is read back, and how one case is compared
with what the decision said."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.context import Mode, Setup
from automatisierungsbote.core.questions import Choice, Evidence
from automatisierungsbote.core.registry import PromptTemplate, Reading
from automatisierungsbote.core.setups import Entry
from automatisierungsbote.core.trial import (
	DEFAULT_CASES,
	MAX_CASES,
	SHOWN,
	Old,
	answer_text,
	calls,
	clamp,
	run_case,
)
from automatisierungsbote.records.trial import old_from_json
from automatisierungsbote.tests.test_evaluation import DESCRIPTION, PARTY, REFERENCE, render
from automatisierungsbote.tests.test_evaluation_readings import FIRST, SECOND, SUPPLIER, Script
from automatisierungsbote.tests.test_evaluation_setup import BLOCKS, GUIDANCE, compose, template

OTHER = '{"answer": "other"}'
DECLARED = {block.name: block for block in BLOCKS}
SENT = {PARTY: "Example Supplies Ltd", DESCRIPTION: "Account fee November", REFERENCE: "RE-1"}


def old(**changes) -> Old:
	values = {
		"name": "DEC-1",
		"facts_sent": SENT,
		"answer": {"party_kind": "supplier"},
		"reason": "",
		"setup": {"text_version": 2},
		"booked": "Payment Entry PE-0001",
	}
	return Old(**(values | changes))


def setup_of(**entry) -> Setup:
	return Entry(**entry).resolve(list(DECLARED.values())).setup


def trial(script=None, *, made=None, found=None, setup=None, second=None):
	script = script or Script(FIRST, SUPPLIER)
	models = [(FIRST, script)] + ([(SECOND, second)] if second else [])
	made = made or template()
	return run_case(made, DECLARED, setup or setup_of(), found or old(), models, "party_kind")


class BoundsTest(TestCase):
	def test_the_number_of_cases_is_bounded(self):
		self.assertEqual((DEFAULT_CASES, MAX_CASES), (50, 200))
		for given, expected in (
			(None, 50),
			("many", 50),
			(True, 50),
			(0, 50),
			(-4, 50),
			(1.5, 50),
			(1, 1),
			("20", 20),
			(200, 200),
			(201, 200),
			(10**6, 200),
		):
			with self.subTest(given=given):
				self.assertEqual(clamp(given), expected)

	def test_a_trial_costs_one_call_for_each_case_reading_and_model(self):
		self.assertEqual(calls(50, 1, 1), 50)
		self.assertEqual(calls(50, 2, 2), 200)
		self.assertEqual(calls(0, 2, 2), 0)


class AnswerTextTest(TestCase):
	def test_the_value_of_a_choice_is_its_text_without_the_evidence(self):
		facts = {
			"party_kind": "supplier",
			"party_kind.source": "description",
			"party_kind.quote": "Account fee",
		}
		self.assertEqual(answer_text(facts, "party_kind"), "supplier")

	def test_a_record_is_its_fields_in_a_fixed_order(self):
		facts = {"doc.total": Decimal("119.00"), "doc.number": "RE-1", "doc.lines": ()}
		self.assertEqual(answer_text(facts, "doc"), '{"lines": [], "number": "RE-1", "total": "119"}')

	def test_a_field_that_is_an_object_is_shown_with_its_own_fields(self):
		facts = {"doc.seller": {"name": "Example Supplies", "vat": Decimal("19.0")}}
		self.assertEqual(answer_text(facts, "doc"), '{"seller": {"name": "Example Supplies", "vat": "19"}}')

	def test_no_answer_is_no_text(self):
		self.assertEqual(answer_text({}, "doc"), "")
		self.assertEqual(answer_text(None, "doc"), "")

	def test_a_long_answer_is_cut(self):
		facts = {"doc.text": "x" * 1000}
		text = answer_text(facts, "doc")
		self.assertEqual(len(text), SHOWN)
		self.assertTrue(text.endswith("…"))


def stored_decision(**changes) -> str:
	content = {
		"model_call": {
			"template": "party.kind",
			"template_version": 1,
			"answer": "valid",
			"facts_sent": SENT,
			"answer_facts": {"party_kind": "supplier"},
			"question": {"setup": {"text_version": 2, "blocks": ["kind_party"]}},
			"readings": [],
		}
	}
	content["model_call"].update(changes)
	return json.dumps(content)


class OldTest(TestCase):
	def test_a_decision_is_read_back_with_the_facts_it_sent_and_its_answer(self):
		found = old_from_json("DEC-1", stored_decision(), "Payment Entry PE-0001")
		self.assertEqual(found.name, "DEC-1")
		self.assertEqual(dict(found.facts_sent), SENT)
		self.assertEqual(dict(found.answer), {"party_kind": "supplier"})
		self.assertEqual((found.reason, found.booked), ("", "Payment Entry PE-0001"))
		self.assertEqual(found.setup["text_version"], 2)

	def test_the_values_of_the_facts_come_back_as_the_core_built_them(self):
		sent = {"amount": {"$decimal": "-119"}, "booking_date": {"$date": "2026-05-20"}, "description": "x"}
		found = old_from_json("DEC-1", stored_decision(facts_sent=sent))
		self.assertEqual(
			dict(found.facts_sent),
			{"amount": Decimal("-119"), "booking_date": date(2026, 5, 20), "description": "x"},
		)

	def test_facts_that_cannot_be_restored_are_no_decision_to_read(self):
		found = old_from_json("DEC-1", stored_decision(facts_sent={"amount": {"$unknown": "1"}}))
		self.assertIsNone(found)

	def test_a_decision_without_an_answer_says_why(self):
		reading = {"reading": "text", "reason": "model_answer_invalid"}
		found = old_from_json(
			"DEC-1", stored_decision(answer="no_answer", answer_facts={}, readings=[reading])
		)
		self.assertEqual((dict(found.answer), found.reason), ({}, "model_answer_invalid"))

	def test_a_decision_without_an_answer_and_without_a_reading_has_a_reason_of_its_own(self):
		found = old_from_json("DEC-1", stored_decision(answer="no_answer", answer_facts={}))
		self.assertEqual(found.reason, "no_answer")
		for readings in ("text", [{"reading": "text"}], ["text"]):
			with self.subTest(readings=readings):
				found = old_from_json(
					"DEC-1", stored_decision(answer="no_answer", answer_facts={}, readings=readings)
				)
				self.assertEqual(found.reason, "no_answer")

	def test_a_decision_made_before_setups_has_none(self):
		found = old_from_json("DEC-1", stored_decision(question={}))
		self.assertIsNone(found.setup)

	def test_what_is_no_decision_with_a_call_is_not_read(self):
		for text in (
			None,
			"",
			"{",
			"[]",
			json.dumps({"model_call": None}),
			json.dumps({}),
			stored_decision(facts_sent="text"),
			stored_decision(answer_facts="text"),
			stored_decision(question="text"),
		):
			with self.subTest(text=text):
				self.assertIsNone(old_from_json("DEC-1", text))


class RunCaseTest(TestCase):
	def test_a_case_is_asked_again_from_its_stored_facts_with_the_new_setup(self):
		script = Script(FIRST, SUPPLIER)
		result = trial(script, setup=setup_of(text="Weigh the reference.", blocks={"kind_note": False}))
		prompt = script.questions[0].prompt
		self.assertIn("Weigh the reference.", prompt)
		self.assertIn("kind_party: Example Supplies Ltd", prompt)
		self.assertNotIn("kind_note", prompt)
		self.assertEqual(list(script.questions[0].setup["blocks"]), ["kind_party"])
		self.assertEqual(
			(result.name, result.old_answer, result.new_answer, result.same, result.calls),
			("DEC-1", "supplier", "supplier", True, 1),
		)

	def test_what_was_booked_and_the_old_setup_are_shown_with_the_case(self):
		result = trial()
		self.assertEqual(result.booked, "Payment Entry PE-0001")
		self.assertEqual(result.old_setup_version, 2)
		self.assertEqual(trial(found=old(setup=None)).old_setup_version, None)
		self.assertEqual(trial(found=old(setup={"text_version": "x"})).old_setup_version, None)

	def test_another_answer_is_shown_as_different(self):
		result = trial(Script(FIRST, OTHER))
		self.assertEqual((result.old_answer, result.new_answer, result.same), ("supplier", "other", False))

	def test_a_case_that_had_no_answer_is_never_the_same(self):
		result = trial(found=old(answer={}, reason="model_answer_invalid"))
		self.assertEqual((result.old_answer, result.new_answer, result.same), ("", "supplier", False))

	def test_blocks_the_old_case_never_had_are_not_available(self):
		without = {key: value for key, value in SENT.items() if key != REFERENCE}
		result = trial(found=old(facts_sent=without), setup=setup_of(blocks={"kind_reference": True}))
		self.assertEqual(result.unavailable, ("Reference",))

	def test_a_block_that_cannot_make_its_content_is_not_available_either(self):
		result = trial(setup=setup_of(blocks={"kind_broken": True}))
		self.assertEqual(result.unavailable, ("Broken",))

	def test_blocks_the_old_case_had_are_available(self):
		self.assertEqual(trial().unavailable, ())

	def test_an_answer_that_is_not_valid_is_no_new_answer_with_its_reason(self):
		result = trial(Script(FIRST, '{"answer": "customer"}'))
		self.assertEqual(
			(result.new_answer, result.new_reason, result.same), ("", "model_answer_invalid", False)
		)

	def test_a_failed_call_is_no_new_answer_with_its_reason(self):
		result = trial(Script(FIRST, ("", "model_timeout")))
		self.assertEqual((result.new_answer, result.new_reason), ("", "model_timeout"))

	def test_a_call_that_raises_is_no_new_answer(self):
		def failing(question):
			raise RuntimeError("Example Supplies Ltd")

		result = trial(failing)
		self.assertEqual((result.new_answer, result.new_reason), ("", "model_call_failed"))

	def test_two_models_that_agree_give_one_answer(self):
		first, second = Script(FIRST, SUPPLIER), Script(SECOND, SUPPLIER)
		result = trial(first, second=second)
		self.assertEqual((result.new_answer, result.calls), ("supplier", 2))

	def test_two_models_that_differ_give_no_answer(self):
		result = trial(Script(FIRST, SUPPLIER), second=Script(SECOND, OTHER))
		self.assertEqual((result.new_answer, result.new_reason, result.calls), ("", "readings_disagree", 2))

	def test_only_the_readings_whose_condition_holds_are_asked_again(self):
		readings = (
			Reading("text"),
			Reading("again", when=lambda facts, models: models == 1),
		)
		alone = Script(FIRST, SUPPLIER, SUPPLIER)
		self.assertEqual(trial(alone, made=template(readings=readings)).calls, 2)
		first, second = Script(FIRST, SUPPLIER), Script(SECOND, SUPPLIER)
		self.assertEqual(trial(first, made=template(readings=readings), second=second).calls, 2)

	def test_a_question_that_cannot_be_made_is_no_new_answer_and_asks_nothing(self):
		made = PromptTemplate(
			"party.kind",
			1,
			(PARTY, "candidate_options"),
			render,
			answer=Choice(fact="candidate_options", evidence=Evidence((PARTY,), ("none",))),
			blocks=("kind_party",),
			guidance=GUIDANCE,
			compose=compose,
		)
		script = Script(FIRST)
		result = trial(script, made=made, setup=Setup(blocks=("kind_party",)))
		self.assertEqual(
			(result.new_answer, result.new_reason, result.calls), ("", "model_choices_unknown", 0)
		)
		self.assertEqual(script.questions, [])

	def test_a_replaced_guidance_is_what_is_asked(self):
		script = Script(FIRST, SUPPLIER)
		trial(script, setup=setup_of(text="Only mine.", mode=Mode.REPLACE))
		self.assertNotIn(GUIDANCE, script.questions[0].prompt)
		self.assertIn("Only mine.", script.questions[0].prompt)
