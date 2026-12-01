"""Rule versions: the canonical content and its hash, which a change of content changes and nothing else does; the
numbering of versions by a stable key; and the validation of a rule against what the packs declare."""

import random
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import plain
from automatisierungsbote.core.conditions import Conditions, Group, Row
from automatisierungsbote.core.questions import Choice, Classification, Extraction, Field
from automatisierungsbote.core.registry import (
	Action,
	Check,
	Comparer,
	Fact,
	FactProvider,
	FactType,
	PromptTemplate,
	Registry,
	Trigger,
)
from automatisierungsbote.core.results import CheckResult, Reason
from automatisierungsbote.core.rules import (
	CONTENT_FORMAT,
	InvalidRule,
	ModelStep,
	Rule,
	RuleRef,
	amend,
	condition_fact_types,
	confirms_key,
	content,
	needs_new_version,
	next_version,
	rule_hash,
	validate_rule,
)


def function(*arguments):
	return CheckResult("passing", True, Reason("passing"))


CONDITIONS = Conditions(
	(
		Group(
			(
				Row("counterparty_iban", "equals", "DE00123456780000000001"),
				Row("amount", "less_than", Decimal("50")),
			)
		),
		Group((Row("description", "contains", "gebühr"),)),
	)
)


def fee_rule(**changes) -> Rule:
	values = {
		"key": "bank.fees",
		"version": 1,
		"trigger": "bank_transaction.submitted",
		"conditions": CONDITIONS,
		"action": "journal_entry",
		"parameters": {"account": "4970", "cost_center": None, "limit": Decimal("50.00")},
		"checks": ("amount_matches",),
	}
	return Rule(**(values | changes))


def registry() -> Registry:
	registry = Registry()
	for declaration in (
		Trigger("bank_transaction.submitted", "Bank Transaction", "on_submit", function),
		Trigger("journal_entry.submitted", "Journal Entry", "on_submit", function),
		FactProvider(
			"bank_transaction",
			("bank_transaction.submitted",),
			(
				Fact("amount", FactType.NUMBER, "Amount"),
				Fact("counterparty_iban", FactType.CODE, "Counterparty IBAN"),
				Fact("description", FactType.TEXT, "Description"),
			),
			function,
		),
		FactProvider(
			"journal_entry", ("journal_entry.submitted",), (Fact("remark", "text", "Remark"),), function
		),
		Action("journal_entry", function, function, function),
		Action("payment_entry", function, function, function),
		Check("amount_matches", function, ("journal_entry",)),
		PromptTemplate(
			"account_choice", 2, ("description",), function, answer=Classification(("bank_fee", "other"))
		),
		PromptTemplate("account_pick", 1, ("description",), function, answer=Choice(parameter="accounts")),
		PromptTemplate(
			"invoice_fields",
			1,
			("description",),
			function,
			answer=Extraction((Field("number", FactType.CODE), Field("amount", FactType.NUMBER))),
		),
		PromptTemplate("remark_kind", 1, ("remark",), function),
	):
		registry.declare(declaration, pack="accounting")
	registry.register("check", "bare_check", function, pack="accounting")
	return registry


class RuleTest(TestCase):
	def test_a_rule_holds_its_content_frozen(self):
		parameters = {"account": "4970", "lines": [{"share": Decimal("1")}]}
		rule = fee_rule(parameters=parameters, checks=["amount_matches"])
		parameters["account"] = "1200"
		self.assertEqual(rule.parameters["account"], "4970")
		self.assertEqual(rule.checks, ("amount_matches",))
		with self.assertRaises(TypeError):
			rule.parameters["account"] = "1200"  # type: ignore[index]

	def test_a_malformed_rule_is_refused_with_every_problem(self):
		wrong = (
			({"key": "Bank Fees"}, "key"),
			({"trigger": ""}, "trigger"),
			({"action": None}, "action"),
			({"version": 0}, "version"),
			({"version": True}, "version"),
			({"conditions": None}, "not conditions"),
			({"conditions": Conditions([])}, "not conditions"),
			({"conditions": Conditions((Group([]),))}, "not a group"),
			({"conditions": Conditions(("group",))}, "not a group"),
			({"conditions": Conditions((Group(("row",)),))}, "not a row"),
			({"conditions": Conditions((Group((Row(1, "equals"),)),))}, "not a row"),
			({"conditions": Conditions((Group((Row("amount", 1),)),))}, "not a row"),
			({"conditions": Conditions((Group((Row("amount", "equals", 1.5),)),))}, "no canonical form"),
			({"parameters": None}, "not a mapping"),
			({"parameters": {"rate": 0.19}}, "no canonical form"),
			({"checks": "amount_matches"}, "list of names"),
			({"checks": ("a", "a")}, "distinct names"),
			({"checks": ("Amount",)}, "distinct names"),
			({"model_step": "account_choice"}, "not a model step"),
		)
		for changes, text in wrong:
			with self.subTest(changes=changes), self.assertRaises(InvalidRule) as raised:
				fee_rule(**changes)
			self.assertIn(text, str(raised.exception))
		with self.assertRaises(InvalidRule) as raised:
			fee_rule(key="", version=0)
		self.assertEqual(len(raised.exception.problems), 2)

	def test_a_model_step_names_template_version_and_answer(self):
		self.assertEqual(ModelStep("account_choice", 2, "account").template_version, 2)
		for arguments in (
			("Account", 1, "account"),
			("account_choice", 0, "account"),
			("account_choice", 1, ""),
		):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidRule):
				ModelStep(*arguments)

	def test_the_reference_of_a_rule(self):
		rule = fee_rule()
		self.assertEqual(rule.ref, RuleRef("bank.fees", 1, rule_hash(rule)))


class ContentTest(TestCase):
	def test_the_content_is_canonical_plain_data(self):
		rule = fee_rule(
			model_step=ModelStep("account_choice", 2, "account"), checks=("b_check", "amount_matches")
		)
		self.assertEqual(
			plain(content(rule)),
			{
				"format": CONTENT_FORMAT,
				"trigger": "bank_transaction.submitted",
				"conditions": [
					[
						{
							"fact": "counterparty_iban",
							"operator": "equals",
							"value": "DE00123456780000000001",
						},
						{"fact": "amount", "operator": "less_than", "value": {"$decimal": "50"}},
					],
					[{"fact": "description", "operator": "contains", "value": "gebühr"}],
				],
				"action": "journal_entry",
				"parameters": {"account": "4970", "cost_center": None, "limit": {"$decimal": "50"}},
				"checks": ["amount_matches", "b_check"],
				"model_step": {"template": "account_choice", "template_version": 2, "answer_as": "account"},
			},
		)
		self.assertIsNone(content(fee_rule())["model_step"])

	def test_the_hash_does_not_depend_on_key_order_or_on_what_is_not_content(self):
		randomness = random.Random(3)  # noqa: S311  invented data, not secrets
		parameters = {f"parameter_{index}": Decimal(index) / 4 for index in range(10)}
		reference = rule_hash(fee_rule(parameters=parameters))
		for _ in range(50):
			items = list(parameters.items())
			randomness.shuffle(items)
			self.assertEqual(rule_hash(fee_rule(parameters=dict(items))), reference)
		self.assertEqual(rule_hash(fee_rule(parameters=parameters, version=7, key="other.key")), reference)
		self.assertEqual(
			rule_hash(fee_rule(checks=("b", "a"))),
			rule_hash(fee_rule(checks=("a", "b"))),
		)
		self.assertEqual(
			rule_hash(fee_rule(parameters={"limit": Decimal("50.00")})),
			rule_hash(fee_rule(parameters={"limit": Decimal("50")})),
		)

	def test_every_change_of_content_changes_the_hash(self):
		released = fee_rule()
		changes = (
			{"trigger": "journal_entry.submitted"},
			{"action": "payment_entry"},
			{"parameters": {"account": "4970"}},
			{"parameters": {"account": "4970", "cost_center": None, "limit": Decimal("50.01")}},
			{"checks": ()},
			{"model_step": ModelStep("account_choice", 2, "account")},
			{"conditions": Conditions(tuple(reversed(CONDITIONS.groups)))},
			{"conditions": Conditions((CONDITIONS.groups[0],))},
			{"conditions": Conditions((Group((Row("description", "contains", "Gebühr"),)),))},
		)
		hashes = {rule_hash(released)}
		for change in changes:
			with self.subTest(change=change):
				changed = fee_rule(**change)
				self.assertTrue(needs_new_version(released, changed))
				hashes.add(rule_hash(changed))
		self.assertEqual(len(hashes), len(changes) + 1)
		self.assertFalse(needs_new_version(released, fee_rule(version=2)))


class VersionTest(TestCase):
	def test_the_next_version_of_a_key(self):
		self.assertEqual(next_version([]), 1)
		self.assertEqual(next_version([1, 3, 2]), 4)

	def test_an_amendment_keeps_the_key_and_takes_the_next_version(self):
		released = fee_rule()
		amended = amend(released, parameters={"account": "4971"})
		self.assertEqual((amended.key, amended.version), ("bank.fees", 2))
		self.assertEqual(amended.parameters["account"], "4971")
		self.assertEqual(released.version, 1)
		for changes in ({"key": "other"}, {"version": 5}):
			with self.subTest(changes=changes), self.assertRaises(InvalidRule):
				amend(released, **changes)


class ValidateTest(TestCase):
	def test_a_rule_that_fits_the_registry_compiles(self):
		compiled = validate_rule(fee_rule(model_step=ModelStep("account_choice", 2, "account")), registry())
		self.assertEqual(compiled.facts, {"amount", "counterparty_iban", "description"})
		self.assertEqual(validate_rule(fee_rule(), registry()).facts, compiled.facts)

	def test_every_problem_against_the_registry_is_reported(self):
		rule = fee_rule(
			trigger="journal_entry.submitted",
			action="payment_entry",
			checks=("amount_matches", "missing_check", "bare_check"),
			model_step=ModelStep("account_choice", 1, "account"),
		)
		with self.assertRaises(InvalidRule) as raised:
			validate_rule(rule, registry())
		self.assertEqual(
			raised.exception.problems,
			(
				"the check 'amount_matches' does not apply to the action 'payment_entry'",
				"no check is registered as 'missing_check'",
				"the check 'bare_check' was registered without a declaration",
				"the prompt template 'account_choice' is at version 2, not 1",
				"the prompt template 'account_choice' sends the fact 'description', which the trigger does not declare",
				"group 1, row 1: the fact 'counterparty_iban' is not declared for this trigger",
				"group 1, row 2: the fact 'amount' is not declared for this trigger",
				"group 2, row 1: the fact 'description' is not declared for this trigger",
			),
		)

	def test_every_problem_against_the_registry_carries_a_code_and_what_it_is_about(self):
		rule = fee_rule(
			trigger="journal_entry.submitted",
			action="payment_entry",
			checks=("amount_matches", "missing_check"),
			model_step=ModelStep("account_choice", 1, "account"),
		)
		with self.assertRaises(InvalidRule) as raised:
			validate_rule(rule, registry())
		details = raised.exception.details
		self.assertEqual(
			[(detail.code, detail.subject, detail.group, detail.row) for detail in details],
			[
				("check_not_for_action", "amount_matches", None, None),
				("check_unknown", "missing_check", None, None),
				("template_version", "2", None, None),
				("template_fact_unknown", "description", None, None),
				("fact_unknown", "counterparty_iban", 0, 0),
				("fact_unknown", "amount", 0, 1),
				("fact_unknown", "description", 1, 0),
			],
		)
		self.assertEqual(tuple(detail.message for detail in details), raised.exception.problems)
		unknown = fee_rule(
			trigger="unknown.trigger",
			action="unknown_action",
			checks=(),
			model_step=ModelStep("unknown", 1, "a"),
		)
		with self.assertRaises(InvalidRule) as raised:
			validate_rule(unknown, registry())
		self.assertEqual(
			[(detail.code, detail.subject) for detail in raised.exception.details[:3]],
			[
				("trigger_unknown", "unknown.trigger"),
				("action_unknown", "unknown_action"),
				("template_unknown", "unknown"),
			],
		)

	def test_a_model_step_needs_a_template_with_an_answer(self):
		rule = fee_rule(
			trigger="journal_entry.submitted",
			conditions=Conditions((Group((Row("remark", "contains", "fee"),)),)),
			checks=(),
			model_step=ModelStep("remark_kind", 1, "kind"),
		)
		with self.assertRaises(InvalidRule) as raised:
			validate_rule(rule, registry())
		self.assertEqual(
			[(detail.code, detail.subject) for detail in raised.exception.details],
			[("template_without_answer", "remark_kind")],
		)

	def test_a_choice_from_a_parameter_needs_the_parameter_as_a_list_of_values(self):
		for parameters in ({}, {"accounts": "4970"}, {"accounts": []}, {"accounts": ["4970", "4970"]}):
			rule = fee_rule(parameters=parameters, model_step=ModelStep("account_pick", 1, "account"))
			with self.subTest(parameters=parameters), self.assertRaises(InvalidRule) as raised:
				validate_rule(rule, registry())
			self.assertEqual(
				[(detail.code, detail.subject) for detail in raised.exception.details],
				[("choice_parameter_invalid", "accounts")],
			)
		rule = fee_rule(
			parameters={"accounts": ["4970", "4980"]}, model_step=ModelStep("account_pick", 1, "account")
		)
		self.assertTrue(validate_rule(rule, registry()))

	def test_the_answer_takes_no_name_of_a_fact_the_trigger_declares(self):
		with self.assertRaises(InvalidRule) as raised:
			validate_rule(fee_rule(model_step=ModelStep("account_choice", 2, "amount")), registry())
		self.assertEqual(
			[(detail.code, detail.subject) for detail in raised.exception.details],
			[("answer_as_taken", "amount")],
		)

	def test_conditions_may_test_the_facts_a_valid_answer_adds(self):
		rows = (Row("description", "contains", "fee"), Row("account", "equals", "bank_fee"))
		rule = fee_rule(
			conditions=Conditions((Group(rows),)), model_step=ModelStep("account_choice", 2, "account")
		)
		self.assertEqual(validate_rule(rule, registry()).facts, {"description", "account"})
		extraction = fee_rule(
			conditions=Conditions((Group((Row("invoice.amount", "greater_than", Decimal(10)),)),)),
			model_step=ModelStep("invoice_fields", 1, "invoice"),
		)
		self.assertEqual(validate_rule(extraction, registry()).facts, {"invoice.amount"})
		with self.assertRaises(InvalidRule) as raised:
			validate_rule(fee_rule(conditions=Conditions((Group(rows),))), registry())
		self.assertEqual([detail.subject for detail in raised.exception.details], ["account"])

	def test_the_facts_a_condition_may_test(self):
		trigger = "bank_transaction.submitted"
		declared = {
			"amount": FactType.NUMBER,
			"counterparty_iban": FactType.CODE,
			"description": FactType.TEXT,
		}
		self.assertEqual(condition_fact_types(registry(), trigger, None), declared)
		self.assertEqual(
			condition_fact_types(registry(), trigger, ModelStep("account_choice", 2, "account")),
			declared | {"account": FactType.CODE},
		)
		self.assertEqual(
			condition_fact_types(registry(), trigger, ModelStep("invoice_fields", 1, "invoice")),
			declared | {"invoice.number": FactType.CODE, "invoice.amount": FactType.NUMBER},
		)
		for step in (
			ModelStep("unknown", 1, "account"),
			ModelStep("remark_kind", 1, "account"),
			ModelStep("account_choice", 2, "amount"),
		):
			with self.subTest(step=step):
				self.assertEqual(condition_fact_types(registry(), trigger, step), declared)
		self.assertEqual(condition_fact_types(registry(), "unknown.trigger", None), {})

	def test_a_rule_that_is_not_well_formed_has_no_details(self):
		with self.assertRaises(InvalidRule) as raised:
			fee_rule(key="Bank Fees")
		self.assertEqual(raised.exception.details, ())

	def test_an_unknown_trigger_action_or_template_is_reported(self):
		rule = fee_rule(
			trigger="unknown.trigger",
			action="unknown_action",
			checks=(),
			model_step=ModelStep("unknown", 1, "a"),
		)
		with self.assertRaises(InvalidRule) as raised:
			validate_rule(rule, registry())
		self.assertEqual(
			raised.exception.problems[:3],
			(
				"no trigger is registered as 'unknown.trigger'",
				"no action is registered as 'unknown_action'",
				"no prompt template is registered as 'unknown'",
			),
		)


def judging() -> Registry:
	built = registry()
	built.declare(
		Comparer("bank_transaction.compared", "bank_transaction.submitted", function, same_booking=function),
		pack="accounting",
	)
	return built


class CrossCheckTest(TestCase):
	STEP = ModelStep("account_choice", 2, "account", cross_check=True)

	def test_a_cross_check_is_part_of_the_content_of_its_model_step_and_only_then(self):
		plain_step, crossing = ModelStep("account_choice", 2, "account"), self.STEP
		self.assertNotIn("cross_check", content(fee_rule(model_step=plain_step))["model_step"])
		self.assertIs(content(fee_rule(model_step=crossing))["model_step"]["cross_check"], True)
		self.assertNotEqual(
			rule_hash(fee_rule(model_step=plain_step)), rule_hash(fee_rule(model_step=crossing))
		)
		self.assertTrue(needs_new_version(fee_rule(model_step=plain_step), fee_rule(model_step=crossing)))

	def test_a_rule_says_whether_it_is_a_cross_check(self):
		self.assertTrue(fee_rule(model_step=self.STEP).cross_check)
		self.assertFalse(fee_rule(model_step=ModelStep("account_choice", 2, "account")).cross_check)
		self.assertFalse(fee_rule().cross_check)

	def test_a_model_step_is_a_cross_check_or_it_is_not(self):
		with self.assertRaises(InvalidRule):
			ModelStep("account_choice", 2, "account", cross_check="yes")  # type: ignore[arg-type]

	def test_the_answer_of_a_cross_check_adds_whether_it_confirms_the_proposal(self):
		types = condition_fact_types(registry(), "bank_transaction.submitted", self.STEP)
		self.assertEqual(types["account.confirms_proposal"], FactType.BOOLEAN)
		self.assertEqual(confirms_key("account"), "account.confirms_proposal")
		plain_types = condition_fact_types(
			registry(), "bank_transaction.submitted", ModelStep("account_choice", 2, "account")
		)
		self.assertNotIn("account.confirms_proposal", plain_types)

	def test_a_cross_check_is_valid_on_a_trigger_whose_comparer_can_tell_and_on_none_else(self):
		rule = fee_rule(model_step=self.STEP)
		validate_rule(rule, judging())
		for built in (registry(), self.silent()):
			with self.subTest(built=built), self.assertRaises(InvalidRule) as raised:
				validate_rule(rule, built)
			self.assertEqual([item.code for item in raised.exception.details], ["cross_check_unsupported"])
			self.assertEqual(raised.exception.details[0].subject, "bank_transaction.submitted")

	def silent(self) -> Registry:
		built = registry()
		built.declare(
			Comparer("bank_transaction.compared", "bank_transaction.submitted", function), pack="accounting"
		)
		return built

	def test_a_cross_check_with_a_template_without_an_answer_names_every_problem(self):
		rule = fee_rule(model_step=ModelStep("remark_kind", 1, "kind", cross_check=True))
		with self.assertRaises(InvalidRule) as raised:
			validate_rule(rule, registry())
		self.assertEqual(
			[item.code for item in raised.exception.details],
			["cross_check_unsupported", "template_fact_unknown", "template_without_answer"],
		)
