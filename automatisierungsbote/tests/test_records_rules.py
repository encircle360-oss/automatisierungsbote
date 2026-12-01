"""The fields of a rule document as the core's rule version: its name, its checks, its model step and parameters,
the role a person acts in, the change of state each button asks for, and the mode an amendment starts in."""

from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.conditions import Conditions, Group, Operator, Row
from automatisierungsbote.core.lifecycle import ENGINE, MANAGER, Mode, RuleState
from automatisierungsbote.core.rules import ModelStep, Rule
from automatisierungsbote.records.rules import (
	STATE_CHANGES,
	FieldProblem,
	InvalidFields,
	acting_role,
	amended_mode,
	declares_cross_check,
	model_step_of,
	parse_checks,
	rule_from_fields,
	rule_name,
	state_target,
)

CONDITIONS = Conditions((Group((Row("amount", Operator.LESS_THAN, Decimal("50")),)),))
FIELDS = {
	"rule_key": "bank.fees",
	"version": 2,
	"trigger": "bank_transaction.submitted",
	"action": "journal_entry",
	"parameters": '{"account": "4970", "limit": 50.00}',
	"checks": "amount_limit\nnot_stopped\n",
	"prompt_template": None,
	"template_version": 0,
	"answer_as": "",
}


def problems(**changes) -> tuple[FieldProblem, ...]:
	with TestCase().assertRaises(InvalidFields) as raised:
		rule_from_fields(FIELDS | changes, CONDITIONS)
	return raised.exception.problems


class RuleFromFieldsTest(TestCase):
	def test_builds_the_rule_version_of_the_document(self):
		self.assertEqual(
			rule_from_fields(FIELDS, CONDITIONS),
			Rule(
				key="bank.fees",
				version=2,
				trigger="bank_transaction.submitted",
				conditions=CONDITIONS,
				action="journal_entry",
				parameters={"account": "4970", "limit": Decimal("50.00")},
				checks=("amount_limit", "not_stopped"),
			),
		)

	def test_a_model_step_needs_its_template_version_and_answer(self):
		rule = rule_from_fields(
			FIELDS | {"prompt_template": "account_choice", "template_version": 3, "answer_as": "account"},
			CONDITIONS,
		)
		self.assertEqual(rule.model_step, ModelStep("account_choice", 3, "account"))
		for changes in (
			{"prompt_template": "account_choice"},
			{"template_version": 1},
			{"answer_as": "account"},
			{"prompt_template": "Account Choice", "template_version": 1, "answer_as": "account"},
		):
			with self.subTest(changes=changes):
				self.assertEqual(
					problems(**changes), (FieldProblem("prompt_template", "model_step_incomplete"),)
				)

	def test_the_model_step_of_the_fields_is_read_on_its_own_or_none(self):
		step = {"prompt_template": "account_choice", "template_version": 3, "answer_as": "account"}
		self.assertEqual(model_step_of(FIELDS | step), ModelStep("account_choice", 3, "account"))
		self.assertIsNone(model_step_of(FIELDS))
		self.assertIsNone(model_step_of(FIELDS | {"prompt_template": "account_choice"}))

	def test_names_each_field_that_is_not_well_formed(self):
		self.assertEqual(
			problems(rule_key="Bank Fees", trigger="", action=None, parameters="[1]", checks="ok\nNot OK"),
			(
				FieldProblem("rule_key", "name_invalid", "Bank Fees"),
				FieldProblem("trigger", "name_invalid", ""),
				FieldProblem("action", "name_invalid", ""),
				FieldProblem("parameters", "parameters_invalid"),
				FieldProblem("checks", "checks_invalid", "Not OK"),
			),
		)

	def test_the_version_is_a_whole_number_from_1(self):
		self.assertEqual(problems(version=0), (FieldProblem("version", "version_invalid"),))

	def test_empty_parameters_and_checks_are_none(self):
		rule = rule_from_fields(FIELDS | {"parameters": "", "checks": None}, CONDITIONS)
		self.assertEqual((dict(rule.parameters), rule.checks), ({}, ()))


class ChecksTest(TestCase):
	def test_one_check_per_line(self):
		self.assertEqual(parse_checks(" a \n\nb.c\n"), ("a", "b.c"))
		self.assertEqual(parse_checks(None), ())

	def test_a_check_named_twice_is_refused(self):
		with self.assertRaises(ValueError) as raised:
			parse_checks("a\na")
		self.assertEqual(str(raised.exception), "a")


class NamesAndRolesTest(TestCase):
	def test_a_version_is_named_by_its_key_and_number(self):
		self.assertEqual(rule_name("bank.fees", 3), "bank.fees-v3")

	def test_a_person_acts_as_manager_before_engine(self):
		self.assertEqual(acting_role(["Accounts User", ENGINE, MANAGER]), MANAGER)
		self.assertEqual(acting_role([ENGINE, "System Manager"]), ENGINE)
		self.assertEqual(acting_role(["System Manager", "Accounts Manager"]), "")

	def test_each_button_asks_for_one_state(self):
		self.assertEqual(
			STATE_CHANGES,
			{
				"suspend": RuleState.SUSPENDED,
				"resume": RuleState.RELEASED,
				"retire": RuleState.RETIRED,
				"discard": RuleState.RETIRED,
			},
		)
		self.assertIs(state_target("resume"), RuleState.RELEASED)
		with self.assertRaises(ValueError):
			state_target("release")

	def test_an_amendment_starts_where_the_version_was_but_never_automatic(self):
		for mode in Mode:
			with self.subTest(mode=mode):
				self.assertIs(amended_mode(mode), Mode.SHADOW if mode == Mode.AUTOMATIC else mode)


class StoredHashTest(TestCase):
	def test_a_rule_as_its_document_stores_it_keeps_the_hash_it_was_released_with(self):
		"""The fields of a released rule are read as they were stored before the form offered controls for them: the
		checks one per line, the parameters as JSON and the values of the conditions as text. The hash of such a rule
		is pinned here, so that a change of how the form edits a field never changes the hash of a released rule."""
		from automatisierungsbote.core.registry import FactType
		from automatisierungsbote.core.rules import rule_hash
		from automatisierungsbote.records.conditions import ConditionRow, to_conditions

		rows = [
			ConditionRow(1, "direction", "equals", "withdrawal"),
			ConditionRow(1, "amount", "between", "0,01", "50"),
			ConditionRow(
				2, "counterparty_iban", "is one of", "DE89 1234 5678 0000 0000 01\nDE02123456780000000002"
			),
			ConditionRow(2, "reference", "is not set"),
		]
		types = {
			"direction": FactType.CODE,
			"amount": FactType.NUMBER,
			"counterparty_iban": FactType.CODE,
			"reference": FactType.TEXT,
		}
		fields = {
			"rule_key": "bank.fee.ex",
			"version": 3,
			"trigger": "bank.transaction_submitted",
			"action": "bank.fee",
			"parameters": '{"max_amount": 50.00, "phrases": ["Entgelt"], "remark": "Fee {bank_transaction}"}',
			"checks": "bank.stop_list\nbank.amount_cap\n",
		}
		self.assertEqual(
			rule_hash(rule_from_fields(fields, to_conditions(rows, types))),
			"6c9c980c02db057f5aba594340ab23c3a125c5ca653246af0fd975875a44ec99",
		)


STEP = {"prompt_template": "account_choice", "template_version": 3, "answer_as": "account"}


class CrossCheckTest(TestCase):
	def test_the_parameter_cross_check_makes_the_model_step_a_cross_check_and_is_not_a_parameter(self):
		rule = rule_from_fields(
			FIELDS | STEP | {"parameters": '{"account": "4970", "cross_check": true}'}, CONDITIONS
		)
		self.assertEqual(rule.model_step, ModelStep("account_choice", 3, "account", cross_check=True))
		self.assertTrue(rule.cross_check)
		self.assertEqual(dict(rule.parameters), {"account": "4970"})
		self.assertEqual(
			model_step_of(FIELDS | STEP | {"parameters": '{"cross_check": true}'}), rule.model_step
		)

	def test_without_the_parameter_the_model_step_is_no_cross_check(self):
		for parameters in ('{"account": "4970"}', "", None):
			with self.subTest(parameters=parameters):
				fields = FIELDS | STEP | {"parameters": parameters}
				self.assertFalse(rule_from_fields(fields, CONDITIONS).cross_check)

	def test_the_parameter_is_true_or_it_is_not_there(self):
		for value in ("false", '"yes"', "1", "null"):
			with self.subTest(value=value):
				self.assertEqual(
					problems(**STEP, parameters=f'{{"cross_check": {value}}}'),
					(FieldProblem("parameters", "cross_check_invalid"),),
				)

	def test_only_a_rule_with_a_model_step_can_be_a_cross_check(self):
		self.assertEqual(
			problems(parameters='{"cross_check": true}'),
			(FieldProblem("parameters", "cross_check_without_model_step"),),
		)

	def test_the_fields_declare_a_cross_check_only_by_true(self):
		self.assertTrue(declares_cross_check({"parameters": '{"cross_check": true}'}))
		for parameters in (
			'{"cross_check": 1}',
			'{"cross_check": "true"}',
			"{}",
			"",
			None,
			"[1]",
			"not json",
		):
			with self.subTest(parameters=parameters):
				self.assertFalse(declares_cross_check({"parameters": parameters}))
