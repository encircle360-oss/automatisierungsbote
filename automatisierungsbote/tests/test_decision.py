"""The decision record: an immutable value with a canonical form and a duplicate key per subject and generation,
whose logged form carries ids and classes only."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.decision import (
	DECISION_FORMAT,
	CrossCheck,
	Decision,
	InvalidDecision,
	ModelCall,
	Origin,
	ReadingRecord,
	StoredCall,
	Subject,
)
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.outcome import ModelAnswer, Outcome, RuleEvaluation, derive_outcome
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import RuleRef

FEES = RuleRef("bank.fees", 2, "a" * 64)
SUBJECT = Subject("Bank Transaction", "ACC-BTN-2026-00001")
# Invented values that stand for what must never reach a log.
PERSONAL = ("Erika Mustermann", "DE00123456780000000001", "12.50", "Rechnung RE-1")
FACTS = {"counterparty_name": PERSONAL[0], "counterparty_iban": PERSONAL[1], "amount": Decimal(PERSONAL[2])}
CHECKS = (
	CheckResult("amount_matches", True, Reason("amount_matches", f"{PERSONAL[2]} = {PERSONAL[2]}")),
	CheckResult("not_stopped", False, Reason("counterparty_stopped", PERSONAL[0])),
)
CALL = ModelCall(
	template="account_choice",
	template_version=2,
	model="local-model",
	facts_sent={"description": PERSONAL[3]},
	raw_answer=f'{{"account": "4970", "why": "{PERSONAL[3]}"}}',
	answer="valid",
	duration_ms=850,
)


def decision(**changes) -> Decision:
	verdict = derive_outcome(
		[RuleEvaluation(FEES, RuleState.RELEASED, Mode.AUTOMATIC, Truth.TRUE, checks=CHECKS)],
		automatic_allowed=True,
	)
	values = {
		"facts": FACTS,
		"checks": CHECKS,
		"preview": {
			"lines": [{"account": "4970", "debit": Decimal("12.50")}],
			"posting_date": date(2026, 1, 31),
		},
		"model_call": CALL,
	}
	return Decision.from_verdict(SUBJECT, 1, verdict, **(values | changes))


class DecisionTest(TestCase):
	def test_a_decision_records_the_verdict_and_what_it_rests_on(self):
		recorded = decision()
		self.assertEqual(
			(recorded.outcome, recorded.mode, recorded.execute), (Outcome.PROPOSAL, Mode.PROPOSAL, False)
		)
		self.assertEqual(recorded.rules, (FEES,))
		self.assertEqual(recorded.reasons, (Reason("check_failed", "not_stopped"),))
		self.assertEqual(recorded.facts["amount"], Decimal("12.50"))

	def test_a_decision_is_immutable(self):
		recorded = decision()
		with self.assertRaises(AttributeError):
			recorded.outcome = Outcome.CERTAIN  # type: ignore[misc]
		with self.assertRaises(TypeError):
			recorded.facts["amount"] = Decimal(0)  # type: ignore[index]
		with self.assertRaises(TypeError):
			recorded.model_call.facts_sent["description"] = ""  # type: ignore[index, union-attr]

	def test_the_duplicate_key_is_per_subject_and_generation(self):
		self.assertEqual(decision().duplicate_key, "Bank Transaction:ACC-BTN-2026-00001:1")
		later = Decision.from_verdict(SUBJECT, 2, derive_outcome([], automatic_allowed=True), facts={})
		self.assertEqual(later.duplicate_key, "Bank Transaction:ACC-BTN-2026-00001:2")
		self.assertEqual(Subject("Bank Transaction", "a:b").key, "Bank Transaction:a:b")

	def test_the_canonical_form_is_stable_and_complete(self):
		recorded = decision()
		self.assertEqual(recorded.canonical_json(), decision().canonical_json())
		self.assertEqual(recorded.digest(), decision(facts=dict(reversed(FACTS.items()))).digest())
		self.assertNotEqual(recorded.digest(), decision(model_call=None).digest())
		content = recorded.content()
		self.assertEqual(content["format"], DECISION_FORMAT)
		self.assertEqual(content["rules"], [{"key": "bank.fees", "version": 2, "hash": "a" * 64}])
		self.assertEqual(content["model_call"]["raw_answer"], CALL.raw_answer)
		self.assertEqual(content["checks"][1]["detail"], PERSONAL[0])
		self.assertIn('"$decimal":"12.5"', recorded.canonical_json())
		self.assertIsNone(decision(model_call=None).content()["model_call"])

	def test_the_canonical_form_holds_the_question_and_the_facts_the_answer_added(self):
		self.assertEqual(DECISION_FORMAT, 4)
		call = ModelCall(
			template="account_choice",
			template_version=2,
			model="local-model (custom/local-1)",
			facts_sent={"description": PERSONAL[3]},
			raw_answer='{"answer": "4970"}',
			answer="valid",
			duration_ms=850,
			question={"kind": "choice", "allowed": ["4970", "4980"]},
			answer_facts={"account": "4970"},
		)
		content = decision(model_call=call).content()["model_call"]
		self.assertEqual(content["question"], {"kind": "choice", "allowed": ("4970", "4980")})
		self.assertEqual(content["answer_facts"], {"account": "4970"})
		self.assertEqual((CALL.question, CALL.answer_facts), ({}, {}))
		self.assertNotEqual(decision(model_call=call).digest(), decision().digest())
		other = ModelCall(
			**{name: getattr(call, name) for name in call.__dataclass_fields__} | {"question": {}}
		)
		self.assertNotEqual(decision(model_call=call).digest(), decision(model_call=other).digest())
		with self.assertRaises(TypeError):
			call.answer_facts["account"] = "1200"  # type: ignore[index]
		for value in PERSONAL:
			self.assertNotIn(value, repr(call))

	def test_nothing_personal_reaches_the_logged_form(self):
		recorded = decision()
		logged = recorded.log_fields()
		self.assertEqual(
			logged,
			{
				"decision": "Bank Transaction:ACC-BTN-2026-00001:1",
				"outcome": "proposal",
				"mode": "proposal",
				"execute": "no",
				"rules": "bank.fees@2",
				"checks": "amount_matches=passed,not_stopped=failed",
				"reasons": "check_failed",
				"model_step": "account_choice@2",
				"model_answer": "valid",
			},
		)
		for text in (str(logged), repr(recorded), str(recorded), repr(CALL), repr(CHECKS)):
			for value in PERSONAL:
				with self.subTest(value=value):
					self.assertNotIn(value, text)
		without_model = decision(model_call=None).log_fields()
		self.assertNotIn("model_step", without_model)
		executed = Decision.from_verdict(
			SUBJECT,
			1,
			derive_outcome([RuleEvaluation(FEES, "released", "automatic", "true")], automatic_allowed=True),
			facts={},
		)
		self.assertEqual(executed.log_fields()["execute"], "yes")


SHOWN = {
	"result": {"doctype": "Journal Entry", "name": "ACC-JV-2026-00001"},
	"shown": {"candidates": [], "chosen": None, "preview_digest": "c" * 64},
}


class ByHandTest(TestCase):
	"""A decision a person took: the voucher a person posted or assigned for a document by hand, outside the rules."""

	def by_hand(self, **changes) -> Decision:
		values = {"facts": FACTS, "preview": SHOWN} | changes
		return Decision.by_hand(SUBJECT, 3, **values)

	def test_it_rests_on_no_rule_and_executes_nothing(self):
		recorded = self.by_hand()
		self.assertEqual(recorded.origin, Origin.PERSON)
		self.assertEqual(
			(recorded.outcome, recorded.mode, recorded.execute, recorded.rules, recorded.checks),
			(Outcome.NONE, Mode.OFF, False, (), ()),
		)
		self.assertEqual(recorded.reasons, (Reason("recorded_by_hand"),))
		self.assertIsNone(recorded.model_call)
		more = self.by_hand(reasons=(Reason("fact_provider_failed", "bank.transaction"),))
		self.assertEqual(
			more.reasons, (Reason("recorded_by_hand"), Reason("fact_provider_failed", "bank.transaction"))
		)

	def test_its_canonical_form_names_its_origin_and_that_of_a_rule_stays_as_it_was(self):
		recorded = self.by_hand()
		content = recorded.content()
		self.assertEqual(content["origin"], "person")
		self.assertEqual(content["format"], DECISION_FORMAT)
		self.assertEqual(content["preview"]["result"]["name"], "ACC-JV-2026-00001")
		self.assertNotIn("origin", decision().content())
		self.assertEqual(decision().origin, Origin.RULE)
		self.assertNotEqual(recorded.digest(), self.by_hand(facts={}).digest())
		self.assertEqual(recorded.log_fields()["origin"], "person")
		self.assertNotIn("origin", decision().log_fields())
		for value in PERSONAL:
			self.assertNotIn(value, repr(recorded))

	def test_a_decision_by_hand_has_what_a_person_saw_and_nothing_of_a_rule(self):
		base = self.by_hand()
		fields = {name: getattr(base, name) for name in base.__dataclass_fields__}
		wrong = (
			{"preview": None},
			{"rules": (FEES,)},
			{"checks": CHECKS},
			{"model_call": CALL},
			{"outcome": Outcome.PROPOSAL},
			{"mode": Mode.PROPOSAL},
			{"reasons": ()},
			{"reasons": (Reason("check_failed"),)},
		)
		for changes in wrong:
			with self.subTest(changes=changes), self.assertRaises(InvalidDecision):
				Decision(**(fields | changes))
		with self.assertRaises(ValueError):
			Decision(**(fields | {"origin": "machine"}))


class InvalidTest(TestCase):
	def test_a_subject_has_a_document_type_without_a_colon_and_a_name(self):
		for arguments in (("", "x"), ("Bank:Transaction", "x"), ("Bank Transaction", " "), (None, "x")):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidDecision):
				Subject(*arguments)

	def test_a_malformed_decision_is_refused(self):
		wrong = (
			{"subject": "Bank Transaction"},
			{"generation": 0},
			{"generation": True},
			{"execute": True},
			{"execute": 1},
			{"rules": [FEES]},
			{"rules": ("bank.fees",)},
			{"checks": ("passed",)},
			{"reasons": (Reason("x"), "y")},
			{"facts": None},
			{"facts": {"amount": 12.5}},
			{"preview": {"debit": 1.5}},
			{"model_call": "account_choice"},
		)
		base = decision()
		for changes in wrong:
			fields = {name: getattr(base, name) for name in base.__dataclass_fields__} | changes
			with self.subTest(changes=changes), self.assertRaises(InvalidDecision):
				Decision(**fields)
		with self.assertRaises(ValueError):
			Decision(
				**({name: getattr(base, name) for name in base.__dataclass_fields__} | {"outcome": "maybe"})
			)

	def test_a_malformed_model_call_is_refused(self):
		base = {
			"template": "account_choice",
			"template_version": 1,
			"model": "local-model",
			"facts_sent": {},
			"raw_answer": "",
			"answer": ModelAnswer.NO_ANSWER,
			"duration_ms": 0,
		}
		self.assertEqual(ModelCall(**base).answer, ModelAnswer.NO_ANSWER)
		wrong = (
			{"template": "Account"},
			{"template_version": 0},
			{"model": " "},
			{"raw_answer": None},
			{"duration_ms": -1},
			{"duration_ms": 1.5},
			{"facts_sent": [("a", 1)]},
			{"question": [("kind", "choice")]},
			{"answer_facts": {"amount": 1.5}},
		)
		for changes in wrong:
			with self.subTest(changes=changes), self.assertRaises(InvalidDecision):
				ModelCall(**(base | changes))


READING = ReadingRecord(
	name="text",
	model="local-model (custom/local-1)",
	duration_ms=850,
	answer="valid",
	raw_answer='{"answer": "4970"}',
)

READING_CUT = ReadingRecord(
	name="image",
	model="other-model (custom/other-1)",
	duration_ms=1200,
	answer="no_answer",
	raw_answer='{"answer": "49',
	reason="model_answer_truncated",
	detail="cut",
	repairs=("dropped_key.x", "placeholder.date"),
)


class ReadingRecordTest(TestCase):
	def test_a_model_call_without_readings_holds_an_empty_list(self):
		self.assertEqual(CALL.readings, ())
		self.assertEqual(decision().content()["model_call"]["readings"], [])

	def test_every_reading_of_a_call_is_kept_in_the_canonical_form_in_order(self):
		cut = READING_CUT
		call = ModelCall(
			**{name: getattr(CALL, name) for name in CALL.__dataclass_fields__} | {"readings": [READING, cut]}
		)
		self.assertEqual(call.readings, (READING, cut))
		kept = decision(model_call=call).content()["model_call"]["readings"]
		self.assertEqual(
			kept,
			[
				{
					"reading": "text",
					"model": "local-model (custom/local-1)",
					"duration_ms": 850,
					"answer": "valid",
					"reason": "",
					"detail": "",
					"raw_answer": '{"answer": "4970"}',
					"repairs": [],
				},
				{
					"reading": "image",
					"model": "other-model (custom/other-1)",
					"duration_ms": 1200,
					"answer": "no_answer",
					"reason": "model_answer_truncated",
					"detail": "cut",
					"raw_answer": '{"answer": "49',
					"repairs": ["dropped_key.x", "placeholder.date"],
				},
			],
		)
		self.assertNotEqual(decision(model_call=call).digest(), decision().digest())

	def test_a_reading_keeps_the_tokens_the_provider_reported_and_whether_it_was_read_again(self):
		counted = ReadingRecord("text", "local-model", 850, "valid", "{}", tokens_in=1200, tokens_out=80)
		content = counted.content()
		self.assertEqual((content["tokens_in"], content["tokens_out"]), (1200, 80))
		self.assertNotIn("reused", content)
		self.assertEqual(
			set(READING.content()),
			{"reading", "model", "duration_ms", "answer", "reason", "detail", "raw_answer", "repairs"},
		)
		again = ReadingRecord("text", "local-model", 850, "valid", "{}", reused=True)
		self.assertIs(again.content()["reused"], True)
		self.assertNotIn("tokens_in", again.content())
		call = ModelCall(
			**{name: getattr(CALL, name) for name in CALL.__dataclass_fields__}
			| {"readings": [counted, again]}
		)
		stored = StoredCall.from_json(canonical_json(decision(model_call=call).content()))
		self.assertEqual(stored.readings, (counted, again))
		for changes in ({"tokens_in": -1}, {"tokens_out": 2.5}, {"tokens_in": False}, {"reused": 1}):
			with self.subTest(changes=changes), self.assertRaises(InvalidDecision):
				ReadingRecord("text", "local-model", 850, "valid", "{}", **changes)

	def test_the_raw_answers_and_the_repairs_of_a_reading_never_reach_its_representation(self):
		self.assertNotIn("4970", repr(READING))
		self.assertNotIn("cut", repr(READING_CUT))

	def test_a_malformed_reading_is_refused(self):
		base = {
			"name": "text",
			"model": "local-model",
			"duration_ms": 0,
			"answer": "valid",
			"raw_answer": "",
		}
		self.assertEqual(ReadingRecord(**base).answer, ModelAnswer.VALID)
		wrong = (
			{"name": "Text"},
			{"model": " "},
			{"duration_ms": -1},
			{"duration_ms": 1.5},
			{"raw_answer": None},
			{"reason": "model_timeout"},
			{"answer": "no_answer"},
			{"answer": "no_answer", "reason": "Model Timeout"},
			{"answer": "no_answer", "reason": "model_timeout", "detail": None},
			{"repairs": "dropped_key.x"},
			{"repairs": (1,)},
		)
		for changes in wrong:
			with self.subTest(changes=changes), self.assertRaises(InvalidDecision):
				ReadingRecord(**(base | changes))

	def test_the_readings_of_a_model_call_are_reading_records(self):
		for readings in ("text", ({"reading": "text"},), 5):
			with self.subTest(readings=readings), self.assertRaises(InvalidDecision):
				ModelCall(
					**{name: getattr(CALL, name) for name in CALL.__dataclass_fields__}
					| {"readings": readings}
				)


class StoredCallTest(TestCase):
	def call(self, **changes):
		base = {name: getattr(CALL, name) for name in CALL.__dataclass_fields__}
		return ModelCall(**(base | {"facts_sent": {"amount": Decimal("12.50"), "text": "x"}} | changes))

	def stored(self, call):
		return StoredCall.from_json(decision(model_call=call).canonical_json())

	def test_the_requests_sent_before_a_call_are_written_only_where_there_are_some_and_never_read_again(self):
		bare = json.loads(decision(model_call=self.call()).canonical_json())["model_call"]
		self.assertNotIn("sent_before", bare)
		call = self.call(readings=(READING,), sent_before=[READING_CUT])
		written = json.loads(decision(model_call=call).canonical_json())["model_call"]
		self.assertEqual(len(written["sent_before"]), 1)
		self.assertEqual(self.stored(call).readings, (READING,))
		for wrong in ("x", [object()]):
			with self.subTest(sent_before=wrong), self.assertRaises(InvalidDecision):
				self.call(sent_before=wrong)
		with self.assertRaises(InvalidDecision):
			self.call(text_version=2)

	def test_the_readings_and_the_facts_sent_of_a_stored_decision_are_read_back_as_they_were_written(self):
		call = self.call(readings=(READING, READING_CUT))
		found = self.stored(call)
		self.assertEqual((found.template, found.template_version), ("account_choice", 2))
		self.assertEqual(found.facts_sent, canonical_json(call.facts_sent))
		self.assertEqual(found.readings, (READING, READING_CUT))

	def test_a_decision_of_the_earlier_form_with_a_valid_answer_has_one_text_reading(self):
		content = json.loads(decision(model_call=self.call()).canonical_json())
		del content["model_call"]["readings"]
		found = StoredCall.from_json(json.dumps(content))
		self.assertEqual(
			found.readings,
			(ReadingRecord("text", "local-model", 850, ModelAnswer.VALID, CALL.raw_answer),),
		)

	def test_a_decision_of_the_earlier_form_without_a_valid_answer_has_no_reading_to_reuse(self):
		content = json.loads(decision(model_call=self.call(answer="no_answer")).canonical_json())
		del content["model_call"]["readings"]
		self.assertEqual(StoredCall.from_json(json.dumps(content)).readings, ())

	def test_what_is_no_stored_model_call_is_none(self):
		good = json.loads(decision(model_call=self.call()).canonical_json())
		broken = {**good, "model_call": {**good["model_call"], "readings": [{"reading": "Text"}]}}
		odd = {**good, "model_call": {**good["model_call"], "facts_sent": 5}}
		for text in (
			decision(model_call=None).canonical_json(),
			"not json",
			"[]",
			None,
			json.dumps({"model_call": 3}),
			json.dumps({"model_call": {}}),
			json.dumps(broken),
			json.dumps(odd),
		):
			with self.subTest(text=text):
				self.assertIsNone(StoredCall.from_json(text))


CHECKER = RuleRef("bank.cross", 1, "c" * 64)
CROSSED = CrossCheck(FEES, CHECKER, True, (Reason("mode_proposal"),), {"action": "bank.candidate_choice"})


class CrossCheckTest(TestCase):
	def test_a_decision_without_a_cross_check_has_none_in_its_canonical_form(self):
		self.assertNotIn("cross_check", decision().content())
		self.assertNotIn("cross_check", decision().log_fields())

	def test_a_decision_records_both_rules_with_the_proposal_the_rules_left(self):
		crossed = decision(cross_check=CROSSED)
		self.assertEqual(
			crossed.content()["cross_check"],
			{
				"proposal": {"key": "bank.fees", "version": 2, "hash": "a" * 64},
				"check": {"key": "bank.cross", "version": 1, "hash": "c" * 64},
				"confirmed": True,
				"proposal_reasons": [{"code": "mode_proposal", "detail": ""}],
				"check_preview": {"action": "bank.candidate_choice"},
			},
		)
		self.assertEqual(json.loads(crossed.canonical_json())["cross_check"]["confirmed"], True)
		self.assertNotEqual(crossed.digest(), decision().digest())
		self.assertEqual(crossed.log_fields()["cross_check"], "confirmed")
		unconfirmed = decision(cross_check=CrossCheck(FEES, CHECKER, False))
		self.assertEqual(unconfirmed.log_fields()["cross_check"], "not_confirmed")
		self.assertIsNone(unconfirmed.content()["cross_check"]["check_preview"])

	def test_a_cross_check_is_well_formed_or_refused(self):
		wrong = (
			{"proposal": "bank.fees"},
			{"check": None},
			{"confirmed": 1},
			{"proposal_reasons": [Reason("x")]},
			{"proposal_reasons": ("x",)},
			{"check_preview": [("a", 1)]},
		)
		values = {"proposal": FEES, "check": CHECKER, "confirmed": True}
		for changes in wrong:
			with self.subTest(changes=changes), self.assertRaises(InvalidDecision):
				CrossCheck(**(values | changes))

	def test_the_cross_check_of_a_decision_is_one_and_never_of_a_decision_by_hand(self):
		base = decision()
		fields = {name: getattr(base, name) for name in base.__dataclass_fields__}
		with self.assertRaises(InvalidDecision):
			Decision(**(fields | {"cross_check": "bank.cross"}))
		with self.assertRaises(InvalidDecision):
			Decision(
				subject=SUBJECT,
				generation=1,
				outcome=Outcome.NONE,
				mode=Mode.OFF,
				execute=False,
				rules=(),
				facts={},
				checks=(),
				reasons=(Reason("recorded_by_hand"),),
				preview={"x": "y"},
				origin=Origin.PERSON,
				cross_check=CROSSED,
			)
