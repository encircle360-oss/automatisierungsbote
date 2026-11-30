"""The parameters of a rule as the form edits them: each parameter its action declares as a value for its control,
read back exactly, and everything else kept as JSON beside them, so that nothing a person wrote by hand is lost."""

from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.core.registry import Parameter, ParameterType
from automatisierungsbote.packs.accounting.actions import PARAMETERS
from automatisierungsbote.packs.accounting.starter import starter_rules
from automatisierungsbote.records.parameters import (
	InvalidParameters,
	ParameterProblem,
	build_parameters,
	editor_values,
	parameters_text,
)
from automatisierungsbote.records.values import StoredValueError, parse_object
from automatisierungsbote.tests.test_accounting_starter import FULL

DECLARED = (
	Parameter("max_amount", ParameterType.NUMBER, "Largest Amount"),
	Parameter("phrases", ParameterType.LINES, "Phrases"),
	Parameter("accept_unknown", ParameterType.CHECK, "Accept"),
	Parameter("remark", ParameterType.TEXT, "Remark", placeholders=("amount", "rule_key")),
	Parameter("note", ParameterType.TEXT, "Note"),
)


def problems(values: dict, other: object = "") -> list[ParameterProblem]:
	with TestCase().assertRaises(InvalidParameters) as raised:
		build_parameters(DECLARED, values, other)
	return list(raised.exception.problems)


class EditorValuesTest(TestCase):
	def test_each_declared_parameter_as_the_value_of_its_control_and_the_rest_beside_them(self):
		stored = (
			'{"max_amount": 100.50, "phrases": ["Gebühr", "Entgelt"], "accept_unknown": true,'
			' "remark": "Fee {amount}", "codes": ["A1"], "limit": 2.0}'
		)
		values, other = editor_values(DECLARED, stored)
		self.assertEqual(
			values,
			{
				"max_amount": "100.5",
				"phrases": "Gebühr\nEntgelt",
				"accept_unknown": True,
				"remark": "Fee {amount}",
				"note": "",
			},
		)
		self.assertEqual(other, {"codes": ["A1"], "limit": Decimal("2.0")})

	def test_a_missing_parameter_is_an_empty_control_and_nothing_is_no_parameter(self):
		for stored in (None, "", " ", "{}"):
			with self.subTest(stored=stored):
				self.assertEqual(
					editor_values(DECLARED, stored),
					(
						{"max_amount": "", "phrases": "", "accept_unknown": False, "remark": "", "note": ""},
						{},
					),
				)
		self.assertEqual(editor_values((), '{"a": 1}'), ({}, {"a": 1}))

	def test_a_whole_number_reads_as_it_was_written(self):
		values, other = editor_values(DECLARED, '{"max_amount": 100}')
		self.assertEqual((values["max_amount"], other), ("100", {}))
		self.assertEqual(editor_values(DECLARED, '{"max_amount": -0.5}')[0]["max_amount"], "-0.5")
		self.assertEqual(editor_values(DECLARED, '{"max_amount": 2.00}')[0]["max_amount"], "2.0")

	def test_a_value_that_does_not_fit_its_control_stays_beside_the_controls_unchanged(self):
		"""A control would change it, so it stays where the person sees it as it is."""
		misfits = {
			"max_amount": ("100", True, None, [1]),
			"phrases": ("Gebühr", [1], [" Gebühr"], [""], ["a\nb"], []),
			"accept_unknown": (1, "true", None),
			"remark": (5, " Fee", "", None),
		}
		for key, wrong in misfits.items():
			for value in wrong:
				with self.subTest(key=key, value=value):
					stored = {key: value}
					values, other = editor_values(DECLARED, canonical_json(stored))
					self.assertEqual(other, stored)
					self.assertIn(values[key], ("", False))

	def test_a_check_that_is_off_shows_as_off(self):
		self.assertEqual(
			editor_values(DECLARED, '{"accept_unknown": false}'), (editor_values(DECLARED, "")[0], {})
		)

	def test_parameters_that_are_no_json_object_with_exact_numbers_are_refused(self):
		for stored in ("[]", "{", '{"a": NaN}', '"text"', '{"max_amount": 1e400}'):
			with self.subTest(stored=stored), self.assertRaises(StoredValueError):
				editor_values(DECLARED, stored)


class BuildParametersTest(TestCase):
	def test_the_controls_and_the_other_parameters_become_one_object(self):
		built = build_parameters(
			DECLARED,
			{
				"max_amount": " 100,50 ",
				"phrases": "Gebühr\n\n  Entgelt  \n",
				"accept_unknown": 1,
				"remark": " Fee {amount} of {rule_key} ",
				"note": "",
			},
			'{"codes": ["A1"], "limit": 2.0}',
		)
		self.assertEqual(
			built,
			{
				"max_amount": Decimal("100.50"),
				"phrases": ["Gebühr", "Entgelt"],
				"accept_unknown": True,
				"remark": "Fee {amount} of {rule_key}",
				"codes": ["A1"],
				"limit": Decimal("2.0"),
			},
		)
		self.assertIsInstance(built["max_amount"], Decimal)

	def test_a_number_is_read_exactly_and_one_written_without_a_fraction_is_an_integer(self):
		for typed, expected in (
			("100", 100),
			("100.00", Decimal("100.00")),
			("-3", -3),
			("+7.25", Decimal("7.25")),
			("0,1", Decimal("0.1")),
			(5, 5),
		):
			with self.subTest(typed=typed):
				value = build_parameters(DECLARED, {"max_amount": typed})["max_amount"]
				self.assertEqual(value, expected)
				self.assertIs(type(value), type(expected))

	def test_a_number_that_is_not_exact_or_not_written_plainly_is_refused(self):
		for typed in ("1.000,50", "1e3", "12 EUR", "abc", ".5", "5.", 1.5, True, [1]):
			with self.subTest(typed=typed):
				self.assertEqual(
					problems({"max_amount": typed}),
					[ParameterProblem("max_amount", "number_invalid", str(typed))],
				)

	def test_empty_controls_and_a_check_that_is_off_leave_their_parameter_out(self):
		for empty in (
			{},
			{"max_amount": " ", "phrases": "\n", "accept_unknown": 0, "remark": "  ", "note": None},
		):
			with self.subTest(values=empty):
				self.assertEqual(build_parameters(DECLARED, empty, None), {})
		for off in (False, 0, "0", "", None):
			with self.subTest(off=off):
				self.assertEqual(build_parameters(DECLARED, {"accept_unknown": off}), {})
		for on in (True, 1, "1"):
			with self.subTest(on=on):
				self.assertEqual(build_parameters(DECLARED, {"accept_unknown": on}), {"accept_unknown": True})

	def test_lines_come_as_text_or_as_a_list(self):
		self.assertEqual(
			build_parameters(DECLARED, {"phrases": [" Gebühr ", "", "Entgelt"]}),
			{"phrases": ["Gebühr", "Entgelt"]},
		)
		self.assertEqual(problems({"phrases": 5}), [ParameterProblem("phrases", "lines_invalid", "5")])
		self.assertEqual(
			problems({"phrases": ["a", 1]}), [ParameterProblem("phrases", "lines_invalid", "['a', 1]")]
		)

	def test_a_text_uses_only_its_placeholders_and_no_brace_of_its_own(self):
		self.assertEqual(
			problems({"remark": "Fee {amount} {currency} {}"}),
			[
				ParameterProblem("remark", "placeholder_unknown", "currency"),
				ParameterProblem("remark", "placeholder_unknown", ""),
			],
		)
		for remark in ("Fee {amount", "Fee amount}", "{{amount}}"):
			with self.subTest(remark=remark):
				self.assertEqual(
					problems({"remark": remark}), [ParameterProblem("remark", "brace_invalid", remark)]
				)
		self.assertEqual(build_parameters(DECLARED, {"note": "{anything}"}), {"note": "{anything}"})
		self.assertEqual(problems({"note": 5}), [ParameterProblem("note", "text_invalid", "5")])

	def test_a_check_that_is_neither_on_nor_off_is_refused(self):
		self.assertEqual(
			problems({"accept_unknown": "yes"}), [ParameterProblem("accept_unknown", "check_invalid", "yes")]
		)

	def test_a_control_the_action_does_not_declare_is_refused(self):
		self.assertEqual(problems({"codes": "A1"}), [ParameterProblem("codes", "parameter_unknown", "codes")])

	def test_the_other_parameters_are_a_json_object_with_exact_numbers_and_repeat_no_control(self):
		for other in ("[]", "{", '{"limit": 1.5e400}', '{"$decimal": "1"}', 5):
			with self.subTest(other=other):
				self.assertEqual(problems({}, other), [ParameterProblem("", "other_invalid", "")])
		self.assertEqual(
			problems({"max_amount": "5", "remark": "Fee"}, '{"max_amount": 6, "remark": "", "codes": []}'),
			[
				ParameterProblem("", "other_repeats", "max_amount"),
				ParameterProblem("", "other_repeats", "remark"),
			],
		)
		self.assertEqual(
			build_parameters(DECLARED, {}, {"max_amount": Decimal("6.5")}), {"max_amount": Decimal("6.5")}
		)
		self.assertEqual(problems({}, {"limit": 1.5}), [ParameterProblem("", "other_invalid", "")])

	def test_every_problem_is_named_at_once(self):
		self.assertEqual(
			[problem.code for problem in problems({"max_amount": "x", "remark": "{x}"}, "[")],
			["number_invalid", "placeholder_unknown", "other_invalid"],
		)


class ParametersTextTest(TestCase):
	def test_the_parameters_are_written_with_sorted_keys_two_spaces_and_exact_numbers(self):
		text = parameters_text(
			{"remark": "Gebühr {amount}", "max_amount": Decimal("100.50"), "codes": ["A1"]}
		)
		self.assertEqual(
			text,
			'{\n  "codes": [\n    "A1"\n  ],\n  "max_amount": 100.5,\n  "remark": "Gebühr {amount}"\n}',
		)
		self.assertEqual(parameters_text({}), "")

	def test_what_the_form_writes_reads_back_as_the_same_parameters(self):
		values = {"max_amount": "0,10", "phrases": "Zinsen", "accept_unknown": 1, "remark": "{amount}"}
		built = build_parameters(DECLARED, values, '{"limit": 2.0, "count": 3}')
		self.assertEqual(canonical_json(parse_object(parameters_text(built))), canonical_json(built))
		again, other = editor_values(DECLARED, parameters_text(built))
		self.assertEqual(build_parameters(DECLARED, again, other), built)

	def test_each_starter_rule_goes_through_the_form_unchanged(self):
		"""Opening the parameters of a starter rule in the form and applying them changes neither them nor the hash."""
		rules, _missing = starter_rules(FULL, "ext")
		for rule in rules:
			with self.subTest(case=rule.case):
				declared = PARAMETERS[rule.action]
				stored = canonical_json(rule.parameters)
				values, other = editor_values(declared, stored)
				self.assertEqual(other, {})
				built = build_parameters(declared, values, other)
				self.assertEqual(canonical_json(built), canonical_json(parse_object(stored)))
