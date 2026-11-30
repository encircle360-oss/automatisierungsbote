"""The bounded question of a model step: the three kinds of question a template declares, the request built from
them, and the strict reading of an answer, which accepts exactly one of the allowed values or the declared structure
and nothing else."""

import json
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from unittest import TestCase

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.questions import (
	ANSWER_LIMIT,
	MAX_TOKENS,
	MAX_TOKENS_LIMIT,
	TIMEOUT_LIMIT,
	TIMEOUT_SECONDS,
	VALUE_LIMIT,
	VALUES_LIMIT,
	Choice,
	Classification,
	Extraction,
	Field,
	InvalidQuestion,
	Question,
	QuestionKind,
	RawAnswer,
	Reading,
	allowed_values,
	answer_fact_types,
	read_answer,
)

LABELS = ("transfer", "invoice_payment", "fee", "other")
INVOICE = Extraction(
	(
		Field("number", FactType.CODE, max_length=20),
		Field("amount", FactType.NUMBER, minimum=Decimal("0.01"), maximum=Decimal(10000), places=2),
		Field("due", FactType.DATE, required=False, earliest=date(2026, 1, 1), latest=date(2027, 12, 31)),
		Field("note", FactType.TEXT, required=False, max_length=30),
		Field("paid", FactType.BOOLEAN, required=False),
	)
)


def classification(**changes) -> Question:
	values = {
		"template": "bank.row_kind",
		"template_version": 1,
		"kind": QuestionKind.CLASSIFICATION,
		"facts_sent": {"description": "Account fee November"},
		"prompt": "What kind of row is this?",
		"allowed": LABELS,
	}
	return Question(**(values | changes))


def choice(**changes) -> Question:
	return classification(kind=QuestionKind.CHOICE, allowed=("4970", "4980 Bank fees"), **changes)


def extraction(**changes) -> Question:
	return classification(kind=QuestionKind.EXTRACTION, allowed=(), fields=INVOICE.fields, **changes)


def answer(**values) -> str:
	return json.dumps(values)


class DeclarationTest(TestCase):
	def test_a_choice_takes_its_values_from_one_parameter_or_one_fact(self):
		self.assertEqual(Choice(parameter="accounts").kind, QuestionKind.CHOICE)
		self.assertEqual(Choice(fact="open_invoices").fact, "open_invoices")
		for arguments in ({}, {"parameter": "a", "fact": "b"}, {"parameter": "Accounts"}, {"fact": ""}):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidQuestion):
				Choice(**arguments)

	def test_a_classification_has_at_least_two_distinct_plain_labels(self):
		self.assertEqual(Classification(list(LABELS)).labels, LABELS)
		self.assertEqual(Classification(LABELS).kind, QuestionKind.CLASSIFICATION)
		for labels in (
			"fee",
			("fee",),
			("fee", "fee"),
			("fee", "Bank Fee"),
			tuple(f"l{n}" for n in range(201)),
		):
			with self.subTest(labels=labels), self.assertRaises(InvalidQuestion):
				Classification(labels)

	def test_an_extraction_has_distinct_typed_fields_with_bounds_that_fit_their_type(self):
		self.assertEqual(Extraction([Field("number", "code")]).fields, (Field("number", FactType.CODE),))
		self.assertEqual(INVOICE.kind, QuestionKind.EXTRACTION)
		for fields in ("number", (), ("number",), (Field("a", "code"), Field("a", "text"))):
			with self.subTest(fields=fields), self.assertRaises(InvalidQuestion):
				Extraction(fields)
		wrong = (
			{"name": "invoice.number"},
			{"name": 7},
			{"type": "list"},
			{"required": 1},
			{"max_length": 0},
			{"max_length": True},
			{"minimum": Decimal(1)},
			{"places": 2},
			{"earliest": date(2026, 1, 1)},
			{"type": "number", "minimum": 1},
			{"type": "number", "maximum": Decimal("NaN")},
			{"type": "number", "places": -1},
			{"type": "number", "minimum": Decimal(2), "maximum": Decimal(1)},
			{"type": "date", "latest": datetime(2026, 1, 1)},
			{"type": "date", "earliest": "2026-01-01"},
			{"type": "date", "earliest": date(2026, 2, 1), "latest": date(2026, 1, 1)},
		)
		for changes in wrong:
			with self.subTest(changes=changes), self.assertRaises(InvalidQuestion):
				Field(**({"name": "number", "type": "code"} | changes))

	def test_a_field_records_only_the_bounds_it_has(self):
		self.assertEqual(
			[item.form() for item in INVOICE.fields],
			[
				{"name": "number", "type": "code", "required": True, "max_length": 20},
				{
					"name": "amount",
					"type": "number",
					"required": True,
					"minimum": Decimal("0.01"),
					"maximum": Decimal(10000),
					"places": 2,
				},
				{
					"name": "due",
					"type": "date",
					"required": False,
					"earliest": date(2026, 1, 1),
					"latest": date(2027, 12, 31),
				},
				{"name": "note", "type": "text", "required": False, "max_length": 30},
				{"name": "paid", "type": "boolean", "required": False},
			],
		)

	def test_a_valid_answer_adds_facts_under_the_name_the_rule_gives_it(self):
		self.assertEqual(answer_fact_types(Classification(LABELS), "row_kind"), {"row_kind": FactType.CODE})
		self.assertEqual(
			answer_fact_types(Choice(parameter="accounts"), "account"), {"account": FactType.CODE}
		)
		self.assertEqual(
			answer_fact_types(INVOICE, "invoice"),
			{
				"invoice.number": FactType.CODE,
				"invoice.amount": FactType.NUMBER,
				"invoice.due": FactType.DATE,
				"invoice.note": FactType.TEXT,
				"invoice.paid": FactType.BOOLEAN,
			},
		)


class AllowedValuesTest(TestCase):
	def test_the_allowed_values_are_a_list_of_distinct_texts(self):
		self.assertEqual(allowed_values(["4970", "4980"]), ("4970", "4980"))
		self.assertEqual(allowed_values(("RE-2026-0001",)), ("RE-2026-0001",))
		self.assertEqual(
			len(allowed_values(["x" * VALUE_LIMIT] + [str(n) for n in range(1, VALUES_LIMIT)])), 200
		)
		for value in (
			None,
			"4970",
			{"4970": 1},
			[],
			["4970", "4970"],
			["4970", 4980],
			[""],
			[" 4970"],
			["x" * (VALUE_LIMIT + 1)],
			[str(n) for n in range(VALUES_LIMIT + 1)],
		):
			with self.subTest(value=value):
				self.assertIsNone(allowed_values(value))


class QuestionTest(TestCase):
	def test_a_question_holds_what_is_asked_read_only(self):
		question = classification()
		self.assertIsInstance(question.facts_sent, MappingProxyType)
		limits = {"max_tokens": 512, "timeout_seconds": 30}
		self.assertEqual(question.form(), {"kind": "classification", "allowed": list(LABELS)} | limits)
		self.assertEqual(choice().form(), {"kind": "choice", "allowed": ["4970", "4980 Bank fees"]} | limits)
		self.assertEqual(
			extraction().form(),
			{"kind": "extraction", "fields": [item.form() for item in INVOICE.fields]} | limits,
		)
		self.assertNotIn("Account fee", repr(question))
		self.assertNotIn("What kind", repr(question))

	def test_a_malformed_question_is_refused(self):
		wrong = (
			{"template": "Row Kind"},
			{"template_version": 0},
			{"kind": "guess"},
			{"prompt": " "},
			{"prompt": None},
			{"facts_sent": [("a", 1)]},
			{"facts_sent": {"amount": 1.5}},
			{"allowed": ()},
			{"allowed": ("fee", "fee")},
			{"fields": INVOICE.fields},
			{"kind": QuestionKind.EXTRACTION},
			{"kind": QuestionKind.EXTRACTION, "fields": INVOICE.fields},
			{"max_tokens": 0},
			{"max_tokens": MAX_TOKENS_LIMIT + 1},
			{"max_tokens": True},
			{"max_tokens": "512"},
			{"timeout_seconds": 0},
			{"timeout_seconds": TIMEOUT_LIMIT + 1},
			{"timeout_seconds": 1.5},
		)
		for changes in wrong:
			with self.subTest(changes=changes), self.assertRaises((InvalidQuestion, ValueError)):
				classification(**changes)

	def test_a_question_carries_the_limits_of_its_call(self):
		self.assertEqual(
			(MAX_TOKENS, TIMEOUT_SECONDS, MAX_TOKENS_LIMIT, TIMEOUT_LIMIT), (512, 30, 32768, 120)
		)
		self.assertEqual((classification().max_tokens, classification().timeout_seconds), (512, 30))
		question = classification(max_tokens=MAX_TOKENS_LIMIT, timeout_seconds=TIMEOUT_LIMIT)
		self.assertEqual((question.form()["max_tokens"], question.form()["timeout_seconds"]), (32768, 120))
		self.assertEqual((classification(max_tokens=1, timeout_seconds=1).max_tokens), 1)

	def test_the_instructions_name_the_only_answers_accepted(self):
		text = classification().instructions()
		self.assertIn("exactly one JSON object and nothing else", text)
		self.assertIn('the one key "answer", whose value is exactly one of these labels', text)
		self.assertIn(json.dumps(list(LABELS)), text)
		self.assertIn("exactly one of these values", choice().instructions())
		self.assertEqual(
			extraction().instructions().splitlines()[1:],
			[
				"The object has exactly these keys:",
				'- "number": required, a string of at most 20 characters',
				'- "amount": required, a JSON number with at most 2 decimal places, at least 0.01, at most 10000',
				'- "due": optional, a date as a string YYYY-MM-DD, not before 2026-01-01, not after 2027-12-31',
				'- "note": optional, a string of at most 30 characters',
				'- "paid": optional, true or false',
				"Write null for an optional key the record does not state. Never guess a value.",
			],
		)
		bare = classification(
			kind=QuestionKind.EXTRACTION,
			allowed=(),
			fields=(Field("amount", FactType.NUMBER), Field("due", FactType.DATE)),
		)
		self.assertIn('"amount": required, a JSON number\n', bare.instructions())
		self.assertIn('"due": required, a date as a string YYYY-MM-DD\n', bare.instructions())

	def test_the_messages_are_the_instructions_and_then_the_prompt(self):
		question = classification()
		self.assertEqual(
			question.messages(),
			[
				{"role": "system", "content": question.instructions()},
				{"role": "user", "content": "What kind of row is this?"},
			],
		)

	def test_the_schema_of_the_answer_is_closed(self):
		self.assertEqual(
			classification().json_schema(),
			{
				"type": "object",
				"properties": {"answer": {"type": "string", "enum": list(LABELS)}},
				"required": ["answer"],
				"additionalProperties": False,
			},
		)
		self.assertEqual(
			extraction().json_schema(),
			{
				"type": "object",
				"properties": {
					"number": {"type": "string"},
					"amount": {"type": "number"},
					"due": {"type": ["string", "null"]},
					"note": {"type": ["string", "null"]},
					"paid": {"type": ["boolean", "null"]},
				},
				"required": ["number", "amount", "due", "note", "paid"],
				"additionalProperties": False,
			},
		)


class RawAnswerTest(TestCase):
	def test_a_raw_answer_names_the_model_the_duration_and_a_failure_by_code(self):
		raw = RawAnswer('{"answer": "fee"}', "example-model (custom/example-1)", 120)
		self.assertEqual(raw.failure, "")
		self.assertNotIn("fee", repr(raw))
		self.assertEqual(RawAnswer("", "example-model", 0, "model_timeout").failure, "model_timeout")
		cut = RawAnswer('{"answer": "fe', "example-model", 900, "model_answer_truncated")
		self.assertEqual((cut.text, cut.failure), ('{"answer": "fe', "model_answer_truncated"))
		for arguments in (
			(None, "m", 1),
			("", " ", 1),
			("", None, 1),
			("", "m", -1),
			("", "m", 1.5),
			("", "m", True),
			("", "m", 1, "Timeout!"),
		):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidQuestion):
				RawAnswer(*arguments)


class ReadChoiceTest(TestCase):
	def test_a_label_or_a_value_from_the_allowed_set_is_valid(self):
		reading = read_answer(classification(), answer(answer="fee"), "row_kind")
		self.assertEqual(
			(reading.valid, dict(reading.facts), reading.problem), (True, {"row_kind": "fee"}, "")
		)
		self.assertIsInstance(reading.facts, MappingProxyType)
		self.assertEqual(
			dict(read_answer(choice(), answer(answer="4980 Bank fees"), "account").facts),
			{"account": "4980 Bank fees"},
		)

	def test_the_whole_text_is_the_object_and_one_fenced_block_is_taken_off(self):
		for text in (
			'  {"answer": "fee"}\n',
			'```json\n{"answer": "fee"}\n```',
			'```\n{"answer": "fee"}\n  ```',
		):
			with self.subTest(text=text):
				self.assertTrue(read_answer(classification(), text, "row_kind").valid)

	def test_anything_else_is_no_valid_answer(self):
		cases = {
			"": "answer_empty",
			"   ": "answer_empty",
			"fee": "answer_not_json",
			'The answer is {"answer": "fee"}': "answer_not_json",
			'{"answer": "fee"} because it is a fee': "answer_not_json",
			'```json\n{"answer": "fee"}\n```\nIt is a fee.': "answer_not_json",
			'{"answer": "fee", "answer": "other"}': "answer_not_json",
			'{"answer": NaN}': "answer_not_json",
			"[" * 100000 + "]" * 100000: "answer_too_long",
			"[" * 5000 + "]" * 5000: "answer_not_an_object",
			'["fee"]': "answer_not_an_object",
			'"fee"': "answer_not_an_object",
			"{}": "answer_keys",
			'{"answer": "fee", "why": "the text says so"}': "answer_keys",
			'{"label": "fee"}': "answer_keys",
			'{"answer": "Fee"}': "answer_not_allowed",
			'{"answer": " fee"}': "answer_not_allowed",
			'{"answer": "interest"}': "answer_not_allowed",
			'{"answer": ["fee"]}': "answer_not_allowed",
			'{"answer": 4970}': "answer_not_allowed",
		}
		for text, problem in cases.items():
			with self.subTest(text=text[:60]):
				reading = read_answer(classification(), text, "row_kind")
				self.assertEqual((reading.valid, reading.facts, reading.problem), (False, None, problem))
		for text in (None, 42, b'{"answer": "fee"}'):
			with self.subTest(text=text):
				self.assertEqual(read_answer(classification(), text, "row_kind").problem, "answer_empty")
		self.assertEqual(len("x" * ANSWER_LIMIT), ANSWER_LIMIT)
		self.assertEqual(
			read_answer(choice(), answer(answer="4990"), "account").problem, "answer_not_allowed"
		)

	def test_markup_in_an_answer_is_only_an_answer_that_is_not_allowed(self):
		reading = read_answer(classification(), '{"answer": "<img src=x onerror=alert(1)>"}', "row_kind")
		self.assertEqual(reading, Reading(None, "answer_not_allowed"))


class ReadExtractionTest(TestCase):
	def test_typed_fields_within_their_bounds_are_valid_and_numbers_are_exact(self):
		reading = read_answer(
			extraction(),
			'{"number": "RE-2026-0015", "amount": 1250.50, "due": "2026-12-01", "note": null, "paid": false}',
			"invoice",
		)
		self.assertTrue(reading.valid)
		self.assertEqual(
			dict(reading.facts),
			{
				"invoice.number": "RE-2026-0015",
				"invoice.amount": Decimal("1250.50"),
				"invoice.due": date(2026, 12, 1),
				"invoice.paid": False,
			},
		)
		self.assertNotIsInstance(reading.facts["invoice.amount"], float)
		whole = read_answer(extraction(), '{"number": "7", "amount": 12}', "invoice")
		self.assertEqual(dict(whole.facts), {"invoice.number": "7", "invoice.amount": Decimal(12)})
		self.assertEqual(
			read_answer(extraction(), '{"number": "7", "amount": 1E+3}', "invoice").facts["invoice.amount"],
			Decimal(1000),
		)

	def test_a_field_that_is_missing_of_another_type_or_out_of_bounds_is_no_valid_answer(self):
		cases = {
			'{"amount": 12}': "field_missing.number",
			'{"number": null, "amount": 12}': "field_missing.number",
			'{"number": "7", "amount": 12, "currency": "EUR"}': "answer_keys",
			'{"number": 7, "amount": 12}': "field_invalid.number",
			'{"number": " ", "amount": 12}': "field_invalid.number",
			'{"number": "' + "7" * 21 + '", "amount": 12}': "field_out_of_bounds.number",
			'{"number": "7", "amount": "12.00"}': "field_invalid.amount",
			'{"number": "7", "amount": true}': "field_invalid.amount",
			'{"number": "7", "amount": 12.005}': "field_out_of_bounds.amount",
			'{"number": "7", "amount": 0}': "field_out_of_bounds.amount",
			'{"number": "7", "amount": 10000.01}': "field_out_of_bounds.amount",
			'{"number": "7", "amount": 1e999999999}': "field_out_of_bounds.amount",
			'{"number": "7", "amount": 12, "due": "01.12.2026"}': "field_invalid.due",
			'{"number": "7", "amount": 12, "due": "20261201"}': "field_invalid.due",
			'{"number": "7", "amount": 12, "due": "2026-02-30"}': "field_invalid.due",
			'{"number": "7", "amount": 12, "due": 20261201}': "field_invalid.due",
			'{"number": "7", "amount": 12, "due": "2025-12-31"}': "field_out_of_bounds.due",
			'{"number": "7", "amount": 12, "due": "2028-01-01"}': "field_out_of_bounds.due",
			'{"number": "7", "amount": 12, "paid": "no"}': "field_invalid.paid",
			'{"number": "7", "amount": 12, "note": "\\ud800"}': "answer_not_exact",
		}
		for text, problem in cases.items():
			with self.subTest(text=text[:70]):
				self.assertEqual(read_answer(extraction(), text, "invoice"), Reading(None, problem))

	def test_an_extraction_with_only_optional_fields_needs_one_of_them(self):
		optional = classification(
			kind=QuestionKind.EXTRACTION, allowed=(), fields=(Field("note", FactType.TEXT, required=False),)
		)
		self.assertEqual(read_answer(optional, '{"note": null}', "invoice").problem, "answer_empty")
		self.assertEqual(read_answer(optional, "{}", "invoice").problem, "answer_empty")
		self.assertTrue(read_answer(optional, '{"note": "Paid in cash"}', "invoice").valid)
		self.assertEqual(read_answer(extraction(), "[]", "invoice").problem, "answer_not_an_object")

	def test_a_number_beyond_what_the_core_stores_exactly_is_no_valid_answer(self):
		unbounded = classification(
			kind=QuestionKind.EXTRACTION, allowed=(), fields=(Field("amount", FactType.NUMBER),)
		)
		self.assertEqual(
			read_answer(unbounded, '{"amount": 1e999999999}', "invoice").problem, "answer_not_exact"
		)
		self.assertTrue(read_answer(unbounded, '{"amount": -12.5}', "invoice").valid)
