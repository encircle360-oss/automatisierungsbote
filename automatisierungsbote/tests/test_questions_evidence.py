"""The choice with evidence and the question with images: how a template declares them, what the question records of
them, how the quote of an answer is checked against the fact it names, and how the images go into the message."""

import hashlib
import json
from unittest import TestCase

from automatisierungsbote.core.fact_types import FactType
from automatisierungsbote.core.questions import (
	EVIDENCE_QUOTE_LIMIT,
	IMAGES_LIMIT,
	Choice,
	Evidence,
	Image,
	InvalidQuestion,
	Question,
	QuestionKind,
	Reading,
	answer_fact_types,
	images_of,
	read_answer,
)

ROW = "Invoice RE-2026-0042 for  the\nmonthly support, Quorvex Musterfirma GmbH"
COUNTERPARTY = "Quorvex Musterfirma GmbH"
EVIDENCE = Evidence(("row_text", "counterparty"), none=("none",))
PNG = b"\x89PNG\r\n\x1a\ninvented page one"
JPEG = b"\xff\xd8\xffinvented page two"


def evidenced(**changes) -> Question:
	values = {
		"template": "bank.candidate_choice",
		"template_version": 1,
		"kind": QuestionKind.CHOICE,
		"facts_sent": {"row_text": ROW, "counterparty": COUNTERPARTY, "amount": 12},
		"prompt": "Which candidate is the row about?",
		"allowed": ("1", "2", "none"),
		"evidence": EVIDENCE,
	}
	return Question(**(values | changes))


def reply(**values) -> str:
	return json.dumps(values)


def read(**values) -> Reading:
	return read_answer(evidenced(), reply(**values), "pick")


class EvidenceDeclarationTest(TestCase):
	def test_a_choice_may_declare_evidence_with_the_facts_it_may_quote_and_the_values_that_need_none(self):
		choice = Choice(fact="options", evidence=EVIDENCE)
		self.assertEqual(choice.evidence.sources, ("row_text", "counterparty"))
		self.assertEqual(choice.evidence.none, ("none",))
		self.assertIsNone(Choice(parameter="accounts").evidence)
		self.assertEqual(Evidence(["row_text"]).none, ())
		self.assertEqual(Evidence(["row_text"], ["none", "n"]).none, ("none", "n"))
		self.assertEqual(
			EVIDENCE.form(),
			{"sources": ["row_text", "counterparty"], "none": ["none"], "quote_limit": 200},
		)
		self.assertEqual(EVIDENCE_QUOTE_LIMIT, 200)

	def test_a_malformed_declaration_is_refused(self):
		wrong = (
			{"sources": ()},
			{"sources": "row_text"},
			{"sources": ("Row Text",)},
			{"sources": ("row_text", "row_text")},
			{"sources": tuple(f"fact_{n}" for n in range(21))},
			{"sources": ("row_text",), "none": "none"},
			{"sources": ("row_text",), "none": ("none", "none")},
			{"sources": ("row_text",), "none": ("",)},
			{"sources": ("row_text",), "none": (" none",)},
			{"sources": ("row_text",), "none": (3,)},
			{"sources": ("row_text",), "none": ("x" * 201,)},
		)
		for arguments in wrong:
			with self.subTest(arguments=arguments), self.assertRaises(InvalidQuestion):
				Evidence(**arguments)
		with self.assertRaises(InvalidQuestion):
			Choice(fact="options", evidence="row_text")

	def test_only_a_choice_has_evidence(self):
		with self.assertRaises(InvalidQuestion):
			evidenced(kind=QuestionKind.CLASSIFICATION)
		with self.assertRaises(InvalidQuestion):
			evidenced(evidence="row_text")

	def test_the_answer_adds_the_source_and_the_quote_as_facts(self):
		self.assertEqual(
			answer_fact_types(Choice(fact="options", evidence=EVIDENCE), "pick"),
			{
				"pick": FactType.CODE,
				"pick.evidence_source": FactType.CODE,
				"pick.evidence_quote": FactType.TEXT,
			},
		)
		self.assertEqual(answer_fact_types(Choice(fact="options"), "pick"), {"pick": FactType.CODE})

	def test_the_question_records_what_evidence_it_asked_for(self):
		form = evidenced().form()
		self.assertEqual(form["evidence"], EVIDENCE.form())
		self.assertEqual(form["allowed"], ["1", "2", "none"])
		self.assertNotIn("evidence", evidenced(evidence=None).form())

	def test_the_instructions_ask_for_a_source_and_a_quote_unless_the_value_needs_none(self):
		text = evidenced().instructions()
		self.assertIn('second key "evidence"', text)
		self.assertIn('"row_text", "counterparty"', text)
		self.assertIn("at most 200 characters", text)
		self.assertIn("copied exactly", text)
		self.assertIn('For ["none"] the value needs no evidence: write null for "evidence".', text)
		none_free = evidenced(evidence=Evidence(("row_text",))).instructions()
		self.assertNotIn("needs no evidence", none_free)

	def test_the_schema_has_the_evidence_as_an_object_that_may_be_null(self):
		schema = evidenced().json_schema()
		self.assertEqual(schema["required"], ["answer", "evidence"])
		self.assertFalse(schema["additionalProperties"])
		self.assertEqual(
			schema["properties"]["evidence"],
			{
				"type": ["object", "null"],
				"properties": {
					"source": {"type": "string", "enum": ["row_text", "counterparty"]},
					"quote": {"type": "string"},
				},
				"required": ["source", "quote"],
				"additionalProperties": False,
			},
		)
		self.assertEqual(evidenced(evidence=None).json_schema()["required"], ["answer"])


class EvidenceReadingTest(TestCase):
	def test_a_quote_that_is_literally_in_the_named_fact_is_a_valid_answer(self):
		reading = read(answer="1", evidence={"source": "row_text", "quote": "RE-2026-0042"})
		self.assertEqual(
			dict(reading.facts),
			{"pick": "1", "pick.evidence_source": "row_text", "pick.evidence_quote": "RE-2026-0042"},
		)
		self.assertEqual(reading.problem, "")

	def test_whitespace_is_collapsed_on_both_sides_and_nothing_else_is_normalised(self):
		spread = read(answer="1", evidence={"source": "row_text", "quote": "  for the monthly\tsupport "})
		self.assertEqual(spread.facts["pick.evidence_quote"], "for the monthly support")
		self.assertEqual(
			read(answer="1", evidence={"source": "counterparty", "quote": "Quorvex Musterfirma"}).problem, ""
		)
		for quote in (
			"re-2026-0042",
			"Rechnung RE-2026-0042",
			"RE\u20112026\u20110042",
			"RE-2026-0042 for the monthlysupport",
		):
			with self.subTest(quote=quote):
				self.assertEqual(
					read(answer="1", evidence={"source": "row_text", "quote": quote}),
					Reading(None, "evidence_not_found"),
				)

	def test_a_quote_of_another_fact_than_the_one_named_is_not_found(self):
		self.assertEqual(
			read(answer="2", evidence={"source": "counterparty", "quote": "RE-2026-0042"}),
			Reading(None, "evidence_not_found"),
		)

	def test_a_source_that_was_not_sent_or_is_no_text_is_not_found(self):
		unsent = evidenced(facts_sent={"row_text": ROW})
		self.assertEqual(
			read_answer(
				unsent, reply(answer="1", evidence={"source": "counterparty", "quote": "Quorvex"}), "pick"
			),
			Reading(None, "evidence_not_found"),
		)
		numeric = evidenced(evidence=Evidence(("row_text", "amount")))
		self.assertEqual(
			read_answer(numeric, reply(answer="1", evidence={"source": "amount", "quote": "twelve"}), "pick"),
			Reading(None, "evidence_not_found"),
		)

	def test_a_source_the_template_does_not_offer_is_refused(self):
		self.assertEqual(
			read(answer="1", evidence={"source": "amount", "quote": "twelve"}),
			Reading(None, "evidence_source_not_allowed"),
		)

	def test_the_quote_has_three_to_two_hundred_characters_after_collapsing(self):
		long_row = "x" * 200 + " tail"
		question = evidenced(facts_sent={"row_text": long_row, "counterparty": COUNTERPARTY})
		exact = reply(answer="1", evidence={"source": "row_text", "quote": "x" * 200})
		self.assertEqual(read_answer(question, exact, "pick").problem, "")
		over = reply(answer="1", evidence={"source": "row_text", "quote": "x" * 200 + " tail"})
		self.assertEqual(read_answer(question, over, "pick"), Reading(None, "evidence_invalid"))
		short = read(answer="1", evidence={"source": "row_text", "quote": "RE"})
		self.assertEqual(short, Reading(None, "evidence_invalid"))
		blank = read(answer="1", evidence={"source": "row_text", "quote": "  \n "})
		self.assertEqual(blank, Reading(None, "evidence_invalid"))
		self.assertEqual(read(answer="1", evidence={"source": "row_text", "quote": "RE-"}).problem, "")

	def test_a_value_that_is_not_none_needs_evidence_of_the_right_shape(self):
		self.assertEqual(read(answer="1"), Reading(None, "evidence_missing"))
		self.assertEqual(read(answer="1", evidence=None), Reading(None, "evidence_missing"))
		for shape in (
			"RE-2026-0042",
			["RE-2026-0042"],
			{"source": "row_text"},
			{"quote": "RE-2026-0042"},
			{"source": "row_text", "quote": "RE-2026-0042", "why": "x"},
			{"source": 1, "quote": "RE-2026-0042"},
			{"source": "row_text", "quote": 42},
			{"source": "row_text", "quote": None},
		):
			with self.subTest(shape=shape):
				self.assertEqual(read(answer="1", evidence=shape), Reading(None, "evidence_invalid"))

	def test_a_none_like_value_needs_no_evidence_and_takes_none(self):
		for text in (reply(answer="none"), reply(answer="none", evidence=None)):
			with self.subTest(text=text):
				reading = read_answer(evidenced(), text, "pick")
				self.assertEqual(dict(reading.facts), {"pick": "none"})
		self.assertEqual(
			read(answer="none", evidence={"source": "row_text", "quote": "RE-2026-0042"}),
			Reading(None, "evidence_unexpected"),
		)

	def test_the_other_rules_of_a_choice_stay(self):
		self.assertEqual(read(answer="3", evidence=None), Reading(None, "answer_not_allowed"))
		self.assertEqual(read(evidence=None), Reading(None, "answer_keys"))
		self.assertEqual(
			read(answer="1", evidence={"source": "row_text", "quote": "RE-2026-0042"}, why="x"),
			Reading(None, "answer_keys"),
		)
		without = read_answer(evidenced(evidence=None), reply(answer="1", evidence=None), "pick")
		self.assertEqual(without, Reading(None, "answer_keys"))

	def test_a_template_without_none_values_asks_evidence_for_every_value(self):
		strict = evidenced(evidence=Evidence(("row_text",)))
		self.assertEqual(
			read_answer(strict, reply(answer="none", evidence=None), "pick"),
			Reading(None, "evidence_missing"),
		)


class ImageTest(TestCase):
	def test_an_image_has_its_hash_and_page_and_never_shows_its_bytes(self):
		image = Image(1, "image/png", PNG)
		self.assertEqual(image.sha256, hashlib.sha256(PNG).hexdigest())
		self.assertEqual(image.form(), {"page": 1, "media_type": "image/png", "sha256": image.sha256})
		self.assertNotIn("invented", repr(image))
		self.assertTrue(image.data_url().startswith("data:image/png;base64,iVBORw0K"))

	def test_a_malformed_image_is_refused(self):
		wrong = (
			(0, "image/png", PNG),
			(True, "image/png", PNG),
			("1", "image/png", PNG),
			(1, "image/gif", PNG),
			(1, "image/png", "text"),
			(1, "image/png", b""),
			(1, "image/png", b"x" * (10 * 1024 * 1024 + 1)),
		)
		for arguments in wrong:
			with self.subTest(arguments=arguments[:2]), self.assertRaises(InvalidQuestion):
				Image(*arguments)


class QuestionImagesTest(TestCase):
	def pages(self):
		return (Image(1, "image/png", PNG), Image(3, "image/jpeg", JPEG))

	def test_a_question_without_images_has_text_messages_as_before(self):
		question = evidenced()
		self.assertEqual(question.images, ())
		self.assertEqual(question.messages()[1], {"role": "user", "content": question.prompt})
		self.assertNotIn("images", question.form())
		self.assertNotIn("images", question.instructions())

	def test_the_images_follow_the_prompt_in_one_user_message(self):
		question = evidenced(images=self.pages())
		system, user = question.messages()
		self.assertEqual(system["content"], question.instructions())
		self.assertEqual(user["role"], "user")
		self.assertEqual(
			user["content"],
			[
				{"type": "text", "text": question.prompt},
				{"type": "image_url", "image_url": {"url": self.pages()[0].data_url()}},
				{"type": "image_url", "image_url": {"url": self.pages()[1].data_url()}},
			],
		)
		self.assertIn("2 images", question.instructions())
		self.assertIn("pages 1, 3", question.instructions())

	def test_the_question_records_hash_page_and_type_of_each_image_but_not_the_bytes(self):
		question = evidenced(images=self.pages())
		recorded = question.form()["images"]
		self.assertEqual(
			recorded,
			[
				{"page": 1, "media_type": "image/png", "sha256": hashlib.sha256(PNG).hexdigest()},
				{"page": 3, "media_type": "image/jpeg", "sha256": hashlib.sha256(JPEG).hexdigest()},
			],
		)
		self.assertNotIn("invented", json.dumps(question.form()))
		self.assertNotIn("invented", repr(question))

	def test_a_wrong_set_of_images_is_refused(self):
		one = Image(1, "image/png", PNG)
		for images in (
			[one],
			(one, one),
			("page",),
			tuple(Image(n, "image/png", PNG) for n in range(1, IMAGES_LIMIT + 2)),
		):
			with self.subTest(count=len(images)), self.assertRaises(InvalidQuestion):
				evidenced(images=images)
		many = tuple(Image(n, "image/png", PNG) for n in range(1, IMAGES_LIMIT + 1))
		self.assertEqual(len(evidenced(images=many).images), IMAGES_LIMIT)

	def test_an_answer_does_not_depend_on_images(self):
		question = evidenced(images=self.pages())
		reading = read_answer(
			question, reply(answer="1", evidence={"source": "row_text", "quote": "RE-2026-0042"}), "pick"
		)
		self.assertTrue(reading.valid)


class ImagesOfTest(TestCase):
	def test_no_declaration_sends_no_images(self):
		self.assertEqual(images_of(None, {"a": 1}), ())

	def test_the_declaration_gets_the_facts_sent_and_gives_the_images(self):
		page = Image(1, "image/png", PNG)
		seen = []

		def source(facts):
			seen.append(dict(facts))
			return [page]

		self.assertEqual(images_of(source, {"a": 1}), (page,))
		self.assertEqual(seen, [{"a": 1}])

	def test_a_declaration_that_fails_or_gives_the_wrong_thing_gives_none(self):
		def failing(facts):
			raise RuntimeError("no pages")

		for source in (
			failing,
			lambda facts: "pages",
			lambda facts: [1],
			lambda facts: None,
			lambda facts: [
				Image(1, "image/png", PNG),
				Image(1, "image/png", JPEG),
			],
		):
			self.assertIsNone(images_of(source, {}))
