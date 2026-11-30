"""The conditions of a rule: compiled against the fact types, where a wrong operator or value is an error, and
evaluated in three values, where a missing fact is unknown and never makes a positive condition true."""

import random
from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar
from unittest import TestCase

from automatisierungsbote.core.conditions import (
	OPERATORS,
	Conditions,
	Group,
	InvalidConditions,
	Operator,
	Row,
	Truth,
	compile_conditions,
	normalise_code,
	normalise_text,
)
from automatisierungsbote.core.pattern import MAX_TEXT_LENGTH
from automatisierungsbote.core.registry import FactType

TYPES = {
	"description": FactType.TEXT,
	"counterparty_iban": FactType.CODE,
	"amount": FactType.NUMBER,
	"booked_on": FactType.DATE,
	"is_own_account": FactType.BOOLEAN,
}


def one(fact, operator, value=None):
	return compile_conditions(Conditions((Group((Row(fact, operator, value),)),)), TYPES)


def truth(fact, operator, value, facts):
	return one(fact, operator, value).evaluate(facts).truth


class NormaliseTest(TestCase):
	def test_text_ignores_case_and_runs_of_whitespace(self):
		self.assertEqual(normalise_text("  Konto\tGEBÜHR \n Januar "), "konto gebühr januar")

	def test_code_ignores_case_and_all_whitespace(self):
		self.assertEqual(normalise_code(" de12 3456 7812 3456 7812 34 "), "de12345678123456781234")


class OperatorTest(TestCase):
	def test_the_operators_each_type_allows(self):
		self.assertEqual(OPERATORS[FactType.BOOLEAN], {Operator.EQUALS, Operator.IS_SET, Operator.IS_NOT_SET})
		self.assertNotIn(Operator.REGEX, OPERATORS[FactType.NUMBER])
		self.assertNotIn(Operator.GREATER_THAN, OPERATORS[FactType.TEXT])
		self.assertEqual(OPERATORS[FactType.TEXT], OPERATORS[FactType.CODE])
		self.assertEqual(OPERATORS[FactType.NUMBER], OPERATORS[FactType.DATE])
		self.assertEqual(set().union(*OPERATORS.values()), set(Operator))

	def test_not_equals_holds_for_a_known_value_that_differs(self):
		"""The opposite of equals for a value that is known: never true for a fact that is unknown or known to be
		empty, so that it never says more than is known."""
		cases = (
			("description", "Kontoführung", {"description": "Zinsen"}, Truth.TRUE),
			("description", "kontoführung", {"description": "KONTOFÜHRUNG"}, Truth.FALSE),
			("counterparty_iban", "DE87 1234", {"counterparty_iban": "de871234"}, Truth.FALSE),
			("amount", Decimal("12.50"), {"amount": Decimal("12.5")}, Truth.FALSE),
			("amount", Decimal("12.50"), {"amount": 13}, Truth.TRUE),
			("booked_on", date(2026, 1, 1), {"booked_on": date(2026, 1, 2)}, Truth.TRUE),
			("description", "x", {"description": None}, Truth.FALSE),
			("description", "x", {}, Truth.UNKNOWN),
		)
		for fact, value, facts, expected in cases:
			with self.subTest(fact=fact, facts=facts):
				self.assertEqual(truth(fact, "not_equals", value, facts), expected)
		self.assertNotIn(Operator.NOT_EQUALS, OPERATORS[FactType.BOOLEAN])
		for fact_type in (FactType.TEXT, FactType.CODE, FactType.NUMBER, FactType.DATE):
			with self.subTest(fact_type=fact_type):
				self.assertIn(Operator.NOT_EQUALS, OPERATORS[fact_type])

	def test_text_operators(self):
		facts = {"description": "Kontoführung  GEBÜHR Januar"}
		cases = (
			(Operator.EQUALS, "kontoführung gebühr januar", Truth.TRUE),
			(Operator.EQUALS, "kontoführung", Truth.FALSE),
			(Operator.IN, ("x", "KONTOFÜHRUNG GEBÜHR JANUAR"), Truth.TRUE),
			(Operator.IN, ["x", "y"], Truth.FALSE),
			(Operator.STARTS_WITH, "Kontoführung Geb", Truth.TRUE),
			(Operator.STARTS_WITH, "Gebühr", Truth.FALSE),
			(Operator.ENDS_WITH, "januar", Truth.TRUE),
			(Operator.ENDS_WITH, "februar", Truth.FALSE),
			(Operator.CONTAINS, "gebühr", Truth.TRUE),
			(Operator.CONTAINS, "zinsen", Truth.FALSE),
			(Operator.REGEX, r"gebühr\s+jan", Truth.TRUE),
			(Operator.REGEX, "^gebühr", Truth.FALSE),
			(Operator.IS_SET, None, Truth.TRUE),
			(Operator.IS_NOT_SET, None, Truth.FALSE),
		)
		for operator, value, expected in cases:
			with self.subTest(operator=operator, value=value):
				self.assertEqual(truth("description", operator, value, facts), expected)

	def test_code_operators_compare_without_whitespace(self):
		facts = {"counterparty_iban": "DE12 3456 7812 3456 7812 34"}
		self.assertEqual(truth("counterparty_iban", "equals", "de12345678123456781234", facts), Truth.TRUE)
		self.assertEqual(truth("counterparty_iban", "starts_with", "DE 12", facts), Truth.TRUE)
		self.assertEqual(truth("counterparty_iban", "regex", r"^DE\d{20}$", facts), Truth.TRUE)
		self.assertEqual(truth("counterparty_iban", "in", ("AT000000000000000000",), facts), Truth.FALSE)

	def test_number_operators_compare_exact_decimals(self):
		facts = {"amount": Decimal("12.50")}
		cases = (
			(Operator.EQUALS, Decimal("12.5"), Truth.TRUE),
			(Operator.EQUALS, 12, Truth.FALSE),
			(Operator.IN, (Decimal("1"), Decimal("12.500")), Truth.TRUE),
			(Operator.BETWEEN, (Decimal("12.50"), Decimal("12.50")), Truth.TRUE),
			(Operator.BETWEEN, (0, 12), Truth.FALSE),
			(Operator.GREATER_THAN, Decimal("12.49"), Truth.TRUE),
			(Operator.GREATER_THAN, Decimal("12.50"), Truth.FALSE),
			(Operator.LESS_THAN, 13, Truth.TRUE),
			(Operator.LESS_THAN, Decimal("12.5"), Truth.FALSE),
		)
		for operator, value, expected in cases:
			with self.subTest(operator=operator, value=value):
				self.assertEqual(truth("amount", operator, value, facts), expected)
		self.assertEqual(truth("amount", "equals", 12, {"amount": 12}), Truth.TRUE)

	def test_date_operators(self):
		facts = {"booked_on": date(2026, 1, 31)}
		self.assertEqual(
			truth("booked_on", "between", (date(2026, 1, 1), date(2026, 1, 31)), facts), Truth.TRUE
		)
		self.assertEqual(truth("booked_on", "greater_than", date(2026, 1, 31), facts), Truth.FALSE)
		self.assertEqual(truth("booked_on", "less_than", date(2026, 2, 1), facts), Truth.TRUE)
		self.assertEqual(truth("booked_on", "equals", date(2026, 1, 31), facts), Truth.TRUE)

	def test_boolean_operators(self):
		self.assertEqual(truth("is_own_account", "equals", True, {"is_own_account": True}), Truth.TRUE)
		self.assertEqual(truth("is_own_account", "equals", True, {"is_own_account": False}), Truth.FALSE)


class NegatedOperatorTest(TestCase):
	"""`not_equals` and `not_in` are the opposites of `equals` and `in` for a value that is known, offered for the
	types these are offered for except the boolean, where equals no says it. Like every comparison of a value they
	are never true for a fact that is unknown or known to be empty, so that they never say more than is known."""

	def test_offered_where_their_twins_are_except_for_the_boolean(self):
		for fact_type, allowed in OPERATORS.items():
			with self.subTest(fact_type=fact_type):
				self.assertEqual(Operator.NOT_IN in allowed, Operator.IN in allowed)
				self.assertEqual(
					Operator.NOT_EQUALS in allowed,
					Operator.EQUALS in allowed and fact_type != FactType.BOOLEAN,
				)

	def test_each_is_the_opposite_of_its_twin_on_a_known_value(self):
		cases = (
			("description", ("gebühr januar", "x"), {"description": "Gebühr  JANUAR"}),
			("description", ("x",), {"description": "Gebühr"}),
			(
				"counterparty_iban",
				("de12 3456 7812 3456 7812 34",),
				{"counterparty_iban": "DE12345678123456781234"},
			),
			("counterparty_iban", ("AT00",), {"counterparty_iban": "DE12345678123456781234"}),
			("amount", (Decimal("12.500"), 1), {"amount": Decimal("12.5")}),
			("amount", (13,), {"amount": Decimal("12.5")}),
			("booked_on", (date(2026, 1, 1),), {"booked_on": date(2026, 1, 1)}),
			("booked_on", (date(2026, 1, 2),), {"booked_on": date(2026, 1, 1)}),
		)
		opposite = {Truth.TRUE: Truth.FALSE, Truth.FALSE: Truth.TRUE}
		for fact, values, facts in cases:
			with self.subTest(fact=fact, values=values):
				self.assertEqual(
					truth(fact, Operator.NOT_IN, values, facts),
					opposite[truth(fact, Operator.IN, values, facts)],
				)
				self.assertEqual(
					truth(fact, Operator.NOT_EQUALS, values[0], facts),
					opposite[truth(fact, Operator.EQUALS, values[0], facts)],
				)
		self.assertEqual(
			truth("description", "not_in", ("x", "gebühr"), {"description": "GEBÜHR"}), Truth.FALSE
		)
		self.assertEqual(truth("description", "not_in", ("x", "y"), {"description": "Gebühr"}), Truth.TRUE)

	def test_never_true_for_a_value_known_to_be_empty_or_unknown(self):
		self.assertEqual(
			truth("counterparty_iban", "not_in", ("DE01",), {"counterparty_iban": None}), Truth.FALSE
		)
		self.assertEqual(truth("amount", "not_equals", 1, {"amount": None}), Truth.FALSE)
		for facts in ({}, {"counterparty_iban": ""}, {"counterparty_iban": 1}, {"counterparty_iban": "  "}):
			with self.subTest(facts=facts):
				self.assertEqual(truth("counterparty_iban", "not_in", ("DE01",), facts), Truth.UNKNOWN)
				self.assertEqual(truth("counterparty_iban", "not_equals", "DE01", facts), Truth.UNKNOWN)
		evaluation = one("counterparty_iban", "not_in", ("DE01",)).evaluate({})
		self.assertEqual(evaluation.unknown, {"counterparty_iban"})

	def test_their_values_are_checked_as_those_of_their_twins(self):
		for fact, operator, value, code in (
			("counterparty_iban", "not_in", "DE01", "list_needed"),
			("counterparty_iban", "not_in", (), "list_needed"),
			("amount", "not_in", ("12", 1), "value_invalid"),
			("counterparty_iban", "not_equals", None, "value_invalid"),
			("is_own_account", "not_equals", True, "operator_not_for_type"),
		):
			with self.subTest(operator=operator, value=value):
				with self.assertRaises(InvalidConditions) as raised:
					one(fact, operator, value)
				self.assertEqual(raised.exception.problems[0].code, code)


class UnknownTest(TestCase):
	ROWS = (
		("description", "equals", "x"),
		("description", "not_equals", "x"),
		("description", "is_set", None),
		("description", "is_not_set", None),
		("counterparty_iban", "regex", "^DE"),
		("amount", "greater_than", 0),
		("booked_on", "equals", date(2026, 1, 1)),
		("is_own_account", "equals", False),
	)

	def test_a_missing_fact_is_unknown_for_every_operator(self):
		for fact, operator, value in self.ROWS:
			with self.subTest(fact=fact, operator=operator):
				evaluation = one(fact, operator, value).evaluate({})
				self.assertEqual(evaluation.truth, Truth.UNKNOWN)
				self.assertEqual(evaluation.unknown, {fact})
				self.assertEqual(evaluation.facts_used, {fact})

	def test_a_value_of_the_wrong_type_is_unknown(self):
		wrong = {
			"description": (1, b"text", "", "   "),
			"counterparty_iban": (Decimal(1), ""),
			"amount": (1.5, "12.50", True, Decimal("NaN"), Decimal("Infinity")),
			"booked_on": (datetime(2026, 1, 1), "2026-01-01"),
			"is_own_account": (1, "yes", 0),
		}
		for fact, operator, value in self.ROWS:
			for given in wrong[fact]:
				with self.subTest(fact=fact, operator=operator, given=given):
					self.assertEqual(truth(fact, operator, value, {fact: given}), Truth.UNKNOWN)

	def test_none_says_the_value_is_known_to_be_empty(self):
		for fact, operator, value in self.ROWS:
			with self.subTest(fact=fact, operator=operator):
				expected = Truth.TRUE if operator == "is_not_set" else Truth.FALSE
				self.assertEqual(truth(fact, operator, value, {fact: None}), expected)

	def test_a_text_too_long_to_search_is_unknown(self):
		facts = {"description": "a" * (MAX_TEXT_LENGTH + 1)}
		self.assertEqual(truth("description", "regex", "b", facts), Truth.UNKNOWN)
		self.assertEqual(truth("description", "contains", "b", facts), Truth.FALSE)

	def test_what_is_not_a_mapping_has_no_known_fact(self):
		for facts in (None, [("amount", 1)], "amount"):
			with self.subTest(facts=facts):
				self.assertEqual(truth("amount", "equals", 1, facts), Truth.UNKNOWN)


class LogicTest(TestCase):
	TRUE_ROW = Row("amount", "equals", 1)
	FALSE_ROW = Row("amount", "equals", 2)
	UNKNOWN_ROW = Row("description", "equals", "x")
	FACTS: ClassVar = {"amount": 1}

	def evaluate(self, *groups):
		conditions = Conditions(tuple(Group(tuple(rows)) for rows in groups))
		return compile_conditions(conditions, TYPES).evaluate(self.FACTS)

	def test_rows_of_a_group_are_joined_by_and(self):
		t, f, u = self.TRUE_ROW, self.FALSE_ROW, self.UNKNOWN_ROW
		self.assertEqual(self.evaluate((t, t)).truth, Truth.TRUE)
		self.assertEqual(self.evaluate((t, f)).truth, Truth.FALSE)
		self.assertEqual(self.evaluate((u, f)).truth, Truth.FALSE)
		self.assertEqual(self.evaluate((t, u)).truth, Truth.UNKNOWN)

	def test_groups_are_joined_by_or(self):
		t, f, u = self.TRUE_ROW, self.FALSE_ROW, self.UNKNOWN_ROW
		self.assertEqual(self.evaluate((f,), (t,)).truth, Truth.TRUE)
		self.assertEqual(self.evaluate((u,), (t,)).truth, Truth.TRUE)
		self.assertEqual(self.evaluate((f,), (u,)).truth, Truth.UNKNOWN)
		self.assertEqual(self.evaluate((f,), (f,)).truth, Truth.FALSE)

	def test_every_row_is_read_and_its_unknown_facts_are_named(self):
		evaluation = self.evaluate((self.FALSE_ROW, self.UNKNOWN_ROW), (self.TRUE_ROW,))
		self.assertEqual(evaluation.truth, Truth.TRUE)
		self.assertEqual(evaluation.facts_used, {"amount", "description"})
		self.assertEqual(evaluation.unknown, {"description"})

	def test_unknown_conditions_are_supported_when_a_group_holds_more_than_it_lacks(self):
		t, f, u = self.TRUE_ROW, self.FALSE_ROW, self.UNKNOWN_ROW
		other = Row("counterparty_iban", "equals", "de1")
		self.assertTrue(self.evaluate((t, t, u)).supported)
		self.assertTrue(self.evaluate((f,), (t, t, u)).supported)
		self.assertFalse(self.evaluate((u,)).supported)
		self.assertFalse(self.evaluate((t, u)).supported)
		self.assertFalse(self.evaluate((t, t, u, other)).supported)
		self.assertFalse(self.evaluate((t, t, f, u)).supported)

	def test_known_conditions_are_never_called_supported(self):
		t, f, u = self.TRUE_ROW, self.FALSE_ROW, self.UNKNOWN_ROW
		self.assertFalse(self.evaluate((t,)).supported)
		self.assertFalse(self.evaluate((f, u)).supported)


class PropertyTest(TestCase):
	"""Random conditions over random facts: evaluation never raises, a missing fact never makes the result true, and
	removing facts can only turn a result unknown, never the other way round."""

	VALUES = (
		None,
		"",
		"Gebühr",
		"DE12 3456",
		1,
		1.5,
		True,
		Decimal("12.50"),
		Decimal("NaN"),
		date(2026, 1, 1),
		datetime(2026, 1, 1),
		b"x",
		[1],
		{"a": 1},
		object(),
	)
	ROWS = (
		*UnknownTest.ROWS,
		("description", "contains", "geb"),
		("description", "in", ("gebühr", "zinsen")),
		("counterparty_iban", "starts_with", "de"),
		("amount", "between", (Decimal(0), Decimal(100))),
		("amount", "in", (1, Decimal("12.5"))),
		("booked_on", "less_than", date(2026, 6, 1)),
		("is_own_account", "is_not_set", None),
		("counterparty_iban", "not_in", ("de12 3456", "x")),
		("amount", "not_equals", Decimal("12.5")),
	)

	def random_conditions(self, randomness):
		groups = []
		for _ in range(randomness.randint(1, 3)):
			rows = tuple(Row(*randomness.choice(self.ROWS)) for _ in range(randomness.randint(1, 3)))
			groups.append(Group(rows))
		return compile_conditions(Conditions(tuple(groups)), TYPES)

	def test_evaluation_is_total_and_monotone_in_what_is_known(self):
		randomness = random.Random(7)  # noqa: S311  invented data, not secrets
		for _ in range(2000):
			conditions = self.random_conditions(randomness)
			facts = {fact: randomness.choice(self.VALUES) for fact in TYPES if randomness.random() < 0.8}
			facts["unrelated"] = randomness.choice(self.VALUES)
			result = conditions.evaluate(facts).truth
			self.assertIn(result, Truth)
			fewer = {fact: value for fact, value in facts.items() if randomness.random() < 0.5}
			self.assertIn(conditions.evaluate(fewer).truth, {result, Truth.UNKNOWN})
			self.assertNotEqual(conditions.evaluate({}).truth, Truth.TRUE)


class CompileTest(TestCase):
	def assertProblem(self, conditions, text):
		with self.assertRaises(InvalidConditions) as raised:
			compile_conditions(conditions, TYPES)
		self.assertIn(text, str(raised.exception))
		return raised.exception.problems

	def assertRowProblem(self, row, text):
		return self.assertProblem(Conditions((Group((row,)),)), text)

	def test_conditions_need_a_group_with_rows(self):
		for conditions in (Conditions(()), Conditions([]), None, "amount = 1"):
			with self.subTest(conditions=conditions):
				self.assertProblem(conditions, "at least one group")
		for group in (Group(()), Group([Row("amount", "equals", 1)]), "group"):
			with self.subTest(group=group):
				self.assertProblem(Conditions((group,)), "group 1 has no rows")

	def test_a_fact_must_be_declared_for_the_trigger(self):
		self.assertRowProblem(Row("iban", "equals", "x"), "not declared")
		self.assertRowProblem(Row(None, "equals", "x"), "not declared")
		self.assertRowProblem("amount = 1", "not a row")
		with self.assertRaises(InvalidConditions) as raised:
			compile_conditions(Conditions((Group((Row("amount", "equals", 1),)),)), {"amount": "money"})
		self.assertIn("no known type", str(raised.exception))

	def test_an_operator_must_exist_and_fit_the_type(self):
		self.assertRowProblem(Row("amount", "approximately", 1), "is not an operator")
		self.assertRowProblem(Row("amount", "regex", "1"), "does not apply to the number fact")
		self.assertRowProblem(Row("description", "greater_than", "a"), "does not apply to the text fact")
		self.assertRowProblem(Row("is_own_account", "in", (True,)), "does not apply to the boolean fact")

	def test_a_value_must_fit_the_operator_and_type(self):
		wrong = (
			(Row("description", "is_set", "x"), "takes no value"),
			(Row("description", "equals", ""), "does not fit"),
			(Row("description", "equals", 1), "does not fit"),
			(Row("description", "contains", " "), "does not fit"),
			(Row("description", "in", ()), "takes a list"),
			(Row("description", "in", "abc"), "takes a list"),
			(Row("description", "in", ("a", 1)), "does not fit"),
			(Row("description", "regex", "(a)"), "the pattern is not usable"),
			(Row("description", "regex", None), "the pattern is not usable"),
			(Row("amount", "equals", 1.5), "does not fit"),
			(Row("amount", "equals", True), "does not fit"),
			(Row("amount", "equals", "12.50"), "does not fit"),
			(Row("amount", "equals", Decimal("NaN")), "does not fit"),
			(Row("amount", "between", (1,)), "two values"),
			(Row("amount", "between", (1, 2, 3)), "two values"),
			(Row("amount", "between", (2, 1)), "lowest value first"),
			(Row("amount", "between", None), "takes a list"),
			(Row("booked_on", "equals", datetime(2026, 1, 1)), "does not fit"),
			(Row("is_own_account", "equals", 1), "does not fit"),
		)
		for row, text in wrong:
			with self.subTest(row=row):
				self.assertRowProblem(row, text)

	def test_every_problem_is_reported_with_its_place(self):
		conditions = Conditions(
			(
				Group((Row("amount", "equals", 1), Row("amount", "regex", "1"))),
				Group(()),
				Group((Row("iban", "equals", "x"),)),
			)
		)
		problems = self.assertProblem(conditions, "group 1, row 2")
		self.assertEqual([(problem.group, problem.row) for problem in problems], [(0, 1), (1, None), (2, 0)])

	def test_every_problem_carries_a_code_and_what_it_is_about(self):
		"""The desk words a problem by its code in the language of the user; the message stays English."""
		cases = (
			(Conditions(()), "conditions_empty", ""),
			(Conditions((Group(()),)), "group_empty", ""),
			(Conditions((Group(("amount = 1",)),)), "not_a_row", ""),
			(Conditions((Group((Row("iban", "equals", "x"),)),)), "fact_unknown", "iban"),
			(Conditions((Group((Row("amount", "approximately", 1),)),)), "operator_unknown", "approximately"),
			(Conditions((Group((Row("amount", "regex", "1"),)),)), "operator_not_for_type", "regex"),
			(Conditions((Group((Row("description", "is_set", "x"),)),)), "value_not_allowed", "is_set"),
			(Conditions((Group((Row("description", "regex", "(a)"),)),)), "pattern_invalid", "(a)"),
			(Conditions((Group((Row("description", "in", ()),)),)), "list_needed", "in"),
			(Conditions((Group((Row("amount", "between", (1,)),)),)), "between_needs_two", ""),
			(Conditions((Group((Row("amount", "between", (2, 1)),)),)), "between_order", ""),
			(Conditions((Group((Row("amount", "equals", "12.50"),)),)), "value_invalid", "12.50"),
		)
		for conditions, code, subject in cases:
			with self.subTest(code=code), self.assertRaises(InvalidConditions) as raised:
				compile_conditions(conditions, TYPES)
			((problem),) = raised.exception.problems
			self.assertEqual((problem.code, problem.subject), (code, subject))
		with self.assertRaises(InvalidConditions) as raised:
			compile_conditions(Conditions((Group((Row("amount", "equals", 1),)),)), {"amount": "money"})
		self.assertEqual(raised.exception.problems[0].code, "fact_type_unknown")

	def test_compiled_conditions_know_the_facts_they_read(self):
		compiled = compile_conditions(
			Conditions((Group((Row("amount", "equals", 1),)), Group((Row("description", "is_set"),)))), TYPES
		)
		self.assertEqual(compiled.facts, {"amount", "description"})
		self.assertEqual(compiled.conditions.groups[0].rows[0].fact, "amount")
