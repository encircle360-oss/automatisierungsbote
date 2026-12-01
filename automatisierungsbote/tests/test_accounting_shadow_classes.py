"""A rule in the mode Shadow never changes what a person sees or what is booked: every row of the scenarios of the
pack is evaluated without the four rules of the classes of a choice and with them released in Shadow, with the model
answering well, wrongly, with none, with nothing usable and not at all, and the decisions are the same. The rule
that confirms a proposal is a cross-check: in the mode Shadow it is still asked about a proposal that a person sees and
names its result among the reasons, and where it confirms, its shadow decision replaces the proposal
(`test_evaluation_cross_check.py`); only the other three are covered here, and that rule in the mode Proposal in the
mixed state. Where no other
rule has a result, the Shadow rules decide the case with a shadow decision, which nobody is shown. The mixed state, the
rule that confirms a proposal in the mode Proposal and the others in Shadow, decides as that rule alone."""

import json
from itertools import product
from unittest import TestCase

from automatisierungsbote.core.decision import Subject
from automatisierungsbote.core.evaluation import Case, ReleasedRule, evaluate_case
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.outcome import Outcome
from automatisierungsbote.core.questions import Question, RawAnswer
from automatisierungsbote.core.registry import Comparer, FactProvider
from automatisierungsbote.core.rules import RuleRef, rule_hash
from automatisierungsbote.packs.accounting import candidates, choice_template, comparison
from automatisierungsbote.packs.accounting.candidates import CANDIDATE_FACTS
from automatisierungsbote.packs.accounting.choice_classes import ACCOUNT_KINDS_PROVIDED, kinds_text
from automatisierungsbote.packs.accounting.starter import starter_rules
from automatisierungsbote.tests.test_accounting_choice_classes import invoice, party
from automatisierungsbote.tests.test_accounting_shapes import (
	BY_NAME,
	COMPANY,
	NAMES,
	TRIGGER,
	WITH_SERVICE,
	registry,
	released,
)
from automatisierungsbote.tests.test_accounting_starter import as_loaded

MODEL = "example-model (custom/example-1)"
ENTRIES = [invoice(1, document="PINV-0001"), party(2)]
CLASS_CASES = ("choice_confirms", "choice_number", "choice_internal", "choice_open")
ANSWERS = ("1", "2", "none", "not a candidate", "not json", None)


def candidate_facts(document):
	return {
		**candidates.facts(ENTRIES),
		"candidate_account_kinds": kinds_text({}),
	}


def scenario_registry(settings):
	found = registry(settings)
	found.declare(
		FactProvider(
			"bank.candidates", (TRIGGER,), (*CANDIDATE_FACTS, ACCOUNT_KINDS_PROVIDED), candidate_facts
		),
		pack="t",
	)
	for block in choice_template.CONTEXT_BLOCKS:
		found.declare(block, pack="t")
	found.declare(choice_template.TEMPLATE, pack="t")
	found.declare(
		Comparer(
			"bank.compared",
			TRIGGER,
			lambda document, preview: None,
			same_booking=comparison.same_booking,
		),
		pack="t",
	)
	return found


class Model:
	def __init__(self, answer):
		self.answer, self.questions = answer, []

	def __call__(self, question: Question) -> RawAnswer:
		self.questions.append(question)
		sent = dict(question.facts_sent)
		quote = next(
			(str(sent[name]).split()[0] for name in ("description", "counterparty_name") if sent.get(name)),
			"",
		)
		source = "description" if sent.get("description") else "counterparty_name"
		if self.answer in (None, "not json"):
			text = self.answer or ""
		elif self.answer == "none" or not quote:
			text = json.dumps({"answer": "none"})
		else:
			text = json.dumps({"answer": self.answer, "evidence": {"source": source, "quote": quote}})
		return RawAnswer(text, MODEL, 10)


def class_rules(modes):
	"""The four starter rules of the classes, released in the given modes by case."""
	rules, _missing = starter_rules(WITH_SERVICE, "ext")
	found = []
	for rule in rules:
		if rule.case in modes:
			core = as_loaded(rule)
			found.append(ReleasedRule(RuleRef(rule.key, 1, rule_hash(core)), modes[rule.case], core))
	return found


def decide(name, rules, answer, *, allowed=True):
	found = scenario_registry(WITH_SERVICE)
	(trigger,) = found.triggers_of("Bank Transaction")
	model = Model(answer)
	case = Case(
		Subject("Bank Transaction", name),
		1,
		(trigger,),
		BY_NAME[name],
		automatic_allowed=False,
		company=COMPANY,
		model=MODEL,
		ask=model,
		model_steps_allowed=allowed,
	)
	evaluated = evaluate_case(case, found, rules)
	return evaluated.decision, model


def deterministic(mode):
	found = scenario_registry(WITH_SERVICE)
	return tuple(
		ReleasedRule(item.ref, mode, item.rule) for item in released(WITH_SERVICE, found.fact_types(TRIGGER))
	)


def seen(decision):
	"""What a person is shown: a decision in the mode Proposal or Automatic that is not none."""
	if decision.outcome == Outcome.NONE or decision.mode not in (Mode.PROPOSAL, Mode.AUTOMATIC):
		return None
	return (
		decision.outcome,
		decision.mode,
		decision.execute,
		decision.rules,
		decision.reasons,
		decision.preview,
	)


class ShadowChangesNothingTest(TestCase):
	def test_every_row_has_the_decision_it_had_without_the_rules_or_a_shadow_decision_nobody_sees(self):
		shadow = class_rules(dict.fromkeys(CLASS_CASES[1:], Mode.SHADOW))
		for mode, answer, allowed in product((Mode.SHADOW, Mode.PROPOSAL), ANSWERS, (True, False)):
			rules = deterministic(mode)
			for name in NAMES:
				with self.subTest(mode=mode, answer=answer, allowed=allowed, row=name):
					without, _asked = decide(name, rules, answer, allowed=allowed)
					with_rules, _model = decide(name, (*rules, *shadow), answer, allowed=allowed)
					if without.outcome != Outcome.NONE:
						self.assertEqual(with_rules, without)
					else:
						self.assertIsNone(seen(with_rules))
						self.assertIsNone(seen(without))

	def test_a_row_another_rule_decides_is_not_asked_at_all(self):
		shadow = class_rules(dict.fromkeys(CLASS_CASES[1:], Mode.SHADOW))
		rules = deterministic(Mode.PROPOSAL)
		decided = [name for name in NAMES if decide(name, rules, "1")[0].outcome != Outcome.NONE]
		self.assertTrue(decided)
		for name in decided:
			with self.subTest(row=name):
				self.assertEqual(decide(name, (*rules, *shadow), "1")[1].questions, [])

	def test_a_row_no_other_rule_takes_is_asked_once_and_decided_in_the_mode_shadow(self):
		shadow = class_rules(dict.fromkeys(CLASS_CASES, Mode.SHADOW))
		rules = deterministic(Mode.PROPOSAL)
		open_rows = [name for name in NAMES if decide(name, rules, "1")[0].outcome == Outcome.NONE]
		self.assertTrue(open_rows)
		for name in open_rows:
			with self.subTest(row=name):
				decision, model = decide(name, (*rules, *shadow), "2")
				self.assertEqual(len(model.questions), 1)
				self.assertEqual(decision.mode, Mode.SHADOW)
				self.assertEqual([ref.key.split(".")[1] for ref in decision.rules], ["choice_open"])
				self.assertFalse(decision.execute)
				self.assertIsNone(seen(decision))

	def test_a_row_no_other_rule_takes_without_a_model_is_left_as_it_was(self):
		shadow = class_rules(dict.fromkeys(CLASS_CASES[1:], Mode.SHADOW))
		rules = deterministic(Mode.PROPOSAL)
		for name in NAMES:
			with self.subTest(row=name):
				without = decide(name, rules, None, allowed=False)[0]
				with_rules = decide(name, (*rules, *shadow), None, allowed=False)[0]
				if without.outcome != Outcome.NONE:
					self.assertEqual(with_rules, without)
				self.assertIsNone(seen(with_rules) if without.outcome == Outcome.NONE else None)


class MixedStateTest(TestCase):
	"""The rule that confirms a proposal in the mode Proposal, the others in Shadow."""

	MODES = {"choice_confirms": Mode.PROPOSAL} | dict.fromkeys(CLASS_CASES[1:], Mode.SHADOW)

	def test_the_decisions_are_those_of_the_rule_that_confirms_alone(self):
		alone = class_rules({"choice_confirms": Mode.PROPOSAL})
		mixed = class_rules(self.MODES)
		for mode, answer in product((Mode.SHADOW, Mode.PROPOSAL), ANSWERS):
			rules = deterministic(mode)
			for name in NAMES:
				with self.subTest(mode=mode, answer=answer, row=name):
					one, _asked = decide(name, (*rules, *alone), answer)
					many, model = decide(name, (*rules, *mixed), answer)
					if one.outcome != Outcome.NONE:
						self.assertEqual(many, one)
					else:
						self.assertIsNone(seen(many))
					self.assertLessEqual(len(model.questions), 1)

	def test_a_proposal_of_a_rule_in_the_mode_proposal_is_asked_once_whatever_the_rules_beside_it(self):
		rules = deterministic(Mode.PROPOSAL)
		mixed = class_rules(self.MODES)
		proposed = [
			name
			for name in NAMES
			if decide(name, rules, "1")[0].outcome == Outcome.PROPOSAL
			and decide(name, rules, "1")[0].mode == Mode.PROPOSAL
		]
		self.assertTrue(proposed)
		for name in proposed:
			with self.subTest(row=name):
				decision, model = decide(name, (*rules, *mixed), "1")
				self.assertEqual(len(model.questions), 1)
				self.assertEqual(decision.mode, Mode.PROPOSAL)
				self.assertIsNotNone(decision.cross_check)
