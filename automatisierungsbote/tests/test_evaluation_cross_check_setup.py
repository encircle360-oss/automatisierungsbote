"""The question of a cross-check is made like any other model question: with the setup the company stored for its
template, which the decision records."""

import json
from dataclasses import replace
from unittest import TestCase

from automatisierungsbote.core.context import text_hash
from automatisierungsbote.core.registry import ContextBlock, Entry, Kind
from automatisierungsbote.core.setups import FORMAT, parse
from automatisierungsbote.tests.test_evaluation_cross_check import (
	CANDIDATES,
	crosscheck,
	deterministic,
	registry,
	run,
)

TEMPLATE = "party.kind"
BLOCK = ContextBlock("kind_candidates", "Candidates", lambda facts: facts.get(CANDIDATES), required=True)


def compose(facts, request):
	return "\n".join(["task", request.guidance, *(f"{n}: {request.content[n]}" for n in request.blocks)])


def blocked():
	built = registry()
	built.declare(BLOCK, pack="test")
	key = (Kind.PROMPT_TEMPLATE, TEMPLATE)
	old = built._entries[key]
	template = replace(old.declaration, blocks=(BLOCK.name,), guidance="Shipped.", compose=compose)
	built._entries[key] = Entry(old.kind, old.name, old.pack, template.render, template)
	return built


def stored(**entry):
	return parse(json.dumps({"format": FORMAT, "questions": {TEMPLATE: entry}}))


class CrossCheckSetupTest(TestCase):
	def asked(self, **options):
		evaluated, model = run([deterministic(), crosscheck()], built=blocked(), **options)
		return evaluated.decision, model.questions[0]

	def test_the_question_of_a_cross_check_is_made_from_the_setup_of_the_company(self):
		decision, question = self.asked(setups=stored(text="Weigh the age.", version=2))
		self.assertIn("Additional guidance of the operator:\nWeigh the age.", question.prompt)
		recorded = decision.model_call.question["setup"]
		self.assertEqual(
			(recorded["text_version"], recorded["text_sha256"]), (2, text_hash("Weigh the age."))
		)
		self.assertIsNotNone(decision.cross_check)

	def test_without_a_stored_setup_the_defaults_are_asked_and_recorded(self):
		decision, question = self.asked()
		self.assertIn("Shipped.", question.prompt)
		self.assertEqual(list(decision.model_call.question["setup"]["blocks"]), [BLOCK.name])

	def test_a_setup_that_cannot_be_read_asks_nothing(self):
		evaluated, model = run([deterministic(), crosscheck()], built=blocked(), setups=stored(mode="both"))
		self.assertEqual(model.questions, [])
		self.assertIn("model_setup_invalid", [r.code for r in evaluated.decision.reasons])
