"""The example of a model step in the accounting pack: a prompt template that classifies the kind of a bank row from
its text, its counterparty name and its bank transaction code, and the action that only shows the label on the
proposal and posts nothing."""

from unittest import TestCase

from automatisierungsbote.core.canonical import freeze
from automatisierungsbote.core.questions import Classification, Question, QuestionKind, read_answer
from automatisierungsbote.core.registry import Registry
from automatisierungsbote.core.rules import ModelStep, validate_rule
from automatisierungsbote.packs import accounting
from automatisierungsbote.packs.accounting import labels

FACTS = {
	"bank_transaction": "ACC-BTN-2026-00042",
	"description": "Kontofuehrung November",
	"counterparty_name": "Example Bank AG",
	"bank_transaction_code": "805",
	"amount": 7,
}


def parameters(answer_as: str | None = "row_kind") -> dict:
	rule = {"key": "bank.row_kind", "version": 1, "company": "Example GmbH"}
	if answer_as is not None:
		rule["answer_as"] = answer_as
	return freeze({"rule": rule})


class TemplateTest(TestCase):
	def test_the_template_asks_for_one_of_a_fixed_set_of_kinds(self):
		template = labels.TEMPLATE
		self.assertEqual((template.name, template.version), ("bank.row_kind", 1))
		self.assertEqual(template.facts, ("description", "counterparty_name", "bank_transaction_code"))
		self.assertEqual(template.required, ("description",))
		self.assertIsNone(template.redact)
		self.assertEqual(
			template.answer,
			Classification(
				("transfer", "invoice_payment", "fee", "interest", "tax_or_social_security", "wages", "other")
			),
		)

	def test_the_prompt_names_each_kind_and_the_facts_sent(self):
		prompt = labels.render(
			{key: FACTS[key] for key in ("description", "counterparty_name", "bank_transaction_code")}
		)
		for text in (*labels.KINDS, "Kontofuehrung November", "Example Bank AG", "805"):
			with self.subTest(text=text):
				self.assertIn(text, prompt)
		self.assertNotIn("ACC-BTN", prompt)
		self.assertIn("Counterparty: unknown", labels.render({"description": "Zinsen"}))

	def test_a_label_of_the_set_is_a_valid_answer_and_anything_else_is_not(self):
		question = Question(
			labels.TEMPLATE.name,
			1,
			QuestionKind.CLASSIFICATION,
			{"description": "x"},
			"prompt",
			labels.KINDS,
		)
		self.assertTrue(read_answer(question, '{"answer": "tax_or_social_security"}', "row_kind").valid)
		self.assertFalse(read_answer(question, '{"answer": "salary"}', "row_kind").valid)


class LabelActionTest(TestCase):
	def test_the_preview_shows_the_label_and_the_reason_and_posts_nothing(self):
		preview = labels.build(freeze(FACTS | {"row_kind": "fee"}), parameters())
		self.assertEqual(
			preview,
			{
				"bank_transaction": "ACC-BTN-2026-00042",
				"label": "fee",
				"reason": "row_kind_classified",
				"posting": None,
			},
		)

	def test_without_a_label_of_the_set_the_preview_says_so(self):
		for facts, given in (
			(FACTS, parameters()),
			(FACTS | {"row_kind": "salary"}, parameters()),
			(FACTS | {"row_kind": "fee"}, parameters(None)),
			(FACTS | {"row_kind": "fee"}, freeze({})),
		):
			with self.subTest(facts=facts, parameters=given):
				preview = labels.build(freeze(facts), given)
				self.assertEqual((preview["label"], preview["reason"]), (None, "row_kind_unknown"))
		self.assertIsNone(labels.build(freeze({}), parameters())["bank_transaction"])

	def test_the_action_posts_nothing_and_has_nothing_to_undo(self):
		with self.assertRaises(labels.LabelOnly):
			labels.execute({"label": "fee"})
		with self.assertRaises(labels.LabelOnly):
			labels.undo({"doctype": "Journal Entry", "name": "ACC-JV-2026-00001"}, "wrong")


class DeclarationTest(TestCase):
	def test_the_pack_declares_the_template_and_the_label_action(self):
		registry = Registry()
		accounting.register(registry)
		self.assertIs(registry.prompt_template(labels.ROW_KIND), labels.TEMPLATE)
		action = registry.action(labels.LABEL)
		self.assertEqual(
			(action.build, action.execute, action.undo), (labels.build, labels.execute, labels.undo)
		)
		self.assertEqual(registry.checks_for(labels.LABEL), ())
		self.assertFalse(action.compared)
		self.assertTrue(
			all(registry.action(name).compared for name in registry.names("action") if name != labels.LABEL)
		)

	def test_a_rule_may_put_the_label_on_the_proposal_of_any_bank_row(self):
		from automatisierungsbote.core.conditions import Conditions, Group, Row
		from automatisierungsbote.core.rules import Rule

		registry = Registry()
		accounting.register(registry)
		rule = Rule(
			key="bank.row_kind",
			version=1,
			trigger=accounting.TRIGGER,
			conditions=Conditions((Group((Row("description", "is_set"),)),)),
			action=labels.LABEL,
			model_step=ModelStep(labels.ROW_KIND, 1, "row_kind"),
		)
		self.assertEqual(validate_rule(rule, registry).facts, {"description"})
