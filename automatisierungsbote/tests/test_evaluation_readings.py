"""The readings of a model step: every reading is asked of the first model and, when the company names one, of the
second; the answer counts only when the readings do not contradict each other; every reading is recorded; and an
earlier call of the case is reused without asking a model again."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core import evaluation
from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.core.decision import ModelCall, ReadingRecord, StoredCall
from automatisierungsbote.core.evaluation import Case, ReleasedRule, evaluate_case
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.outcome import ModelAnswer, Outcome
from automatisierungsbote.core.questions import (
	Classification,
	Extraction,
	Field,
	Image,
	Question,
	RawAnswer,
	Record,
)
from automatisierungsbote.core.readings import Given
from automatisierungsbote.core.registry import FactType, PromptTemplate, Reading
from automatisierungsbote.core.results import Reason
from automatisierungsbote.core.rules import ModelStep
from automatisierungsbote.tests.test_evaluation import (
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

FIRST = "first-model (custom/first-1)"
SECOND = "second-model (custom/second-1)"
SUPPLIER = '{"answer": "supplier"}'
OTHER = '{"answer": "other"}'
STEP = ModelStep("party.kind", 1, "party_kind")
RECORD_STEP = ModelStep("party.kind", 1, "doc")


def render_pages(facts):
	return "prompt of the pages"


READINGS = (Reading("text"), Reading("image", render_pages))
LABELS = Classification(("supplier", "other"))


class Script:
	"""Stands in for the adapter of one model: answers each call with the next of its answers, each a text or a
	pair of text and failure, and keeps the questions."""

	def __init__(
		self, model: str, *answers: str | tuple[str, str], duration: int = 100, tokens: tuple | None = None
	):
		self.model, self.answers, self.duration = model, list(answers), duration
		self.tokens = tokens or (None, None)
		self.questions: list[Question] = []

	def __call__(self, question: Question) -> RawAnswer:
		self.questions.append(question)
		answer = self.answers.pop(0)
		text, failure = (answer, "") if isinstance(answer, str) else answer
		return RawAnswer(text, self.model, self.duration, failure, *self.tokens)


def asking(
	template: PromptTemplate,
	step: ModelStep,
	first: Script | None,
	second: Script | None = None,
	*,
	previous: StoredCall | None = None,
	two: bool | None = None,
):
	"""The decision of a rule with the model step, asked of the models of the scripts; `two` says whether the company
	names a second model, which it does by default when a script stands for it."""
	registry = make_registry(template=template)
	case = Case(
		subject=SUBJECT,
		generation=1,
		triggers=(registry.trigger(TRIGGER),),
		document=Document(),
		automatic_allowed=True,
		model=FIRST,
		ask=first,
		model_steps_allowed=True,
		second_model=SECOND if (second is not None if two is None else two) else "",
		second_ask=second,
		previous=previous,
	)
	return evaluate_case(case, registry, [released(rule(model_step=step))]).decision


def classification(*, readings=(), **changes) -> PromptTemplate:
	return PromptTemplate("party.kind", 1, (PARTY,), render, answer=LABELS, readings=readings, **changes)


def recording(*, readings=(), tolerant=False, **changes) -> PromptTemplate:
	answer = Record(
		(
			Field("number", FactType.CODE, required=False),
			Field("total", FactType.NUMBER, required=False),
			Field("seller", FactType.TEXT, required=False, max_length=40),
		),
		tolerant=tolerant,
	)
	return PromptTemplate("party.kind", 1, (PARTY,), render, answer=answer, readings=readings, **changes)


class OneModelOneReadingTest(TestCase):
	def test_a_template_without_readings_is_asked_once_and_records_one_text_reading(self):
		script = Script(FIRST, SUPPLIER)
		decision = asking(classification(), STEP, script)
		self.assertEqual(len(script.questions), 1)
		call = decision.model_call
		self.assertEqual(
			call.readings,
			(ReadingRecord("text", FIRST, 100, ModelAnswer.VALID, SUPPLIER),),
		)
		self.assertEqual((call.model, call.raw_answer, call.duration_ms), (FIRST, SUPPLIER, 100))
		self.assertEqual(decision.facts["party_kind"], "supplier")

	def test_an_answer_that_is_no_answer_is_recorded_as_a_reading_with_its_reason(self):
		decision = asking(classification(), STEP, Script(FIRST, '{"answer": "customer"}'))
		self.assertEqual(
			decision.model_call.readings,
			(
				ReadingRecord(
					"text",
					FIRST,
					100,
					ModelAnswer.NO_ANSWER,
					'{"answer": "customer"}',
					"model_answer_invalid",
					"answer_not_allowed",
				),
			),
		)
		self.assertEqual(decision.reasons[-1], Reason("model_answer_invalid", "answer_not_allowed"))

	def test_a_failure_of_the_adapter_is_recorded_as_a_reading_with_its_reason_and_its_text(self):
		decision = asking(
			classification(), STEP, Script(FIRST, ('{"answer": "sup', "model_answer_truncated"))
		)
		(reading,) = decision.model_call.readings
		self.assertEqual(
			(reading.answer, reading.reason, reading.raw_answer, reading.duration_ms),
			(ModelAnswer.NO_ANSWER, "model_answer_truncated", '{"answer": "sup', 100),
		)
		self.assertEqual(decision.reasons[-1], Reason("model_answer_truncated"))


class SeveralReadingsTest(TestCase):
	def test_every_reading_is_asked_with_its_own_request_and_none_sees_another_answer(self):
		script = Script(FIRST, SUPPLIER, SUPPLIER)
		decision = asking(classification(readings=READINGS), STEP, script)
		self.assertEqual([item.prompt for item in script.questions], ["prompt", "prompt of the pages"])
		self.assertEqual(
			[dict(item.facts_sent) for item in script.questions], [{PARTY: "Example Supplies Ltd"}] * 2
		)
		call = decision.model_call
		self.assertEqual([item.name for item in call.readings], ["text", "image"])
		self.assertEqual((call.answer, call.model, call.duration_ms), (ModelAnswer.VALID, FIRST, 200))
		self.assertEqual(dict(call.answer_facts), {"party_kind": "supplier"})
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))

	def test_readings_that_choose_differently_are_no_answer_and_name_the_readings_and_the_field(self):
		decision = asking(classification(readings=READINGS), STEP, Script(FIRST, SUPPLIER, OTHER))
		self.assertEqual(codes(decision), ["model_no_answer", "readings_disagree"])
		self.assertEqual(decision.reasons[-1].detail, "text vs image: answer")
		self.assertEqual((decision.outcome, decision.execute), (Outcome.PROPOSAL, False))
		call = decision.model_call
		self.assertEqual(call.answer, ModelAnswer.NO_ANSWER)
		self.assertEqual(dict(call.answer_facts), {})
		self.assertNotIn("party_kind", decision.facts)
		self.assertEqual([item.answer for item in call.readings], [ModelAnswer.VALID, ModelAnswer.VALID])

	def test_a_record_that_one_reading_leaves_empty_is_filled_from_the_other(self):
		first = '{"number": "RE-7", "total": null, "seller": null}'
		second = '{"number": "RE-7", "total": 10.50, "seller": "Example Ltd"}'
		decision = asking(recording(readings=READINGS), RECORD_STEP, Script(FIRST, first, second))
		self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)
		self.assertEqual(
			{key: decision.facts[key] for key in ("doc.number", "doc.total", "doc.seller")},
			{"doc.number": "RE-7", "doc.total": Decimal("10.50"), "doc.seller": "Example Ltd"},
		)

	def test_a_record_whose_readings_give_different_values_is_no_answer_and_names_the_field(self):
		first = '{"number": "RE-7", "total": 10.50, "seller": "Example Ltd"}'
		second = '{"number": "RE-7", "total": 10.05, "seller": "Example Ltd"}'
		decision = asking(recording(readings=READINGS), RECORD_STEP, Script(FIRST, first, second))
		self.assertEqual(decision.reasons[-1], Reason("readings_disagree", "text vs image: total"))
		self.assertNotIn("doc.total", decision.facts)

	def test_fields_that_do_not_count_do_not_unsettle_the_answer(self):
		first = '{"number": "RE-7", "total": 10.50, "seller": "Example Ltd"}'
		second = '{"number": "RE-7", "total": 10.50, "seller": "Example Limited"}'
		template = recording(readings=READINGS, core_fields=("number", "total"))
		decision = asking(template, RECORD_STEP, Script(FIRST, first, second))
		self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)
		self.assertEqual(decision.facts["doc.seller"], "Example Ltd")

	def test_a_reading_that_is_no_answer_stops_the_asking_and_is_the_reason(self):
		script = Script(FIRST, SUPPLIER, "no JSON at all", "still no JSON", SUPPLIER)
		decision = asking(classification(readings=(*READINGS, Reading("page"))), STEP, script)
		self.assertEqual(len(script.questions), 3)
		self.assertEqual(codes(decision), ["model_no_answer", "model_answer_invalid"])
		self.assertEqual(decision.reasons[-1].detail, "image: answer_not_json")
		self.assertEqual(
			[(item.name, item.answer, item.reason) for item in decision.model_call.readings],
			[
				("text", ModelAnswer.VALID, ""),
				("image", ModelAnswer.NO_ANSWER, "model_answer_invalid"),
				("image", ModelAnswer.NO_ANSWER, "model_answer_invalid"),
			],
		)

	def test_a_failure_of_the_adapter_in_a_later_reading_names_the_reading(self):
		script = Script(FIRST, SUPPLIER, ('{"answer": "sup', "model_answer_truncated"))
		decision = asking(classification(readings=READINGS), STEP, script)
		self.assertEqual(decision.reasons[-1], Reason("model_answer_truncated", "image"))

	def test_an_adapter_that_fails_in_a_later_reading_leaves_a_record_of_it(self):
		def broken(question):
			raise RuntimeError("Example Supplies Ltd")

		calls = iter([Script(FIRST, SUPPLIER), broken])

		def ask(question):
			return next(calls)(question)

		decision = asking(classification(readings=READINGS), STEP, ask)
		self.assertEqual(decision.reasons[-1], Reason("model_call_failed", "image"))
		failed = decision.model_call.readings[-1]
		self.assertEqual(
			(failed.name, failed.model, failed.reason, failed.raw_answer, failed.duration_ms),
			("image", FIRST, "model_call_failed", "", 0),
		)

	def test_a_request_that_cannot_be_put_asks_nothing(self):
		def failing(facts):
			raise RuntimeError("Example Supplies Ltd")

		script = Script(FIRST, SUPPLIER, SUPPLIER)
		decision = asking(classification(readings=(Reading("text"), Reading("image", failing))), STEP, script)
		self.assertEqual(script.questions, [])
		self.assertEqual(decision.reasons[-1], Reason("model_prompt_failed", "render.image"))
		self.assertEqual(decision.model_call.readings, ())

	def test_the_tolerance_of_a_record_reaches_the_question_and_its_repairs_the_reading(self):
		text = '{"number": "RE-7", "total": null, "seller": "n/a", "extra": 1}'
		script = Script(FIRST, text)
		decision = asking(recording(tolerant=True), RECORD_STEP, script)
		(question,) = script.questions
		self.assertTrue(question.tolerant)
		(reading,) = decision.model_call.readings
		self.assertEqual(reading.repairs, ("dropped_key.extra", "placeholder.seller"))
		self.assertEqual(decision.facts["doc.repairs"], Decimal(2))
		strict = Script(FIRST, '{"number": "RE-7"}')
		asking(recording(), RECORD_STEP, strict)
		self.assertFalse(strict.questions[0].tolerant)

	def test_the_repairs_of_all_readings_are_counted(self):
		first = '{"number": "RE-7", "seller": "n/a"}'
		second = '{"number": "RE-7", "seller": "Example Ltd", "extra": 1}'
		decision = asking(
			recording(readings=READINGS, tolerant=True), RECORD_STEP, Script(FIRST, first, second)
		)
		self.assertEqual(decision.facts["doc.repairs"], Decimal(2))
		self.assertEqual(
			decision.facts["doc.repaired"], ("text:placeholder.seller", "image:dropped_key.extra")
		)

	def test_an_extraction_is_asked_in_every_reading_too(self):
		template = PromptTemplate(
			"party.kind",
			1,
			(PARTY,),
			render,
			answer=Extraction((Field("number", FactType.CODE),)),
			readings=READINGS,
		)
		decision = asking(template, STEP, Script(FIRST, '{"number": "RE-7"}', '{"number": "RE-8"}'))
		self.assertEqual(decision.reasons[-1], Reason("readings_disagree", "text vs image: number"))


class ImagesTest(TestCase):
	def test_only_a_reading_that_carries_images_sends_them_and_the_text_reading_does_not(self):
		def pages(facts):
			return [Image(1, "image/png", b"page one"), Image(2, "image/png", b"page two")]

		template = classification(
			readings=(Reading("text"), Reading("image", render_pages, images=True)), images=pages
		)
		script = Script(FIRST, SUPPLIER, SUPPLIER)
		decision = asking(template, STEP, script)
		self.assertEqual([len(item.images) for item in script.questions], [0, 2])
		self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)

	def test_a_template_without_readings_sends_its_images_in_its_one_reading(self):
		def pages(facts):
			return [Image(1, "image/png", b"page one")]

		script = Script(FIRST, SUPPLIER)
		asking(classification(images=pages), STEP, script)
		self.assertEqual(len(script.questions[0].images), 1)

	def test_images_that_cannot_be_made_ask_nothing(self):
		def broken(facts):
			raise RuntimeError("Example Supplies Ltd")

		script = Script(FIRST, SUPPLIER)
		decision = asking(classification(images=broken), STEP, script)
		self.assertEqual(script.questions, [])
		self.assertEqual(decision.reasons[-1], Reason("model_prompt_failed", "images"))


def named(facts, models):
	return facts.get(PARTY) == "Example Supplies Ltd"


def one_model(facts, models):
	return models == 1


class ChosenReadingsTest(TestCase):
	def test_a_reading_whose_condition_does_not_hold_is_neither_asked_nor_recorded(self):
		readings = (Reading("text", when=lambda facts, models: False), Reading("image", render_pages))
		script = Script(FIRST, SUPPLIER)
		decision = asking(classification(readings=readings), STEP, script)
		self.assertEqual([item.prompt for item in script.questions], ["prompt of the pages"])
		self.assertEqual([item.name for item in decision.model_call.readings], ["image"])
		self.assertEqual(decision.facts["party_kind"], "supplier")

	def test_the_condition_reads_the_facts_sent_and_the_number_of_models(self):
		readings = (Reading("text", when=named), Reading("image", render_pages, when=one_model))
		alone = Script(FIRST, SUPPLIER, SUPPLIER)
		asking(classification(readings=readings), STEP, alone)
		self.assertEqual(len(alone.questions), 2)
		first, second = Script(FIRST, SUPPLIER), Script(SECOND, SUPPLIER)
		decision = asking(classification(readings=readings), STEP, first, second)
		self.assertEqual((len(first.questions), len(second.questions)), (1, 1))
		self.assertEqual(
			[(item.name, item.model) for item in decision.model_call.readings],
			[("text", FIRST), ("text", SECOND)],
		)

	def test_a_template_none_of_whose_readings_holds_is_not_asked(self):
		def broken(facts, models):
			raise RuntimeError("Example Supplies Ltd")

		for when in (lambda facts, models: False, broken):
			with self.subTest(when=when):
				script = Script(FIRST, SUPPLIER)
				decision = asking(classification(readings=(Reading("text", when=when),)), STEP, script)
				self.assertEqual(script.questions, [])
				self.assertEqual(decision.reasons[-1], Reason("model_prompt_failed", "readings"))

	def test_a_reading_with_images_of_its_own_sends_them(self):
		def pages(facts):
			return [Image(1, "image/png", b"page one"), Image(2, "image/png", b"page two")]

		def smaller(facts):
			return [Image(1, "image/png", b"small one")]

		readings = (
			Reading("image", render_pages, images=True),
			Reading("again", render_pages, images=smaller),
		)
		script = Script(FIRST, SUPPLIER, SUPPLIER)
		asking(classification(readings=readings, images=pages), STEP, script)
		self.assertEqual(
			[[image.data for image in item.images] for item in script.questions],
			[[b"page one", b"page two"], [b"small one"]],
		)

	def test_images_of_a_reading_that_cannot_be_made_ask_nothing_and_name_the_reading(self):
		def broken(facts):
			raise RuntimeError("Example Supplies Ltd")

		readings = (Reading("text"), Reading("again", render_pages, images=broken))
		script = Script(FIRST, SUPPLIER, SUPPLIER)
		decision = asking(classification(readings=readings), STEP, script)
		self.assertEqual(script.questions, [])
		self.assertEqual(decision.reasons[-1], Reason("model_prompt_failed", "images.again"))


class TwoModelsTest(TestCase):
	def test_the_second_model_is_asked_every_reading_the_first_was_asked(self):
		first, second = Script(FIRST, SUPPLIER, SUPPLIER), Script(SECOND, SUPPLIER, SUPPLIER)
		decision = asking(classification(readings=READINGS), STEP, first, second)
		self.assertEqual([item.prompt for item in first.questions], ["prompt", "prompt of the pages"])
		self.assertEqual([item.prompt for item in second.questions], ["prompt", "prompt of the pages"])
		call = decision.model_call
		self.assertEqual(
			[(item.name, item.model) for item in call.readings],
			[("text", FIRST), ("image", FIRST), ("text", SECOND), ("image", SECOND)],
		)
		self.assertEqual(call.model, f"{FIRST} + {SECOND}")
		self.assertEqual((call.answer, call.raw_answer, call.duration_ms), (ModelAnswer.VALID, SUPPLIER, 400))
		self.assertEqual((decision.outcome, decision.execute), (Outcome.CERTAIN, True))

	def test_both_models_must_choose_the_same_value(self):
		decision = asking(classification(), STEP, Script(FIRST, SUPPLIER), Script(SECOND, OTHER))
		self.assertEqual(codes(decision), ["model_no_answer", "readings_disagree"])
		self.assertEqual(decision.reasons[-1].detail, "text#1 vs text#2: answer")
		self.assertEqual(decision.model_call.model, f"{FIRST} + {SECOND}")

	def test_a_reading_of_one_model_that_contradicts_a_reading_of_the_other_is_named_by_both(self):
		first, second = Script(FIRST, SUPPLIER, SUPPLIER), Script(SECOND, SUPPLIER, OTHER)
		decision = asking(classification(readings=READINGS), STEP, first, second)
		self.assertEqual(
			decision.reasons[-1].detail,
			"text#1 vs image#2: answer; image#1 vs image#2: answer; text#2 vs image#2: answer",
		)

	def test_a_second_model_that_gives_no_answer_makes_no_answer(self):
		decision = asking(classification(), STEP, Script(FIRST, SUPPLIER), Script(SECOND, ""))
		self.assertEqual(codes(decision), ["model_no_answer", "model_answer_invalid"])
		self.assertEqual(decision.reasons[-1].detail, "text#2: answer_empty")

	def test_without_a_way_to_ask_the_second_model_the_case_has_no_answer(self):
		registry = make_registry(template=classification())
		case = Case(
			subject=SUBJECT,
			generation=1,
			triggers=(registry.trigger(TRIGGER),),
			document=Document(),
			automatic_allowed=True,
			model=FIRST,
			ask=Script(FIRST, SUPPLIER),
			model_steps_allowed=True,
			second_model=SECOND,
		)
		decision = evaluate_case(case, registry, [released(rule(model_step=STEP))]).decision
		self.assertEqual(codes(decision), ["model_no_answer", "model_adapter_missing"])
		self.assertEqual(decision.model_call.model, f"{FIRST} + {SECOND}")
		self.assertEqual(decision.model_call.readings, ())

	def test_the_models_are_recorded_as_a_set_whatever_their_order(self):
		a = asking(classification(), STEP, Script(FIRST, SUPPLIER), Script(SECOND, SUPPLIER)).model_call.model
		registry = make_registry(template=classification())
		case = Case(
			subject=SUBJECT,
			generation=1,
			triggers=(registry.trigger(TRIGGER),),
			document=Document(),
			automatic_allowed=True,
			model=SECOND,
			ask=Script(SECOND, SUPPLIER),
			model_steps_allowed=True,
			second_model=FIRST,
			second_ask=Script(FIRST, SUPPLIER),
		)
		b = evaluate_case(case, registry, [released(rule(model_step=STEP))]).decision.model_call.model
		self.assertEqual(a, b)

	def test_without_the_company_allowing_model_steps_both_models_are_named_and_neither_is_asked(self):
		first, second = Script(FIRST, SUPPLIER), Script(SECOND, SUPPLIER)
		registry = make_registry(template=classification())
		case = Case(
			subject=SUBJECT,
			generation=1,
			triggers=(registry.trigger(TRIGGER),),
			document=Document(),
			automatic_allowed=True,
			model=FIRST,
			ask=first,
			model_steps_allowed=False,
			second_model=SECOND,
			second_ask=second,
		)
		decision = evaluate_case(case, registry, [released(rule(model_step=STEP))]).decision
		self.assertEqual((first.questions, second.questions), ([], []))
		self.assertEqual(decision.model_call.model, f"{FIRST} + {SECOND}")


def stored(call: ModelCall) -> StoredCall:
	return StoredCall(
		template=call.template,
		template_version=call.template_version,
		facts_sent=canonical_json(call.facts_sent),
		readings=call.readings,
	)


class UsageTest(TestCase):
	def test_each_reading_records_the_tokens_its_provider_reported(self):
		script = Script(FIRST, SUPPLIER, SUPPLIER, tokens=(1500, 40))
		decision = asking(classification(readings=READINGS), STEP, script)
		self.assertEqual(
			[(item.tokens_in, item.tokens_out, item.reused) for item in decision.model_call.readings],
			[(1500, 40, False), (1500, 40, False)],
		)
		silent = asking(classification(), STEP, Script(FIRST, SUPPLIER))
		self.assertEqual(
			(silent.model_call.readings[0].tokens_in, silent.model_call.readings[0].tokens_out), (None, None)
		)

	def test_a_failed_reading_keeps_what_its_provider_reported(self):
		decision = asking(classification(), STEP, Script(FIRST, ("", "model_timeout"), tokens=(900, None)))
		self.assertEqual(decision.model_call.readings[0].tokens_in, 900)


class ReuseTest(TestCase):
	def asked(self, template=None, step=STEP, answers=((SUPPLIER, SUPPLIER), (SUPPLIER, SUPPLIER))):
		template = template or classification(readings=READINGS)
		first, second = Script(FIRST, *answers[0]), Script(SECOND, *answers[1])
		return asking(template, step, first, second)

	def test_stored_readings_are_used_again_without_asking_any_model(self):
		before = self.asked()
		template = classification(readings=READINGS)
		decision = asking(template, STEP, None, None, previous=stored(before.model_call), two=True)
		self.assertEqual(codes(decision), ["certain"])
		call = decision.model_call
		self.assertEqual(
			call.readings, tuple(replace(item, reused=True) for item in before.model_call.readings)
		)
		self.assertEqual((call.answer, call.model), (ModelAnswer.VALID, before.model_call.model))
		self.assertEqual(decision.facts["party_kind"], "supplier")

	def test_a_stored_reading_that_was_a_valid_answer_is_read_again_not_asked_again(self):
		before = asking(classification(readings=READINGS), STEP, Script(FIRST, SUPPLIER, OTHER))
		self.assertEqual(before.reasons[-1].code, "readings_disagree")
		again = asking(classification(readings=READINGS), STEP, None, previous=stored(before.model_call))
		self.assertEqual(codes(again), ["model_no_answer", "readings_disagree"])
		self.assertEqual(
			again.model_call.readings,
			tuple(replace(item, reused=True) for item in before.model_call.readings),
		)

	def test_a_stored_answer_that_was_invalid_stays_invalid_without_asking(self):
		before = asking(classification(), STEP, Script(FIRST, "no JSON", "no JSON"))
		again = asking(classification(), STEP, None, previous=stored(before.model_call))
		self.assertEqual(again.reasons[-1], Reason("model_answer_invalid", "answer_not_json"))

	def test_a_reading_that_failed_for_a_reason_that_may_pass_is_asked_again(self):
		before = asking(classification(), STEP, Script(FIRST, ("", "model_timeout")))
		script = Script(FIRST, SUPPLIER)
		again = asking(classification(), STEP, script, previous=stored(before.model_call))
		self.assertEqual(len(script.questions), 1)
		self.assertEqual(again.model_call.answer, ModelAnswer.VALID)

	def test_only_the_readings_that_are_missing_are_asked(self):
		before = asking(
			classification(readings=READINGS), STEP, Script(FIRST, SUPPLIER, ("", "model_timeout"))
		)
		script = Script(FIRST, SUPPLIER)
		again = asking(classification(readings=READINGS), STEP, script, previous=stored(before.model_call))
		self.assertEqual([item.prompt for item in script.questions], ["prompt of the pages"])
		self.assertEqual(again.model_call.answer, ModelAnswer.VALID)
		self.assertEqual(again.model_call.readings[0], replace(before.model_call.readings[0], reused=True))
		self.assertFalse(again.model_call.readings[1].reused)

	def test_a_reading_missing_without_a_way_to_ask_is_no_answer_and_nothing_is_asked(self):
		before = asking(
			classification(readings=READINGS), STEP, Script(FIRST, SUPPLIER, ("", "model_timeout"))
		)
		again = asking(classification(readings=READINGS), STEP, None, previous=stored(before.model_call))
		self.assertEqual(codes(again), ["model_no_answer", "model_adapter_missing"])

	def test_nothing_is_reused_for_another_template_version_facts_model_or_reading(self):
		before = self.asked()
		same = stored(before.model_call)
		for label, previous in (
			("version", StoredCall(same.template, 2, same.facts_sent, same.readings)),
			("template", StoredCall("other.kind", 1, same.facts_sent, same.readings)),
			("facts", StoredCall(same.template, 1, '{"party.name":"Changed"}', same.readings)),
			("readings", StoredCall(same.template, 1, same.facts_sent, ())),
		):
			with self.subTest(label=label):
				script = Script(FIRST, SUPPLIER, SUPPLIER)
				second = Script(SECOND, SUPPLIER, SUPPLIER)
				asking(classification(readings=READINGS), STEP, script, second, previous=previous)
				self.assertEqual(len(script.questions), 2)
		other = Script("other-model (custom/other-1)", SUPPLIER, SUPPLIER)
		third = Script(SECOND, SUPPLIER, SUPPLIER)
		registry = make_registry(template=classification(readings=READINGS))
		case = Case(
			subject=SUBJECT,
			generation=1,
			triggers=(registry.trigger(TRIGGER),),
			document=Document(),
			automatic_allowed=True,
			model="other-model (custom/other-1)",
			ask=other,
			model_steps_allowed=True,
			second_model=SECOND,
			second_ask=third,
			previous=same,
		)
		evaluate_case(case, registry, [released(rule(model_step=STEP))])
		self.assertEqual(len(other.questions), 2)
		self.assertEqual(third.questions, [])


class CompanyFactsTest(TestCase):
	def test_a_reading_is_used_again_in_another_company_where_only_the_facts_of_the_company_differ(self):
		before = asking(
			classification(readings=READINGS),
			STEP,
			Script(FIRST, SUPPLIER, SUPPLIER),
			Script(SECOND, SUPPLIER, SUPPLIER),
		)
		previous = StoredCall(
			before.model_call.template,
			before.model_call.template_version,
			'{"party.name":"Changed"}',
			before.model_call.readings,
		)
		template = classification(readings=READINGS, company_facts=("party.name",))
		script, second = Script(FIRST, SUPPLIER, SUPPLIER), Script(SECOND, SUPPLIER, SUPPLIER)
		again = asking(template, STEP, script, second, previous=previous)
		self.assertEqual((script.questions, second.questions), ([], []))
		self.assertEqual(
			again.model_call.readings,
			tuple(replace(item, reused=True) for item in before.model_call.readings),
		)

	def test_the_comparison_ignores_the_facts_of_the_company_and_nothing_else(self):
		same = evaluation._same_facts
		stored = '{"a":"1","company":"x"}'
		self.assertTrue(same(stored, {"a": "1", "company": "y"}, ("company",)))
		self.assertFalse(same(stored, {"a": "2", "company": "x"}, ("company",)))
		self.assertTrue(same('{"a":"1"}', {"a": "1"}, ()))
		self.assertFalse(same('{"a":"1"}', {"a": "2"}, ()))
		self.assertFalse(same("not json", {"a": "1"}, ("company",)))
		self.assertFalse(same("[1]", {"a": "1"}, ("company",)))


class UnprovenModelsTest(TestCase):
	"""A rule that is Automatic but whose set of models has no shadow record is passed to the core in the mode Shadow,
	named as unproven: the case counts for the gate of the new set and nothing is executed."""

	def decide(self, made, mode, unproven):
		registry = make_registry(template=classification())
		case = Case(
			subject=SUBJECT,
			generation=1,
			triggers=(registry.trigger(TRIGGER),),
			document=Document(),
			automatic_allowed=True,
			model=FIRST,
			ask=Script(FIRST, SUPPLIER),
			model_steps_allowed=True,
		)
		kept = released(made, mode)
		held = ReleasedRule(kept.ref, kept.mode, kept.rule, unproven=unproven)
		return evaluate_case(case, registry, [held]).decision

	def test_the_case_is_a_shadow_decision_that_names_the_models_and_executes_nothing(self):
		decision = self.decide(rule(model_step=STEP), Mode.SHADOW, FIRST)
		self.assertEqual((decision.mode, decision.execute), (Mode.SHADOW, False))
		self.assertEqual(decision.reasons[-1], Reason("gate_not_met_for_models", FIRST))
		self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)

	def test_a_rule_that_is_proven_has_no_such_reason_and_executes_in_automatic(self):
		decision = self.decide(rule(model_step=STEP), Mode.AUTOMATIC, "")
		self.assertEqual((decision.mode, decision.execute), (Mode.AUTOMATIC, True))
		self.assertNotIn("gate_not_met_for_models", codes(decision))

	def test_a_rule_without_a_model_step_is_untouched(self):
		decision = self.decide(rule(), Mode.AUTOMATIC, FIRST)
		self.assertEqual((decision.mode, decision.execute), (Mode.AUTOMATIC, True))
		self.assertNotIn("gate_not_met_for_models", codes(decision))


class AskedAgainTest(TestCase):
	"""An answer that does not read is asked once more, the same request; both attempts are recorded."""

	def test_an_answer_that_does_not_read_is_asked_once_more_and_the_second_counts(self):
		for broken in ("no JSON", "[]"):
			with self.subTest(broken=broken):
				script = Script(FIRST, broken, SUPPLIER, tokens=(900, 12))
				decision = asking(classification(), STEP, script)
				self.assertEqual(len(script.questions), 2)
				self.assertEqual(script.questions[0], script.questions[1])
				call = decision.model_call
				self.assertEqual(call.answer, ModelAnswer.VALID)
				first, second = call.readings
				self.assertEqual(
					(first.name, first.answer, first.raw_answer, first.reason),
					("text", ModelAnswer.NO_ANSWER, broken, "model_answer_invalid"),
				)
				self.assertEqual(
					(second.name, second.answer, second.raw_answer), ("text", ModelAnswer.VALID, SUPPLIER)
				)
				self.assertEqual(
					[(item.tokens_in, item.tokens_out) for item in call.readings], [(900, 12), (900, 12)]
				)
				self.assertEqual((call.duration_ms, call.raw_answer), (200, SUPPLIER))
				self.assertEqual(decision.facts["party_kind"], "supplier")

	def test_two_answers_that_do_not_read_end_as_today(self):
		script = Script(FIRST, "no JSON", "still no JSON")
		decision = asking(classification(), STEP, script)
		self.assertEqual(len(script.questions), 2)
		self.assertEqual(decision.reasons[-1], Reason("model_answer_invalid", "answer_not_json"))
		self.assertEqual(
			[item.raw_answer for item in decision.model_call.readings], ["no JSON", "still no JSON"]
		)

	def test_nothing_else_is_asked_again(self):
		cases = {
			"an answer the question does not allow": '{"answer": "nobody"}',
			"a truncated answer": ('{"answer": "sup', "model_answer_truncated"),
			"a timeout": ("", "model_timeout"),
		}
		for name, answer in cases.items():
			with self.subTest(name):
				script = Script(FIRST, answer, SUPPLIER)
				asking(classification(), STEP, script)
				self.assertEqual(len(script.questions), 1)

	def test_with_two_models_each_reading_is_asked_again_once_and_settles(self):
		first = Script(FIRST, "no JSON", SUPPLIER)
		second = Script(SECOND, SUPPLIER)
		decision = asking(classification(), STEP, first, second)
		self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)
		self.assertEqual(
			[(item.model, item.answer) for item in decision.model_call.readings],
			[(FIRST, ModelAnswer.NO_ANSWER), (FIRST, ModelAnswer.VALID), (SECOND, ModelAnswer.VALID)],
		)

	def test_a_stored_call_is_read_again_from_its_last_attempt_and_never_asked(self):
		before = asking(classification(), STEP, Script(FIRST, "no JSON", SUPPLIER))
		script = Script(FIRST)
		again = asking(classification(), STEP, script, previous=stored(before.model_call))
		self.assertEqual(script.questions, [])
		self.assertEqual(again.model_call.answer, ModelAnswer.VALID)
		self.assertEqual([item.answer for item in again.model_call.readings], [ModelAnswer.VALID])
		self.assertTrue(again.model_call.readings[0].reused)
		failed = asking(classification(), STEP, Script(FIRST, "no JSON", "no JSON"))
		again = asking(classification(), STEP, script, previous=stored(failed.model_call))
		self.assertEqual(script.questions, [])
		self.assertEqual(again.reasons[-1], Reason("model_answer_invalid", "answer_not_json"))


def comparable_upper(given, sent):
	"""Brings every reading to a comparable form: the seller in capitals, noted as a repair where it changed."""
	brought = []
	for item in given:
		facts = dict(item.facts)
		seller = facts.get("doc.seller")
		if isinstance(seller, str) and seller != seller.upper():
			facts["doc.seller"] = seller.upper()
			facts["doc.repaired"] = [*facts.get("doc.repaired", ()), "comparable.seller"]
			facts["doc.repairs"] = facts.get("doc.repairs", 0) + 1
		brought.append(Given(item.label, facts))
	return brought


class ComparableTest(TestCase):
	def test_a_template_brings_its_readings_to_a_comparable_form_before_they_are_settled(self):
		template = recording(readings=READINGS, tolerant=True, comparable=comparable_upper)
		script = Script(FIRST, '{"seller": "Example Ltd"}', '{"seller": "EXAMPLE LTD"}')
		decision = asking(template, RECORD_STEP, script)
		self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)
		self.assertEqual(decision.facts["doc.seller"], "EXAMPLE LTD")
		self.assertEqual(list(decision.facts["doc.repaired"]), ["text:comparable.seller"])
		self.assertEqual(decision.model_call.readings[0].raw_answer, '{"seller": "Example Ltd"}')

	def test_without_the_form_the_readings_disagree(self):
		script = Script(FIRST, '{"seller": "Example Ltd"}', '{"seller": "EXAMPLE LTD"}')
		decision = asking(recording(readings=READINGS), RECORD_STEP, script)
		self.assertEqual(decision.reasons[-1], Reason("readings_disagree", "text vs image: seller"))

	def test_a_form_that_fails_leaves_the_readings_as_they_were(self):
		def broken(given, sent):
			raise RuntimeError("Example Ltd")

		script = Script(FIRST, '{"seller": "Example Ltd"}', '{"seller": "Example Ltd"}')
		decision = asking(recording(readings=READINGS, comparable=broken), RECORD_STEP, script)
		self.assertEqual(decision.model_call.answer, ModelAnswer.VALID)
