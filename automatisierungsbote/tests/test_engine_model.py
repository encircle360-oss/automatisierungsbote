"""The engine on a site with a rule whose model step asks a bounded question: the model is asked once, through the
adapter, only for a rule that matches and only when the company allows model steps; the question, the raw answer,
the model and the duration are recorded with the decision, which verifies; no valid answer leaves a proposal with
the reason; the log holds none of it; shadow decisions feed the hit-rate gate with the defaults of a model step,
which a change of the model or the rule starts from zero; and handling a proposal never asks the model again.

A local stub transport stands in for the model: no test reaches a model or any other service."""

import json
import logging
import os
from datetime import timedelta
from unittest import mock

import frappe

from automatisierungsbote import decisions, engine, flow_adapter, reports, rules, site_registry
from automatisierungsbote.core.gate import GateVerdict
from automatisierungsbote.tests import pack
from automatisierungsbote.tests.helpers import (
	COMPANY,
	OTHER_COMPANY,
	as_user,
	make_flow_model,
	site_guard,
	user,
)
from automatisierungsbote.tests.test_engine import (
	DECISION,
	MARKER,
	EngineTestCase,
	codes,
	decisions_about,
	fee_text,
	transaction,
	transaction_rule,
)
from automatisierungsbote.tests.test_flow_adapter import StubTransport

setUpModule, tearDownModule = site_guard()

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

# Invented values that must never reach the log.
INVENTED_DESCRIPTION = "Kontofuehrung Quorvex Musterbank"
INVENTED_ANSWER = '{"answer": "Quorvex Zinsen"}'
MARKUP = '<img src=x onerror=alert(1)>{"answer": "fee"}'


class ModelStepTestCase(EngineTestCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("DocType", flow_adapter.FLOW_MODEL):
			self.skipTest("this Frappe has no Flow module")
		self.model = make_flow_model()
		self.identity = f"{self.model} (custom/example-model-1)"
		self.settings(model_steps_allowed=1, model=self.model)
		self.transport = self.stub(StubTransport('{"answer": "fee"}'))
		patcher = mock.patch.object(flow_adapter, "_logger", return_value=engine._logger())
		patcher.start()
		self.addCleanup(patcher.stop)

	def stub(self, transport: StubTransport) -> StubTransport:
		patcher = mock.patch.object(flow_adapter, "completion", side_effect=transport)
		patcher.start()
		self.addCleanup(patcher.stop)
		return transport

	def model_rule(self, mode: str = "Proposal", **changes):
		values = {"prompt_template": pack.TRANSACTION_TEMPLATE, "template_version": 1, "answer_as": "kind"}
		return transaction_rule(mode, **(values | changes))

	def evaluate(self, name: str, generation: int = 1) -> str | None:
		return engine.evaluate("Bank Transaction", name, generation)

	def decision(self, record: str):
		return frappe.get_doc(DECISION, record)


class AskTest(ModelStepTestCase):
	def test_a_valid_answer_is_recorded_with_the_question_and_becomes_a_fact(self):
		self.model_rule("Proposal")
		name = transaction()
		record = self.evaluate(name)
		doc = self.decision(record)
		self.assertEqual((doc.outcome, doc.mode, doc.executed), ("Proposal", "Proposal", 0))
		self.assertEqual([reason["code"] for reason in json.loads(doc.reasons)], ["mode_proposal"])
		description = frappe.db.get_value("Bank Transaction", name, "description")
		self.assertEqual(
			(doc.prompt_template, doc.template_version, doc.model, doc.model_answer, doc.raw_answer),
			(pack.TRANSACTION_TEMPLATE, 1, self.identity, "Valid", '{"answer": "fee"}'),
		)
		self.assertGreaterEqual(doc.duration_ms, 0)
		self.assertEqual(json.loads(doc.facts_sent), {pack.DESCRIPTION: description})
		self.assertEqual(json.loads(doc.facts)["kind"], "fee")
		self.assertEqual(json.loads(doc.preview)["kind"], "fee")
		call = json.loads(doc.canonical_json)["model_call"]
		self.assertEqual(
			call["question"],
			{"kind": "classification", "allowed": list(pack.KINDS), "max_tokens": 512, "timeout_seconds": 30},
		)
		self.assertEqual(call["answer_facts"], {"kind": "fee"})
		self.assertTrue(decisions.verify(record)["valid"])
		(request,) = self.transport.requests
		self.assertIn(description, request["messages"][1]["content"])
		self.assertIn('"fee", "other"', request["messages"][0]["content"])
		self.assertIn(record, [row.name for row in decisions.open_proposals(COMPANY, limit=1000)])

	def test_the_model_is_asked_once_per_decision_and_never_for_a_rule_that_does_not_match(self):
		self.model_rule("Proposal")
		name = transaction()
		self.evaluate(name)
		self.assertIsNone(self.evaluate(name))
		self.assertEqual(len(self.transport.requests), 1)
		other = transaction(description=f"Interest {MARKER['value']}")
		self.evaluate(other)
		self.assertEqual(len(self.transport.requests), 1)
		(row,) = decisions_about(other)
		self.assertEqual(row.outcome, "None")

	def test_each_invalid_answer_is_no_answer_and_a_proposal_with_the_reason(self):
		self.model_rule("Proposal")
		for text, problem in (
			('{"answer": "interest"}', "answer_not_allowed"),
			("fee", "answer_not_json"),
			('{"answer": "fee", "why": "the text"}', "answer_keys"),
			("", "answer_empty"),
			(MARKUP, "answer_not_json"),
		):
			with self.subTest(text=text):
				self.stub(StubTransport(text))
				record = self.evaluate(transaction())
				doc = self.decision(record)
				self.assertEqual(
					(doc.outcome, doc.mode, doc.model_answer), ("Proposal", "Proposal", "No Answer")
				)
				reasons = json.loads(doc.reasons)
				self.assertEqual(
					[reason["code"] for reason in reasons], ["model_no_answer", "model_answer_invalid"]
				)
				self.assertEqual(reasons[1]["detail"], problem)
				self.assertEqual(doc.raw_answer or "", text)
				self.assertNotIn("kind", json.loads(doc.facts))
				self.assertTrue(decisions.verify(record)["valid"])

	def test_markup_in_an_answer_is_stored_verbatim(self):
		self.model_rule("Proposal")
		self.stub(StubTransport(MARKUP))
		record = self.evaluate(transaction())
		self.assertEqual(frappe.db.get_value(DECISION, record, "raw_answer"), MARKUP)
		self.assertEqual(json.loads(self.decision(record).canonical_json)["model_call"]["raw_answer"], MARKUP)
		self.assertTrue(decisions.verify(record)["valid"])

	def test_a_timeout_or_an_error_of_the_provider_is_no_answer_with_the_reason(self):
		self.model_rule("Proposal")
		for error, failure in (
			(flow_adapter.ModelTimeout(), ["model_timeout", "model_provider_waiting"]),
			(RuntimeError(INVENTED_DESCRIPTION), ["model_provider_error"]),
		):
			with self.subTest(failure=failure):
				self.stub(StubTransport(error=error))
				doc = self.decision(self.evaluate(transaction()))
				self.assertEqual(codes(doc), ["model_no_answer", *failure])
				self.assertEqual(
					(doc.model_answer, doc.raw_answer or "", doc.model), ("No Answer", "", self.identity)
				)
				self.assertNotIn(INVENTED_DESCRIPTION, doc.reasons)

	def test_an_answer_cut_at_the_length_limit_is_no_answer_and_recorded_as_it_came(self):
		self.model_rule("Proposal")
		self.stub(StubTransport(error=flow_adapter.AnswerTruncated('{"answer": "fe')))
		record = self.evaluate(transaction())
		doc = self.decision(record)
		self.assertEqual((doc.outcome, doc.model_answer), ("Proposal", "No Answer"))
		self.assertEqual(codes(doc), ["model_no_answer", "model_answer_truncated"])
		self.assertEqual(doc.raw_answer, '{"answer": "fe')
		self.assertNotIn("kind", json.loads(doc.facts))
		question = json.loads(doc.canonical_json)["model_call"]["question"]
		self.assertEqual((question["max_tokens"], question["timeout_seconds"]), (512, 30))
		self.assertTrue(decisions.verify(record)["valid"])

	def test_a_disabled_model_is_not_asked(self):
		self.model_rule("Proposal")
		frappe.db.set_value("Flow Model", self.model, "enabled", 0)
		doc = self.decision(self.evaluate(transaction()))
		self.assertEqual(codes(doc), ["model_no_answer", "model_disabled"])
		self.assertEqual(self.transport.requests, [])

	def test_without_the_company_allowing_model_steps_the_model_is_not_asked(self):
		self.model_rule("Proposal")
		self.settings(model_steps_allowed=0)
		doc = self.decision(self.evaluate(transaction()))
		self.assertEqual(codes(doc), ["model_no_answer", "model_steps_not_allowed"])
		self.assertEqual(self.transport.requests, [])

	def test_without_the_flow_module_model_steps_get_no_answer_and_everything_else_works(self):
		self.model_rule("Proposal")
		interest = f"Interest {MARKER['value']}"
		transaction_rule(
			"Shadow",
			conditions=[
				{"condition_group": 1, "fact": pack.DESCRIPTION, "operator": "starts with", "value": interest}
			],
		)
		with mock.patch.object(flow_adapter, "available", return_value=False):
			asking = self.decision(self.evaluate(transaction()))
			other = transaction(description=interest)
			self.evaluate(other)
		(plain,) = decisions_about(other)
		self.assertEqual(codes(asking), ["model_no_answer", "flow_missing"])
		self.assertEqual(asking.model, self.model)
		self.assertEqual((plain.outcome, plain.mode), ("Certain", "Shadow"))
		self.assertEqual(self.transport.requests, [])

	def test_a_rule_with_a_model_step_yields_to_a_deterministic_rule(self):
		self.model_rule("Proposal")
		deterministic = transaction_rule("Proposal")
		doc = self.decision(self.evaluate(transaction()))
		self.assertEqual((doc.outcome, doc.rule), ("Proposal", deterministic.name))
		self.assertEqual(codes(doc), ["mode_proposal", "model_step_yields"])
		self.assertFalse(doc.prompt_template)
		self.assertEqual(self.transport.requests, [])

	def test_the_log_holds_no_prompt_fact_or_answer(self):
		root = logging.getLogger()
		root.addHandler(self.log)
		self.addCleanup(root.removeHandler, self.log)
		self.model_rule("Proposal")
		self.evaluate(transaction(description=f"{fee_text()} {INVENTED_DESCRIPTION}"))
		self.stub(StubTransport(INVENTED_ANSWER))
		self.evaluate(transaction(description=f"{fee_text()} {INVENTED_DESCRIPTION}"))
		self.assertIn("model_asked", self.log.events())
		self.assertIn("decided", self.log.events())
		for line in self.log.lines:
			for value in (INVENTED_DESCRIPTION, "Quorvex", "Zinsen", "What kind", '"answer"'):
				with self.subTest(line=line, value=value):
					self.assertNotIn(value, line)


class HandlingTest(ModelStepTestCase):
	def test_confirm_and_change_use_the_stored_answer_and_never_ask_the_model(self):
		self.model_rule("Proposal")
		first, second = self.evaluate(transaction()), self.evaluate(transaction())
		asked = len(self.transport.requests)
		with (
			mock.patch.object(flow_adapter, "ask", side_effect=AssertionError("the model was asked")) as ask,
			mock.patch.object(pack, "build", wraps=pack.build) as build,
		):
			self.use_registry(pack.engine_registry())
			with as_user(user("manager")):
				decisions.confirm(first)
				decisions.change(second, '{"priority": "High"}')
		self.assertEqual((ask.call_count, len(self.transport.requests)), (0, asked))
		self.assertEqual(frappe.db.get_value(DECISION, first, "executed"), 1)
		self.assertEqual(frappe.db.get_value(DECISION, second, "executed"), 1)
		(call,) = build.call_args_list
		self.assertEqual(call.args[0]["kind"], "fee")
		self.assertEqual(call.args[1]["rule"]["answer_as"], "kind")

	def recheck(self) -> tuple[int, int]:
		"""The second look of the sweep at every open decision of the company, so also at those of this test."""
		return engine._recheck_company(site_registry.registry(), COMPANY, limit=100000)

	def test_the_sweep_never_asks_the_model_again_and_leaves_a_decision_with_a_model_step_to_a_person(self):
		self.model_rule("Proposal")
		name = transaction()
		record = self.evaluate(name)
		asked = len(self.transport.requests)

		def provide_again(document):
			return {**pack.provide_transaction(document), pack.DESCRIPTION: f"{document.description} again"}

		self.use_registry(pack.engine_registry(provide_transaction=provide_again))
		with mock.patch.object(flow_adapter, "ask", side_effect=AssertionError("the model was asked")) as ask:
			self.recheck()
		self.assertEqual((ask.call_count, len(self.transport.requests)), (0, asked))
		self.assertEqual([row.name for row in decisions_about(name)], [record])

	def test_a_document_whose_rule_with_a_model_step_applies_only_now_is_left_to_a_person(self):
		reference = f"RE-{MARKER['value']}"
		self.model_rule(
			"Proposal",
			conditions=[
				{
					"condition_group": 1,
					"fact": pack.DESCRIPTION,
					"operator": "starts with",
					"value": fee_text(),
				},
				{"condition_group": 1, "fact": pack.AMOUNT, "operator": "equals", "value": "7.5"},
				{"condition_group": 1, "fact": pack.REFERENCE, "operator": "equals", "value": reference},
			],
		)
		name = transaction()
		self.evaluate(name)
		(first,) = decisions_about(name)
		self.assertEqual(
			(first.outcome, self.decision(first.name).prompt_template or None), ("Candidate", None)
		)
		asked = len(self.transport.requests)
		frappe.db.set_value("Bank Transaction", name, "reference_number", reference)
		with mock.patch.object(flow_adapter, "ask", side_effect=AssertionError("the model was asked")) as ask:
			self.recheck()
		self.assertEqual((ask.call_count, len(self.transport.requests)), (0, asked))
		self.assertEqual(len(decisions_about(name)), 1)
		with as_user(user("manager")), mock.patch.object(engine, "_enqueue_after_commit") as scheduled:
			engine.reevaluate("Bank Transaction", name)
		scheduled.assert_called_once_with("Bank Transaction", name, 2)
		self.evaluate(name, 2)
		self.assertEqual(len(self.transport.requests), asked + 1)


class GateTest(ModelStepTestCase):
	def shadow_decisions(self, count: int) -> list[str]:
		"""Shadow decisions that a person agreed with: each with the ToDo the comparer compares it with."""
		records = []
		for _index in range(count):
			name = transaction()
			record = self.evaluate(name)
			preview = json.loads(frappe.db.get_value(DECISION, record, "preview"))
			frappe.get_doc(
				{
					"doctype": "ToDo",
					"description": f"{preview['description']}: {preview['note']}",
					"reference_type": "Bank Transaction",
					"reference_name": name,
				}
			).insert(ignore_permissions=True)
			records.append(record)
		engine._compare_pending(site_registry.registry(), 1000)
		for record in records:
			self.assertEqual(frappe.db.get_value(DECISION, record, "shadow_agreement"), "Agreed")
		return records

	def test_shadow_decisions_feed_the_gate_with_the_defaults_of_a_model_step(self):
		rule = self.model_rule("Shadow")
		self.shadow_decisions(3)
		self.stub(StubTransport('{"answer": "interest"}'))
		self.shadow_decisions(1)
		verdict = rules.gate_verdict(rule)
		self.assertEqual((verdict.counted, verdict.agreed, verdict.ignored, verdict.passed), (3, 3, 0, False))
		reasons = {reason.code: reason.detail for reason in verdict.reasons}
		self.assertEqual(reasons["too_few_decisions"], "3 of 50")
		subject = rules.gate_subject(rule)
		self.assertEqual(
			(subject.template, subject.template_version, subject.model),
			(pack.TRANSACTION_TEMPLATE, 1, self.identity),
		)

	def test_another_model_or_another_rule_version_starts_from_zero(self):
		rule = self.model_rule("Shadow")
		self.shadow_decisions(2)
		self.assertEqual(rules.gate_verdict(rule).counted, 2)
		self.settings(model=make_flow_model())
		verdict = rules.gate_verdict(rule)
		self.assertEqual((verdict.counted, verdict.ignored), (0, 2))
		self.settings(model=self.model)
		frappe.db.set_value("Flow Model", self.model, "model_id", "custom/example-model-2")
		self.assertEqual(rules.gate_verdict(rule).counted, 0)
		frappe.db.set_value("Flow Model", self.model, "model_id", "custom/example-model-1")
		self.assertEqual(rules.gate_verdict(rule).counted, 2)
		with as_user(user("manager")):
			amended = frappe.get_doc("Automation Rule", rules.amend(rule.name))
			amended.parameters = json.dumps({"description": "Book the fee again", "priority": "Medium"})
			amended.save()
			amended.submit()
		self.assertNotEqual(amended.content_hash, rule.content_hash)
		self.assertEqual(rules.gate_verdict(frappe.get_doc("Automation Rule", amended.name)).counted, 0)

	def test_a_second_model_starts_the_count_from_zero_and_removing_it_brings_the_old_count_back(self):
		rule = self.model_rule("Shadow")
		self.shadow_decisions(2)
		self.assertEqual(rules.gate_verdict(rule).counted, 2)
		self.settings(second_model=make_flow_model(model_id="custom/example-model-2"))
		verdict = rules.gate_verdict(rule)
		self.assertEqual((verdict.counted, verdict.ignored), (0, 2))
		self.settings(second_model=None)
		self.assertEqual(rules.gate_verdict(rule).counted, 2)


class ByModel:
	"""Stands in for the call of the model: answers by the model the request names, and records each request."""

	def __init__(self, **answers: str):
		self.answers = answers
		self.requests: list[dict] = []

	def __call__(self, kwargs):
		self.requests.append(dict(kwargs))
		for part, text in self.answers.items():
			if part in str(kwargs["model"]):
				return flow_adapter.Completion(text)
		raise AssertionError(f"no answer for {kwargs['model']}")


class TwoModelsTest(ModelStepTestCase):
	def setUp(self):
		super().setUp()
		self.second = make_flow_model(model_id="custom/example-model-2")
		self.second_identity = f"{self.second} (custom/example-model-2)"
		self.settings(second_model=self.second)
		self.both = " + ".join(sorted((self.identity, self.second_identity)))

	def test_both_models_are_asked_and_agreeing_answers_are_recorded_as_readings(self):
		self.model_rule("Proposal")
		self.stub(ByModel(**{"example-model-1": '{"answer": "fee"}', "example-model-2": '{"answer": "fee"}'}))
		record = self.evaluate(transaction())
		doc = self.decision(record)
		self.assertEqual((doc.model_answer, doc.model), ("Valid", self.both))
		self.assertEqual(json.loads(doc.facts)["kind"], "fee")
		readings = json.loads(doc.canonical_json)["model_call"]["readings"]
		self.assertEqual(
			[(item["reading"], item["model"], item["answer"]) for item in readings],
			[("text", self.identity, "valid"), ("text", self.second_identity, "valid")],
		)
		self.assertTrue(decisions.verify(record)["valid"])

	def test_models_that_choose_differently_leave_a_proposal_with_the_reason(self):
		self.model_rule("Proposal")
		self.stub(
			ByModel(**{"example-model-1": '{"answer": "fee"}', "example-model-2": '{"answer": "other"}'})
		)
		record = self.evaluate(transaction())
		doc = self.decision(record)
		self.assertEqual((doc.outcome, doc.model_answer), ("Proposal", "No Answer"))
		reasons = json.loads(doc.reasons)
		self.assertEqual([reason["code"] for reason in reasons], ["model_no_answer", "readings_disagree"])
		self.assertEqual(reasons[1]["detail"], "text#1 vs text#2: answer")
		self.assertNotIn("kind", json.loads(doc.facts))
		self.assertTrue(decisions.verify(record)["valid"])

	def test_a_second_model_that_cannot_be_asked_leaves_no_answer(self):
		self.model_rule("Proposal")
		frappe.db.set_value("Flow Model", self.second, "enabled", 0)
		doc = self.decision(self.evaluate(transaction()))
		self.assertEqual(codes(doc), ["model_no_answer", "model_disabled"])
		self.assertEqual(doc.model, self.both)

	def test_stored_readings_are_used_again_by_a_new_evaluation_without_asking_a_model(self):
		self.model_rule("Proposal")
		transport = self.stub(
			ByModel(**{"example-model-1": '{"answer": "fee"}', "example-model-2": '{"answer": "fee"}'})
		)
		name = transaction()
		first = self.decision(self.evaluate(name))
		self.assertEqual(len(transport.requests), 2)
		with mock.patch.object(flow_adapter, "ask", side_effect=AssertionError("the model was asked")):
			again = self.decision(self.evaluate(name, 2))
		self.assertEqual(len(transport.requests), 2)
		self.assertEqual((again.generation, again.model_answer, again.model), (2, "Valid", self.both))
		self.assertEqual(
			json.loads(again.canonical_json)["model_call"]["readings"],
			[item | {"reused": True} for item in json.loads(first.canonical_json)["model_call"]["readings"]],
		)
		self.assertTrue(decisions.verify(again.name)["valid"])

	def test_the_gate_counts_per_set_of_models_and_one_model_is_counted_as_before(self):
		rule = self.model_rule("Shadow")
		self.assertEqual(rules.gate_subject(rule).model, self.both)
		self.settings(second_model=None)
		self.assertEqual(rules.gate_subject(rule).model, self.identity)
		self.settings(model=self.second, second_model=self.model)
		self.assertEqual(rules.gate_subject(rule).model, self.both)


def verdict(passed: bool) -> GateVerdict:
	return GateVerdict(passed, 50, 50, 0, None, None, ())


class UnprovenModelsTest(ModelStepTestCase):
	"""A rule with a model step in the mode Automatic executes only while the hit-rate gate is met for its rule
	version, template version and set of models; otherwise the case counts as a shadow decision."""

	def gate(self, passed: bool):
		return mock.patch.object(rules, "gate_verdict", return_value=verdict(passed))

	def test_a_rule_whose_models_have_no_record_is_held_and_its_case_counts_for_the_gate_as_shadow(self):
		self.model_rule("Automatic")
		with self.gate(False):
			record = self.evaluate(transaction())
		doc = self.decision(record)
		self.assertEqual((doc.outcome, doc.mode, doc.executed), ("Certain", "Shadow", 0))
		reasons = json.loads(doc.reasons)
		self.assertEqual(reasons[-1], {"code": "gate_not_met_for_models", "detail": self.identity})
		self.assertEqual(doc.model_answer, "Valid")
		self.assertTrue(decisions.verify(record)["valid"])

	def test_a_rule_whose_models_meet_the_gate_executes(self):
		self.settings(automatic_allowed=1)
		self.model_rule("Automatic")
		with self.gate(True):
			doc = self.decision(self.evaluate(transaction()))
		self.assertEqual((doc.outcome, doc.mode, doc.executed), ("Certain", "Automatic", 1))
		self.assertNotIn("gate_not_met_for_models", codes(doc))

	def test_a_gate_that_cannot_be_read_holds_the_rule(self):
		self.model_rule("Automatic")
		with mock.patch.object(rules, "gate_verdict", side_effect=RuntimeError("broken")):
			doc = self.decision(self.evaluate(transaction()))
		self.assertEqual((doc.mode, doc.executed), ("Shadow", 0))
		self.assertIn("gate_not_met_for_models", codes(doc))

	def test_the_gate_is_read_once_for_a_set_of_models_and_again_when_the_set_changes(self):
		made = self.model_rule("Automatic")
		with self.gate(True) as read:
			self.assertTrue(engine._proven(made))
			self.assertTrue(engine._proven(made))
			self.assertEqual(read.call_count, 1)
			self.settings(second_model=make_flow_model(model_id="custom/example-model-2"))
			self.assertTrue(engine._proven(made))
			self.assertTrue(engine._proven(made))
			self.assertEqual(read.call_count, 2)

	def test_replacing_the_model_holds_a_rule_that_was_proven_for_the_old_one(self):
		self.settings(automatic_allowed=1)
		self.model_rule("Automatic")
		first = rules.gate_subject
		with mock.patch.object(
			rules, "gate_verdict", side_effect=lambda doc: verdict(first(doc).model == self.identity)
		):
			self.assertEqual(self.decision(self.evaluate(transaction())).executed, 1)
			self.settings(model=make_flow_model(model_id="custom/example-model-9"))
			doc = self.decision(self.evaluate(transaction()))
		self.assertEqual((doc.mode, doc.executed), ("Shadow", 0))
		self.assertIn("gate_not_met_for_models", codes(doc))

	def test_a_rule_without_a_model_step_is_not_held(self):
		self.settings(automatic_allowed=1)
		plain = transaction_rule("Automatic")
		with mock.patch.object(engine, "_proven", wraps=engine._proven) as asked:
			doc = self.decision(self.evaluate(transaction()))
		self.assertEqual((doc.mode, doc.executed), ("Automatic", 1))
		self.assertNotIn(plain.name, [call.args[0].name for call in asked.call_args_list])

	def test_the_register_counts_the_decisions_that_were_held(self):
		made = self.model_rule("Automatic")
		with self.gate(False):
			self.evaluate(transaction())
			self.evaluate(transaction())
		statistics = reports._statistics(COMPANY, [made.name])
		self.assertEqual(statistics[made.name]["held"], 2)


def missed(company, start):
	return frappe.qb.from_(frappe.qb.DocType("Bank Transaction"))


class Unreachable(Exception):
	"""What a provider that cannot be reached raises, by the status of its answer: unavailable, rate limited."""

	def __init__(self, status_code: int = 503):
		super().__init__("no available accounts")
		self.status_code = status_code


class Flaky:
	"""A provider that fails the first `failures` calls with `error` and answers every later one."""

	def __init__(self, failures: int, error: Exception | None = None, text: str = '{"answer": "fee"}'):
		self.failures, self.error, self.text = failures, error or Unreachable(), text
		self.requests: list[dict] = []

	def __call__(self, kwargs):
		self.requests.append(dict(kwargs))
		if len(self.requests) <= self.failures:
			raise self.error
		return flow_adapter.Completion(self.text)


class ProviderOutageTest(ModelStepTestCase):
	"""A provider that cannot be reached for a while: the case waits and the sweep tries it again, with a growing
	wait and a bounded number of attempts, and once they are spent it is a hold a person sees, which one action tries
	again for every such case."""

	def setUp(self):
		super().setUp()
		self.model_rule("Proposal")

	def later(self, minutes: int):
		return frappe.utils.now_datetime() + timedelta(minutes=minutes)

	def retried(self, minutes: int) -> list[tuple]:
		with self.scheduled() as scheduled:
			engine._retry_provider(COMPANY, now=self.later(minutes))
		return scheduled

	def test_a_case_waits_for_the_provider_and_is_answered_when_it_is_back(self):
		transport = self.stub(Flaky(2))
		name = transaction()
		first = self.decision(self.evaluate(name))
		self.assertEqual(
			codes(first), ["model_no_answer", "model_provider_unavailable", "model_provider_waiting"]
		)
		waiting = json.loads(first.reasons)[-1]["detail"]
		self.assertTrue(waiting.startswith("attempt 1 of 6, next at "))
		self.assertEqual(self.retried(5), [])
		self.assertEqual(self.retried(16), [("Bank Transaction", name, 2)])
		second = self.decision(self.evaluate(name, 2))
		self.assertTrue(json.loads(second.reasons)[-1]["detail"].startswith("attempt 2 of 6"))
		self.assertEqual(self.retried(16), [])
		self.assertEqual(self.retried(31), [("Bank Transaction", name, 3)])
		third = self.decision(self.evaluate(name, 3))
		self.assertEqual((third.model_answer, codes(third)), ("Valid", ["mode_proposal"]))
		self.assertEqual(len(transport.requests), 3)
		self.assertEqual(self.retried(600), [])

	def test_a_provider_that_never_answers_ends_in_a_hold_that_one_action_tries_again(self):
		self.stub(Flaky(99, Unreachable(429)))
		name = transaction()
		for generation in range(1, 7):
			doc = self.decision(self.evaluate(name, generation))
		self.assertEqual(codes(doc)[-1], "model_provider_exhausted")
		self.assertTrue(json.loads(doc.reasons)[-1]["detail"].startswith("6 attempts, the last at "))
		self.assertEqual(self.retried(24 * 60), [])
		with as_user(user("manager")):
			health = engine.health(COMPANY)
		self.assertEqual((health["waiting_for_provider"], health["provider_given_up"]), (0, 1))
		self.assertEqual(health["last_provider_error"]["code"], "model_provider_unavailable")
		with as_user(user("manager")), self.scheduled() as scheduled:
			self.assertEqual(engine.retry_model_provider(COMPANY), {"scheduled": 1})
		self.assertEqual(scheduled, [("Bank Transaction", name, 7)])
		self.stub(Flaky(0))
		again = self.decision(self.evaluate(name, 7))
		self.assertEqual(again.model_answer, "Valid")
		with as_user(user("reviewer")), self.assertRaises(frappe.PermissionError):
			engine.retry_model_provider(COMPANY)

	def test_in_a_mixed_batch_only_the_cases_the_provider_failed_wait(self):
		answered, unreachable, refused = transaction(), transaction(), transaction()
		self.stub(Flaky(0))
		self.evaluate(answered)
		self.stub(Flaky(1))
		self.evaluate(unreachable)
		self.stub(StubTransport(error=RuntimeError("refused")))
		self.evaluate(refused)
		self.assertEqual(self.retried(16), [("Bank Transaction", unreachable, 2)])
		with as_user(user("manager")):
			health = engine.health(COMPANY)
		self.assertEqual((health["waiting_for_provider"], health["provider_given_up"]), (1, 0))
		self.assertEqual(health["last_provider_error"]["code"], "model_provider_error")
		with as_user(user("manager")):
			swept = engine.run_sweep(COMPANY)
		self.assertIn("retried", swept)

	def test_a_case_moved_to_another_company_waits_there_and_only_that_company_tries_it_again(self):
		self.use_registry(
			pack.engine_registry(
				company_of=lambda document: document.flags.get("rerouted_to") or document.company,
				missed=missed,
				reroute=lambda facts: OTHER_COMPANY,
			)
		)
		values = {
			"evaluation_enabled": 1,
			"evaluate_from": "2020-01-01",
			"model_steps_allowed": 1,
			"model": self.model,
		}
		if frappe.db.exists("Automation Company Settings", OTHER_COMPANY):
			self.settings(OTHER_COMPANY, **values)
		else:
			frappe.get_doc(
				{
					"doctype": "Automation Company Settings",
					"company": OTHER_COMPANY,
					"acting_user": user("acting"),
				}
				| values
			).insert(ignore_permissions=True)
		self.model_rule("Proposal", company=OTHER_COMPANY)
		self.stub(Flaky(9))
		name = transaction()
		doc = self.decision(self.evaluate(name))
		self.assertEqual((doc.company, codes(doc)[-1]), (OTHER_COMPANY, "model_provider_waiting"))
		with self.scheduled() as scheduled:
			engine._retry_provider(COMPANY, now=self.later(16))
		self.assertEqual(scheduled, [])
		with self.scheduled() as scheduled:
			engine._retry_provider(OTHER_COMPANY, now=self.later(16))
		self.assertEqual(scheduled, [("Bank Transaction", name, 2)])
		again = self.decision(self.evaluate(name, 2))
		self.assertEqual(
			(again.company, json.loads(again.reasons)[-1]["detail"][:12]), (OTHER_COMPANY, "attempt 2 of")
		)
