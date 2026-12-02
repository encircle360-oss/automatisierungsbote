"""Readings of one question: when several readings of an answer, by one model or two, settle it, and what the settled
answer is. The comparison belongs to the kind of the answer, and an empty value never contradicts a given one."""

from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import freeze
from automatisierungsbote.core.questions import QuestionKind
from automatisierungsbote.core.readings import (
	COMPARISONS,
	FIELDS_SHOWN,
	PAIRS_SHOWN,
	Disagreement,
	Given,
	Settlement,
	counts,
	in_core,
	model_set_identity,
	settle,
)

D = Decimal


def facts(**values):
	return {f"invoice.{key.replace('__', '.')}": value for key, value in values.items()}


def given(label, **values):
	return Given(label, facts(**values))


def lines(*entries):
	return [dict({"ref": None, "net": None}, **entry) for entry in entries]


class EveryKindDeclaresItsComparisonTest(TestCase):
	def test_every_kind_of_answer_has_a_comparison(self):
		self.assertEqual(set(COMPARISONS), set(QuestionKind))


class OneReadingTest(TestCase):
	def test_a_single_reading_is_the_answer_as_it_is(self):
		only = given("text", number="RE-1", total=D("10.50"))
		self.assertEqual(settle(QuestionKind.RECORD, "invoice", [only]), Settlement(only.facts, ()))

	def test_no_reading_is_no_answer_to_settle(self):
		with self.assertRaises(ValueError):
			settle(QuestionKind.RECORD, "invoice", [])


class ChoiceTest(TestCase):
	def test_two_readings_that_choose_the_same_value_settle(self):
		for kind in (QuestionKind.CHOICE, QuestionKind.CLASSIFICATION):
			with self.subTest(kind=kind):
				result = settle(
					kind, "pick", [Given("text#1", {"pick": "a"}), Given("text#2", {"pick": "a"})]
				)
				self.assertEqual(result, Settlement({"pick": "a"}, ()))

	def test_two_readings_that_choose_differently_do_not_settle_and_name_the_answer(self):
		result = settle(
			QuestionKind.CHOICE, "pick", [Given("text#1", {"pick": "a"}), Given("text#2", {"pick": "b"})]
		)
		self.assertIsNone(result.facts)
		self.assertFalse(result.settled)
		self.assertEqual(result.disagreements, (Disagreement("text#1", "text#2", ("answer",)),))
		self.assertEqual(result.detail(), "text#1 vs text#2: answer")


class ByFieldTest(TestCase):
	def test_readings_that_agree_in_every_field_settle_on_the_same_values(self):
		a = given("text", number="RE-1", total=D("10.50"))
		b = given("image", number="RE-1", total=D("10.5"))
		result = settle(QuestionKind.RECORD, "invoice", [a, b])
		self.assertTrue(result.settled)
		self.assertEqual(result.facts, a.facts)

	def test_an_empty_field_does_not_contradict_a_value_and_the_value_is_taken(self):
		a = given("text", number="RE-1")
		b = given("image", number="RE-1", total=D("10.50"), seller__name="Example Ltd")
		result = settle(QuestionKind.RECORD, "invoice", [a, b])
		self.assertEqual(
			result.facts,
			{"invoice.number": "RE-1", "invoice.total": D("10.50"), "invoice.seller.name": "Example Ltd"},
		)

	def test_the_first_reading_that_gives_a_value_gives_it(self):
		a = given("text", number="RE-1", seller__name="First Ltd")
		b = given("image", number="RE-1", seller__name="First Ltd")
		self.assertEqual(settle(QuestionKind.EXTRACTION, "invoice", [a, b]).facts, a.facts)

	def test_two_different_values_in_one_field_do_not_settle_and_name_the_field(self):
		a = given("text", number="RE-1", total=D("10.50"))
		b = given("image", number="RE-1", total=D("10.05"))
		result = settle(QuestionKind.RECORD, "invoice", [a, b])
		self.assertIsNone(result.facts)
		self.assertEqual(result.disagreements, (Disagreement("text", "image", ("total",)),))

	def test_a_number_is_not_a_boolean_and_a_text_is_not_a_number(self):
		for one, other in ((D(1), True), ("1", D(1)), (True, "yes")):
			with self.subTest(one=one, other=other):
				result = settle(
					QuestionKind.RECORD,
					"invoice",
					[given("text", flag=one), given("image", flag=other)],
				)
				self.assertFalse(result.settled)

	def test_a_blank_text_is_empty(self):
		result = settle(
			QuestionKind.RECORD, "invoice", [given("text", number=" "), given("image", number="RE-1")]
		)
		self.assertEqual(result.facts, {"invoice.number": "RE-1"})

	def test_the_counts_of_repairs_are_no_values_to_compare(self):
		a = {"invoice.number": "RE-1", "invoice.repairs": D(1), "invoice.repaired": ["placeholder.date"]}
		b = {"invoice.number": "RE-1", "invoice.repairs": D(0), "invoice.repaired": []}
		result = settle(QuestionKind.RECORD, "invoice", [Given("text", a), Given("image", b)])
		self.assertTrue(result.settled)

	def test_the_repairs_of_all_readings_are_counted_and_listed_with_their_reading(self):
		a = {"invoice.number": "RE-1", "invoice.repairs": D(1), "invoice.repaired": ["placeholder.date"]}
		b = {
			"invoice.number": "RE-1",
			"invoice.repairs": D(2),
			"invoice.repaired": ["dropped_key.x", "dropped_key.y"],
		}
		c = {"invoice.number": "RE-1"}
		result = settle(
			QuestionKind.RECORD, "invoice", [Given("text", a), Given("image", b), Given("page", c)]
		)
		self.assertEqual(result.facts["invoice.repairs"], D(3))
		self.assertEqual(
			result.facts["invoice.repaired"],
			["text:placeholder.date", "image:dropped_key.x", "image:dropped_key.y"],
		)

	def test_a_reading_without_repairs_beside_one_with_gives_the_repairs_of_the_one(self):
		a = {"invoice.number": "RE-1"}
		b = {"invoice.number": "RE-1", "invoice.repairs": D(1), "invoice.repaired": ["placeholder.date"]}
		result = settle(QuestionKind.RECORD, "invoice", [Given("text", a), Given("image", b)])
		self.assertEqual(result.facts["invoice.repaired"], ["image:placeholder.date"])


class ListsTest(TestCase):
	def test_lists_that_agree_entry_by_entry_settle_and_fill_each_others_gaps(self):
		a = given("text", lines=lines({"ref": "A", "net": D(5)}, {"ref": "B", "net": None}))
		b = given("image", lines=lines({"ref": None, "net": D(5)}, {"ref": "B", "net": D(7)}))
		result = settle(QuestionKind.RECORD, "invoice", [a, b])
		self.assertEqual(
			result.facts["invoice.lines"], lines({"ref": "A", "net": D(5)}, {"ref": "B", "net": D(7)})
		)

	def test_an_empty_list_does_not_contradict_a_list_with_entries(self):
		a = given("text", lines=[])
		b = given("image", lines=lines({"net": D(5)}))
		result = settle(QuestionKind.RECORD, "invoice", [a, b])
		self.assertEqual(result.facts["invoice.lines"], b.facts["invoice.lines"])
		result = settle(QuestionKind.RECORD, "invoice", [b, a])
		self.assertEqual(result.facts["invoice.lines"], b.facts["invoice.lines"])

	def test_lists_of_another_length_contradict_in_the_list(self):
		a = given("text", lines=lines({"net": D(5)}))
		b = given("image", lines=lines({"net": D(5)}, {"net": D(6)}))
		result = settle(QuestionKind.RECORD, "invoice", [a, b])
		self.assertEqual(result.disagreements, (Disagreement("text", "image", ("lines",)),))

	def test_a_different_value_in_an_entry_names_the_entry_and_the_field(self):
		a = given("text", lines=lines({"net": D(5)}, {"net": D(6)}))
		b = given("image", lines=lines({"net": D(5)}, {"net": D(60)}))
		result = settle(QuestionKind.RECORD, "invoice", [a, b])
		self.assertEqual(result.disagreements[0].fields, ("lines.1.net",))

	def test_objects_inside_entries_are_compared_by_field_too(self):
		a = given("text", lines=[{"tax": {"rate": D(19), "code": None}}])
		b = given("image", lines=[{"tax": {"rate": D(19), "code": "S"}}])
		self.assertEqual(
			settle(QuestionKind.RECORD, "invoice", [a, b]).facts["invoice.lines"], b.facts["invoice.lines"]
		)
		c = given("page", lines=[{"tax": {"rate": D(7), "code": "S"}}])
		self.assertEqual(
			settle(QuestionKind.RECORD, "invoice", [a, c]).disagreements[0].fields, ("lines.0.tax.rate",)
		)

	def test_lists_inside_entries_are_compared_by_position(self):
		a = given("text", lines=[{"refs": ["x", "y"]}])
		b = given("image", lines=[{"refs": ["x", "z"]}])
		self.assertEqual(
			settle(QuestionKind.RECORD, "invoice", [a, b]).disagreements[0].fields, ("lines.0.refs.1",)
		)

	def test_a_missing_object_beside_a_given_one_is_silence(self):
		a = given("text", lines=[{"tax": None}])
		b = given("image", lines=[{"tax": {"rate": D(7)}}])
		self.assertEqual(
			settle(QuestionKind.RECORD, "invoice", [a, b]).facts["invoice.lines"], [{"tax": {"rate": D(7)}}]
		)


class ReadAnswersTest(TestCase):
	"""The facts of an answer as the core reads them are frozen: mappings are read-only and lists are tuples."""

	def test_frozen_answers_are_compared_and_merged_like_plain_ones(self):
		a = freeze(facts(number="RE-1", lines=lines({"ref": "A", "net": None}, {"ref": "B", "net": D(7)})))
		b = freeze(facts(number="RE-1", lines=lines({"ref": None, "net": D(5)}, {"ref": "B", "net": D(7)})))
		result = settle(QuestionKind.RECORD, "invoice", [Given("text", a), Given("image", b)])
		self.assertEqual(
			result.facts["invoice.lines"], lines({"ref": "A", "net": D(5)}, {"ref": "B", "net": D(7)})
		)
		c = freeze(facts(number="RE-1", lines=lines({"ref": "A", "net": D(6)}, {"ref": "B", "net": D(7)})))
		self.assertEqual(
			settle(QuestionKind.RECORD, "invoice", [Given("text", a), Given("page", c)]).facts[
				"invoice.lines"
			][0]["net"],
			D(6),
		)
		d = freeze(facts(number="RE-1", lines=lines({"ref": "A", "net": D(9)}, {"ref": "B", "net": D(7)})))
		self.assertEqual(
			settle(QuestionKind.RECORD, "invoice", [Given("page", c), Given("text", d)])
			.disagreements[0]
			.fields,
			("lines.0.net",),
		)

	def test_an_empty_tuple_is_an_empty_list(self):
		a = freeze(facts(lines=[]))
		b = freeze(facts(lines=lines({"net": D(5)})))
		self.assertTrue(settle(QuestionKind.RECORD, "invoice", [Given("text", a), Given("image", b)]).settled)


class ModelSetIdentityTest(TestCase):
	def test_the_models_of_a_company_are_recorded_as_a_set_and_one_model_as_it_always_was(self):
		first, second = "First Model (custom/first-1)", "Second Model (custom/second-1)"
		self.assertEqual(model_set_identity((first,)), first)
		self.assertEqual(model_set_identity((first, second)), f"{first} + {second}")
		self.assertEqual(model_set_identity((second, first)), model_set_identity((first, second)))
		self.assertEqual(model_set_identity((first, first)), first)
		self.assertEqual(model_set_identity((first, "", second)), model_set_identity((first, second)))
		self.assertEqual(model_set_identity(("", "")), "")


class CoreFieldsTest(TestCase):
	def test_a_path_is_in_the_core_when_it_is_named_or_below_a_name(self):
		self.assertTrue(in_core("totals.gross", None))
		self.assertTrue(in_core("totals.gross", ("totals",)))
		self.assertTrue(in_core("totals", ("totals",)))
		self.assertTrue(in_core("lines.3.net", ("lines",)))
		self.assertFalse(in_core("totalsum", ("totals",)))
		self.assertFalse(in_core("seller.name", ("totals", "number")))

	def test_a_difference_outside_the_core_does_not_unsettle_and_the_first_value_is_taken(self):
		a = given("text", number="RE-1", seller__name="Example Ltd")
		b = given("image", number="RE-1", seller__name="Example Limited")
		self.assertFalse(settle(QuestionKind.RECORD, "invoice", [a, b]).settled)
		result = settle(QuestionKind.RECORD, "invoice", [a, b], core=("number",))
		self.assertEqual(result.facts, a.facts)

	def test_lists_of_another_length_outside_the_core_leave_the_first_list(self):
		a = given("text", number="RE-1", lines=lines({"net": D(5)}))
		b = given("image", number="RE-1", lines=lines({"net": D(5)}, {"net": D(6)}))
		result = settle(QuestionKind.RECORD, "invoice", [a, b], core=("number",))
		self.assertEqual(result.facts["invoice.lines"], a.facts["invoice.lines"])

	def test_a_difference_in_the_core_unsettles(self):
		a = given("text", number="RE-1", seller__name="Example Ltd")
		b = given("image", number="RE-2", seller__name="Example Ltd")
		result = settle(QuestionKind.RECORD, "invoice", [a, b], core=("number",))
		self.assertEqual(result.disagreements[0].fields, ("number",))


class IgnoredFieldsTest(TestCase):
	IGNORED = ("note", "lines.*.reason")

	def test_a_path_that_matches_an_ignored_field_does_not_count(self):
		for path in ("note", "note.text", "lines.0.reason", "lines.12.reason", "lines.3.reason.part"):
			with self.subTest(path=path):
				self.assertFalse(counts(path, None, self.IGNORED))
		for path in ("notes", "lines.0.account", "lines", "lines.x.reason", "lines.0", "reason"):
			with self.subTest(path=path):
				self.assertTrue(counts(path, None, self.IGNORED))
		self.assertFalse(counts("seller.name", ("number",), ()))
		self.assertTrue(counts("number", ("number",), self.IGNORED))

	def test_readings_that_differ_only_in_ignored_fields_settle_on_the_first_reading(self):
		a = given("text#1", total=D(1), note="first words", lines=lines({"net": D(5), "reason": "because"}))
		b = given("text#2", total=D(1), note="other words", lines=lines({"net": D(5), "reason": "why not"}))
		self.assertFalse(settle(QuestionKind.RECORD, "invoice", [a, b]).settled)
		result = settle(QuestionKind.RECORD, "invoice", [a, b], ignored=self.IGNORED)
		self.assertEqual(result.facts, a.facts)
		result = settle(QuestionKind.RECORD, "invoice", [b, a], ignored=self.IGNORED)
		self.assertEqual(result.facts, b.facts)

	def test_a_difference_in_a_field_that_counts_names_only_the_fields_that_count(self):
		a = given("text#1", total=D(1), note="first words", lines=lines({"net": D(5), "reason": "because"}))
		b = given("text#2", total=D(2), note="other words", lines=lines({"net": D(6), "reason": "why not"}))
		result = settle(QuestionKind.RECORD, "invoice", [a, b], ignored=self.IGNORED)
		self.assertEqual(result.disagreements[0].fields, ("total", "lines.0.net"))
		c = given("text#2", total=D(1), lines=lines({"net": D(5)}, {"net": D(6)}))
		result = settle(QuestionKind.RECORD, "invoice", [a, c], ignored=self.IGNORED)
		self.assertEqual(result.disagreements[0].fields, ("lines",))


class SeveralReadingsTest(TestCase):
	def test_every_pair_is_compared_and_only_the_pairs_that_differ_are_named(self):
		a = given("text#1", total=D(1))
		b = given("image#1", total=D(1))
		c = given("text#2", total=D(2))
		result = settle(QuestionKind.RECORD, "invoice", [a, b, c])
		self.assertEqual(
			result.disagreements,
			(Disagreement("text#1", "text#2", ("total",)), Disagreement("image#1", "text#2", ("total",))),
		)

	def test_all_readings_that_agree_settle_with_the_union_of_what_they_give(self):
		a = given("text#1", number="RE-1")
		b = given("image#1", total=D(3))
		c = given("text#2", number="RE-1", total=D(3))
		result = settle(QuestionKind.RECORD, "invoice", [a, b, c])
		self.assertEqual(result.facts, {"invoice.number": "RE-1", "invoice.total": D(3)})


class DetailTest(TestCase):
	def test_the_detail_names_the_readings_and_the_fields_that_differ(self):
		result = Settlement(None, (Disagreement("text", "image", ("total", "lines.1.net")),))
		self.assertEqual(result.detail(), "text vs image: total, lines.1.net")

	def test_a_long_list_of_fields_is_cut(self):
		fields = tuple(f"f{index}" for index in range(FIELDS_SHOWN + 3))
		text = Settlement(None, (Disagreement("text", "image", fields),)).detail()
		self.assertEqual(text, "text vs image: " + ", ".join(fields[:FIELDS_SHOWN]) + " and 3 more")

	def test_a_long_list_of_pairs_is_cut(self):
		pairs = tuple(Disagreement(f"a{index}", f"b{index}", ("x",)) for index in range(PAIRS_SHOWN + 2))
		text = Settlement(None, pairs).detail()
		self.assertEqual(text.count(" vs "), PAIRS_SHOWN)
		self.assertTrue(text.endswith("; and 2 more pairs"))

	def test_a_settled_answer_has_no_detail(self):
		self.assertEqual(Settlement({"a": 1}, ()).detail(), "")
