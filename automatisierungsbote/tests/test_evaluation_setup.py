"""A model step asked with the setup of the operator: the question is made of the fixed task, the guidance (extended or
replaced) and the blocks that are on; the decision records the setup it was asked with; readings of an earlier call
are used again only for the same setup; and a setup that cannot be read is no question."""

import json
from unittest import TestCase

from automatisierungsbote.core import canonical
from automatisierungsbote.core.canonical import plain
from automatisierungsbote.core.context import Mode, text_hash
from automatisierungsbote.core.decision import StoredCall
from automatisierungsbote.core.evaluation import Case, evaluate_case
from automatisierungsbote.core.outcome import ModelAnswer
from automatisierungsbote.core.questions import Classification, InvalidQuestion, Question, QuestionKind
from automatisierungsbote.core.registry import ContextBlock, PromptTemplate, Reading
from automatisierungsbote.core.setups import EMPTY, FORMAT, Entry, dump, parse
from automatisierungsbote.tests.test_evaluation import (
	DESCRIPTION,
	PARTY,
	REFERENCE,
	SUBJECT,
	TRIGGER,
	Document,
	codes,
	make_registry,
	released,
	render,
	rule,
)
from automatisierungsbote.tests.test_evaluation_readings import FIRST, SECOND, STEP, SUPPLIER, Script

TEMPLATE = "party.kind"
GUIDANCE = "Shipped guidance."


def compose(facts, request):
	lines = ["task", request.guidance]
	lines += [
		f"{name}: {request.content[name]}" for name in request.blocks if request.content[name] is not None
	]
	return "\n".join(lines)


BLOCKS = (
	ContextBlock("kind_party", "Party", lambda facts: facts.get(PARTY), required=True),
	ContextBlock("kind_note", "Note", lambda facts: facts.get(DESCRIPTION)),
	ContextBlock("kind_reference", "Reference", lambda facts: facts.get(REFERENCE), default=False),
	ContextBlock("kind_broken", "Broken", lambda facts: 1 / 0, default=False),
)
SENT = (PARTY, DESCRIPTION, REFERENCE)


def template(**changes) -> PromptTemplate:
	values = {
		"blocks": tuple(block.name for block in BLOCKS),
		"guidance": GUIDANCE,
		"compose": compose,
		"readings": (),
	}
	return PromptTemplate(
		TEMPLATE, 1, SENT, render, answer=Classification(("supplier", "other")), **(values | changes)
	)


def plain_template() -> PromptTemplate:
	return PromptTemplate(TEMPLATE, 1, (PARTY,), render, answer=Classification(("supplier", "other")))


def registry_of(made=None):
	registry = make_registry(template=made or template())
	for block in BLOCKS:
		registry.declare(block, pack="test")
	return registry


def setups(**entry) -> object:
	return parse(json.dumps({"format": FORMAT, "questions": {TEMPLATE: entry}}))


def ask(script, *, parsed=EMPTY, previous=None, made=None, document=None, second=None):
	registry = registry_of(made)
	case = Case(
		subject=SUBJECT,
		generation=1,
		triggers=(registry.trigger(TRIGGER),),
		document=document or Document(reference="RE-1"),
		automatic_allowed=True,
		model=FIRST,
		ask=script,
		model_steps_allowed=True,
		second_model=SECOND if second else "",
		second_ask=second,
		previous=previous,
		setups=parsed,
	)
	return evaluate_case(case, registry, [released(rule(model_step=STEP))]).decision


def asked(**kwargs):
	"""The prompt of the one question the script was asked, and the decision."""
	script = Script(FIRST, SUPPLIER)
	decision = ask(script, **kwargs)
	return script.questions[0], decision


class DefaultSetupTest(TestCase):
	def test_without_a_stored_setup_the_defaults_make_the_request(self):
		question, decision = asked()
		self.assertEqual(
			question.prompt,
			f"task\n{GUIDANCE}\nkind_party: Example Supplies Ltd\nkind_note: Account fee November",
		)
		self.assertEqual(decision.facts["party_kind"], "supplier")

	def test_the_decision_records_the_setup_the_question_was_asked_with(self):
		question, decision = asked()
		recorded = decision.model_call.question["setup"]
		self.assertEqual(
			plain(recorded),
			{
				"template": TEMPLATE,
				"template_version": 1,
				"mode": "extend",
				"text_version": 0,
				"text_sha256": text_hash(""),
				"blocks": ["kind_party", "kind_note"],
			},
		)
		self.assertEqual(question.setup, recorded)
		self.assertEqual(
			json.loads(decision.canonical_json())["model_call"]["question"]["setup"], plain(recorded)
		)

	def test_the_facts_sent_are_recorded_as_before(self):
		_, decision = asked()
		self.assertEqual(
			dict(decision.model_call.facts_sent),
			{PARTY: "Example Supplies Ltd", DESCRIPTION: "Account fee November", REFERENCE: "RE-1"},
		)

	def test_a_template_without_blocks_records_no_setup(self):
		question, decision = asked(made=plain_template(), parsed=setups(text="ignored"))
		self.assertEqual(question.prompt, "prompt")
		self.assertIsNone(question.setup)
		self.assertNotIn("setup", decision.model_call.question)


class StoredSetupTest(TestCase):
	def test_a_text_that_extends_comes_after_the_shipped_guidance(self):
		question, decision = asked(parsed=setups(text="Weigh the reference.", version=2))
		self.assertEqual(
			question.prompt,
			f"task\n{GUIDANCE}\nAdditional guidance of the operator:\nWeigh the reference.\n"
			"kind_party: Example Supplies Ltd\nkind_note: Account fee November",
		)
		recorded = decision.model_call.question["setup"]
		self.assertEqual(
			(recorded["mode"], recorded["text_version"], recorded["text_sha256"]),
			("extend", 2, text_hash("Weigh the reference.")),
		)

	def test_a_text_that_replaces_leaves_the_shipped_guidance_out_and_the_task_stays(self):
		question, decision = asked(parsed=setups(text="Only mine.", mode="replace", version=1))
		self.assertTrue(question.prompt.startswith("task\nGuidance of the operator:\nOnly mine.\n"))
		self.assertNotIn(GUIDANCE, question.prompt)
		self.assertEqual(decision.model_call.question["setup"]["mode"], "replace")

	def test_blocks_are_switched_on_and_off_by_the_deviations(self):
		question, decision = asked(
			parsed=setups(blocks={"kind_note": False, "kind_reference": True}, version=1)
		)
		self.assertEqual(
			question.prompt, f"task\n{GUIDANCE}\nkind_party: Example Supplies Ltd\nkind_reference: RE-1"
		)
		self.assertEqual(
			list(decision.model_call.question["setup"]["blocks"]), ["kind_party", "kind_reference"]
		)

	def test_a_required_block_stays_on(self):
		question, decision = asked(parsed=setups(blocks={"kind_party": False}, version=1))
		self.assertIn("kind_party", decision.model_call.question["setup"]["blocks"])
		self.assertIn("kind_party: Example Supplies Ltd", question.prompt)

	def test_a_block_that_no_longer_exists_is_ignored(self):
		_, decision = asked(parsed=setups(blocks={"kind_gone": True}, version=1))
		self.assertEqual(list(decision.model_call.question["setup"]["blocks"]), ["kind_party", "kind_note"])
		self.assertEqual(decision.facts["party_kind"], "supplier")

	def test_a_block_without_content_is_asked_without_it_but_recorded_as_sent(self):
		question, decision = asked(
			parsed=setups(blocks={"kind_reference": True}, version=1), document=Document()
		)
		self.assertNotIn("kind_reference:", question.prompt)
		self.assertIn("kind_reference", decision.model_call.question["setup"]["blocks"])

	def test_every_reading_is_asked_with_the_same_setup(self):
		made = template(readings=(Reading("text"), Reading("again")))
		script = Script(FIRST, SUPPLIER, SUPPLIER)
		decision = ask(script, parsed=setups(text="Mine.", version=1), made=made)
		self.assertEqual(len(script.questions), 2)
		self.assertEqual(script.questions[0].prompt, script.questions[1].prompt)
		self.assertEqual(decision.facts["party_kind"], "supplier")


class UnreadableSetupTest(TestCase):
	def test_an_entry_that_cannot_be_read_is_no_question(self):
		for parsed in (
			setups(mode="both"),
			parse("{"),
		):
			with self.subTest(parsed=parsed):
				script = Script(FIRST)
				decision = ask(script, parsed=parsed)
				self.assertEqual(script.questions, [])
				self.assertEqual(decision.model_call.answer, ModelAnswer.NO_ANSWER)
				self.assertIn(
					("model_setup_invalid", TEMPLATE), [(r.code, r.detail) for r in decision.reasons]
				)
				self.assertNotIn("setup", decision.model_call.question)

	def test_an_entry_of_another_question_that_cannot_be_read_does_not_matter(self):
		parsed = parse(json.dumps({"format": FORMAT, "questions": {"other.kind": {"mode": "both"}}}))
		_, decision = asked(parsed=parsed)
		self.assertEqual(decision.facts["party_kind"], "supplier")

	def test_a_block_that_cannot_make_its_content_is_a_prompt_that_failed(self):
		script = Script(FIRST)
		decision = ask(script, parsed=setups(blocks={"kind_broken": True}, version=1))
		self.assertEqual(script.questions, [])
		self.assertIn("model_prompt_failed", codes(decision))


class StoredReadingsTest(TestCase):
	def stored(self, **kwargs) -> StoredCall:
		_, decision = asked(**kwargs)
		call = StoredCall.from_json(decision.canonical_json())
		assert call is not None
		return call

	def test_the_stored_call_knows_the_setup_it_was_asked_with(self):
		call = self.stored(parsed=setups(text="Mine.", version=1))
		self.assertEqual(json.loads(call.setup)["text_version"], 1)
		self.assertEqual(self.stored(made=plain_template()).setup, "")

	def test_readings_are_used_again_for_the_same_setup(self):
		kwargs = {"parsed": setups(text="Mine.", version=1)}
		previous = self.stored(**kwargs)
		script = Script(FIRST)
		decision = ask(script, previous=previous, **kwargs)
		self.assertEqual(script.questions, [])
		self.assertEqual(decision.facts["party_kind"], "supplier")

	def test_they_are_used_again_for_the_default_setup(self):
		previous = self.stored()
		script = Script(FIRST)
		ask(script, previous=previous)
		self.assertEqual(script.questions, [])

	def test_a_changed_setup_asks_again(self):
		previous = self.stored(parsed=setups(text="Mine.", version=1))
		for changed in (
			setups(text="Another.", version=2),
			setups(text="Mine.", version=2),
			setups(text="Mine.", version=1, mode="replace"),
			setups(text="Mine.", version=1, blocks={"kind_note": False}),
			EMPTY,
		):
			with self.subTest(changed=changed):
				script = Script(FIRST, SUPPLIER)
				ask(script, previous=previous, parsed=changed)
				self.assertEqual(len(script.questions), 1)

	def test_a_call_made_before_the_setup_existed_is_asked_again(self):
		_, decision = asked()
		content = json.loads(decision.canonical_json())
		del content["model_call"]["question"]["setup"]
		previous = StoredCall.from_json(json.dumps(content))
		script = Script(FIRST, SUPPLIER)
		ask(script, previous=previous)
		self.assertEqual(len(script.questions), 1)

	def test_a_stored_setup_that_is_no_mapping_is_no_setup(self):
		_, decision = asked()
		content = json.loads(decision.canonical_json())
		content["model_call"]["question"]["setup"] = "text"
		self.assertEqual(StoredCall.from_json(json.dumps(content)).setup, "")

	def test_the_second_model_is_asked_again_only_for_what_is_missing(self):
		previous = self.stored(parsed=setups(text="Mine.", version=1))
		script, second = Script(FIRST), Script(SECOND, SUPPLIER)
		ask(script, previous=previous, parsed=setups(text="Mine.", version=1), second=second)
		self.assertEqual(script.questions, [])
		self.assertEqual(len(second.questions), 1)


class QuestionSetupTest(TestCase):
	def question(self, **changes) -> Question:
		values = {
			"template": TEMPLATE,
			"template_version": 1,
			"kind": QuestionKind.CLASSIFICATION,
			"facts_sent": {},
			"prompt": "prompt",
			"allowed": ("a", "b"),
		}
		return Question(**(values | changes))

	def test_a_question_has_no_setup_by_default(self):
		question = self.question()
		self.assertIsNone(question.setup)
		self.assertNotIn("setup", question.form())

	def test_the_setup_is_part_of_the_form_of_the_question(self):
		question = self.question(setup={"blocks": ["a"], "mode": "extend"})
		self.assertEqual(question.form()["setup"], {"blocks": ["a"], "mode": "extend"})
		self.assertEqual(canonical.canonical_json(question.form())[:1], "{")

	def test_a_setup_is_a_mapping_with_a_canonical_form(self):
		for setup in ("text", ["a"], {"a": 1.5}):
			with self.subTest(setup=setup), self.assertRaises(InvalidQuestion):
				self.question(setup=setup)


class StoredFormTest(TestCase):
	def test_the_stored_setup_round_trips_through_the_settings_text(self):
		entries = {TEMPLATE: Entry(text="Mine.", mode=Mode.REPLACE, blocks={"kind_note": False}, version=3)}
		self.assertEqual(dict(parse(dump(entries)).entries), entries)
