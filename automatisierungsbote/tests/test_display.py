"""What a decision shows a person: sentences with typed values, translated and filled in by a formatter, and the
views a pack gives of its document and of the proposal of its action."""

from datetime import UTC, date, datetime
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.display import (
	DocumentView,
	Formatter,
	InvalidView,
	Line,
	Link,
	Money,
	ProposalView,
	Row,
	Sentence,
	Summary,
	Term,
	VoucherView,
	cell,
	number_text,
	render,
	shorten,
	text,
)

GERMAN = {
	"Withdrawal of {amount} on {date}": "Ausgang über {amount} am {date}",
	"Yes": "Ja",
	"Bank Account": "Bankkonto",
	"Broken {": "Kaputt {",
	"Loose {0}": "Lose {0} {1}",
}


def german(source: str) -> str:
	return GERMAN.get(source, source)


FORMATTER = Formatter(
	translate=german,
	day=lambda value: value.strftime("%d.%m.%Y"),
	moment=lambda value: value.strftime("%d.%m.%Y %H:%M"),
	number=lambda value: number_text(value, decimal=",", group="."),
)


class NumberTextTest(TestCase):
	def test_exact_with_at_least_two_places_and_groups_of_three(self):
		self.assertEqual(number_text(Decimal("12.9")), "12.90")
		self.assertEqual(number_text(Decimal("1190")), "1,190.00")
		self.assertEqual(number_text(Decimal("1234567.125")), "1,234,567.125")
		self.assertEqual(number_text(Decimal("-500")), "-500.00")
		self.assertEqual(number_text(Decimal("0")), "0.00")
		self.assertEqual(number_text(Decimal("0.5")), "0.50")

	def test_the_separators_of_the_site(self):
		self.assertEqual(number_text(Decimal("1190.5"), decimal=",", group="."), "1.190,50")
		self.assertEqual(number_text(Decimal("1190.5"), decimal=".", group=""), "1190.50")
		self.assertEqual(number_text(Decimal("7"), places=0), "7")

	def test_the_indian_grouping(self):
		self.assertEqual(number_text(Decimal("12345678.5"), indian=True), "1,23,45,678.50")
		self.assertEqual(number_text(Decimal("999"), indian=True), "999.00")

	def test_a_number_that_is_no_finite_decimal_is_shown_as_it_is(self):
		self.assertEqual(number_text(Decimal("NaN")), "NaN")
		self.assertEqual(number_text(Decimal("1E+2")), "100.00")


class TextTest(TestCase):
	def test_each_kind_of_value(self):
		self.assertEqual(text(None, FORMATTER), "")
		self.assertEqual(text("TRIAL Bank", FORMATTER), "TRIAL Bank")
		self.assertEqual(text(True, FORMATTER), "Ja")
		self.assertEqual(text(False, FORMATTER), "No")
		self.assertEqual(text(3, FORMATTER), "3")
		self.assertEqual(text(Decimal("1190"), FORMATTER), "1.190,00")
		self.assertEqual(text(date(2026, 11, 27), FORMATTER), "27.11.2026")
		self.assertEqual(text(datetime(2026, 11, 27, 9, 5, tzinfo=UTC), FORMATTER), "27.11.2026 09:05")
		self.assertEqual(text(Money(Decimal("12.9"), "EUR"), FORMATTER), "12,90 EUR")
		self.assertEqual(text(Money(Decimal("12.9")), FORMATTER), "12,90")
		self.assertEqual(text(Term("Bank Account"), FORMATTER), "Bankkonto")
		self.assertEqual(text(Link("Bank Account", "Giro"), FORMATTER), "Giro")
		self.assertEqual(text(Link("Bank Account", "Giro", "Giro account"), FORMATTER), "Giro account")
		self.assertEqual(text((Term("Yes"), "x", Decimal(1)), FORMATTER), "Ja, x, 1,00")
		self.assertEqual(text(["a", "b"], FORMATTER), "a, b")
		self.assertEqual(text({"a": 1}, FORMATTER), "{'a': 1}")

	def test_the_default_formatter_changes_nothing_but_numbers(self):
		self.assertEqual(text(Term("Yes"), Formatter()), "Yes")
		self.assertEqual(text(date(2026, 11, 27), Formatter()), "2026-11-27")
		self.assertEqual(text(Decimal("12.9"), Formatter()), "12.90")
		self.assertEqual(
			text(datetime(2026, 11, 27, 9, 5, tzinfo=UTC), Formatter()), "2026-11-27T09:05:00+00:00"
		)


class RenderTest(TestCase):
	def test_translated_and_filled_with_values_formatted_by_their_kind(self):
		sentence = Sentence(
			"Withdrawal of {amount} on {date}",
			{"amount": Money(Decimal("12.9"), "EUR"), "date": date(2026, 11, 27)},
		)
		self.assertEqual(render(sentence, FORMATTER), "Ausgang über 12,90 EUR am 27.11.2026")
		self.assertEqual(render(sentence, Formatter()), "Withdrawal of 12.90 EUR on 2026-11-27")

	def test_a_sentence_in_a_sentence(self):
		inner = Sentence("Withdrawal of {amount} on {date}", {"amount": Decimal(1), "date": date(2026, 1, 2)})
		self.assertEqual(
			render(Sentence("{lead}: {text}", {"lead": inner, "text": "Fee"}), FORMATTER),
			"Ausgang über 1,00 am 02.01.2026: Fee",
		)

	def test_a_missing_value_is_shown_as_an_ellipsis_and_braces_in_a_value_stay(self):
		self.assertEqual(render(Sentence("{a} and {b}", {"a": "{b}"}), FORMATTER), "{b} and …")

	def test_a_broken_translation_falls_back_to_the_english_text(self):
		self.assertEqual(render(Sentence("Broken {"), FORMATTER), "Broken {")
		self.assertEqual(render(Sentence("Loose {0}"), FORMATTER), "Loose {0}")
		self.assertEqual(render(Sentence("Attribute {a.b}", {"a": "x"}), FORMATTER), "Attribute {a.b}")

	def test_a_sentence_has_a_text_and_values_by_name(self):
		for bad in ("", " ", None):
			with self.subTest(text=bad), self.assertRaises(InvalidView):
				Sentence(bad)  # type: ignore[arg-type]
		with self.assertRaises(InvalidView):
			Sentence("x", ["a"])  # type: ignore[arg-type]
		with self.assertRaises(InvalidView):
			Sentence("x", {1: "a"})  # type: ignore[dict-item]
		self.assertEqual(Sentence("x", {"a": 1}).values, {"a": 1})


class CellTest(TestCase):
	def test_a_cell_is_text_with_a_link_and_whether_it_is_an_amount(self):
		self.assertEqual(cell("x", FORMATTER), {"text": "x", "link": None, "amount": False})
		self.assertEqual(
			cell(Link("Bank Account", "Giro"), FORMATTER),
			{"text": "Giro", "link": {"doctype": "Bank Account", "name": "Giro"}, "amount": False},
		)
		self.assertEqual(
			cell(Money(Decimal(5), "EUR"), FORMATTER), {"text": "5,00 EUR", "link": None, "amount": True}
		)
		self.assertTrue(cell(Decimal(5), FORMATTER)["amount"])
		self.assertFalse(cell(True, FORMATTER)["amount"])


class ShortenTest(TestCase):
	def test_a_long_text_is_cut_at_a_word_with_an_ellipsis(self):
		self.assertEqual(shorten("Kontoführungsentgelt 11/2026", 80), "Kontoführungsentgelt 11/2026")
		self.assertEqual(shorten("one two three four", 10), "one two …")
		self.assertEqual(shorten("onetwothreefour", 10), "onetwothr…")
		self.assertEqual(shorten("  spaced   out  ", 80), "spaced out")


class ViewsTest(TestCase):
	def test_a_row_has_a_label(self):
		self.assertEqual(Row("Amount", Decimal(1)).label, "Amount")
		with self.assertRaises(InvalidView):
			Row("", 1)

	def test_the_views_hold_what_a_pack_says(self):
		headline = Sentence("Withdrawal of {amount} on {date}")
		document = DocumentView(headline, (Row("Amount", Decimal(1)),), ("Reference",), Summary(text="Fee"))
		self.assertEqual((document.unknown, document.summary.text), (("Reference",), "Fee"))
		self.assertEqual(DocumentView(headline).summary, Summary())
		voucher = VoucherView(Term("Journal Entry"), lines=(Line("4970", Decimal(1), None),))
		proposal = ProposalView(headline, voucher, (headline,), frozenset({"bank.no_tax_line"}))
		self.assertEqual(proposal.voucher.lines[0].account, "4970")
		self.assertEqual(ProposalView(headline).not_evaluated, frozenset())

	def test_a_view_needs_a_sentence_as_its_headline_and_tuples_of_its_parts(self):
		with self.assertRaises(InvalidView):
			DocumentView("headline")  # type: ignore[arg-type]
		with self.assertRaises(InvalidView):
			DocumentView(Sentence("x"), rows=[Row("a", 1)])  # type: ignore[arg-type]
		with self.assertRaises(InvalidView):
			DocumentView(Sentence("x"), unknown=("",))
		with self.assertRaises(InvalidView):
			ProposalView("headline")  # type: ignore[arg-type]
		with self.assertRaises(InvalidView):
			ProposalView(Sentence("x"), voucher="voucher")  # type: ignore[arg-type]
		with self.assertRaises(InvalidView):
			ProposalView(Sentence("x"), why=("reason",))  # type: ignore[arg-type]
		with self.assertRaises(InvalidView):
			VoucherView(Term("x"), lines=("line",))  # type: ignore[arg-type]
		with self.assertRaises(InvalidView):
			VoucherView(Term("x"), rows=("row",))  # type: ignore[arg-type]
		self.assertEqual(ProposalView(Sentence("x"), not_evaluated={"a"}).not_evaluated, frozenset({"a"}))  # type: ignore[arg-type]
