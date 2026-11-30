"""What a decision shows a person: sentences with typed values, translated and filled in by a formatter, and the
views a pack gives of its document and of the proposal of its action."""

from datetime import UTC, date, datetime
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.display import (
	DocumentView,
	Formatter,
	Found,
	InvalidView,
	Line,
	Link,
	Money,
	ProposalView,
	Reference,
	Row,
	Sentence,
	Summary,
	Term,
	VoucherView,
	cell,
	number_text,
	parts,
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
		self.assertEqual(text("Example Bank", FORMATTER), "Example Bank")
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
		self.assertEqual(shorten("Account fee 11/2026", 80), "Account fee 11/2026")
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
		self.assertEqual(ProposalView(Sentence("x"), why=(Sentence("a"),)).why_states, ())
		stated = ProposalView(
			Sentence("x"), why=(Sentence("a"), Sentence("b")), why_states=["passed", "failed"]
		)
		self.assertEqual(stated.why_states, ("passed", "failed"))
		for states in (("passed",), ("passed", "ticked"), "passed"):
			with self.subTest(states=states), self.assertRaises(InvalidView):
				ProposalView(Sentence("x"), why=(Sentence("a"), Sentence("b")), why_states=states)
		with self.assertRaises(InvalidView):
			VoucherView(Term("x"), lines=("line",))  # type: ignore[arg-type]
		with self.assertRaises(InvalidView):
			VoucherView(Term("x"), rows=("row",))  # type: ignore[arg-type]
		self.assertEqual(ProposalView(Sentence("x"), not_evaluated={"a"}).not_evaluated, frozenset({"a"}))  # type: ignore[arg-type]


CUSTOMER = Reference("10004", (("Customer", "name"),), titled=True)
INVOICE = Reference("anlp-10004-002", (("Sales Invoice", "name"), ("Purchase Invoice", "bill_no")))
SITE = {
	("Customer", "10004"): Found("Customer", "10004", "10004", "Example Customer GmbH"),
	("Sales Invoice", "anlp-10004-002"): Found("Sales Invoice", "ANLP-10004-002", "ANLP-10004-002"),
	("Purchase Invoice", "re-77"): Found("Purchase Invoice", "ACC-PINV-1", "RE-77", "Example Supplier"),
}


def find(reference: Reference) -> Found | None:
	for doctype, _field in reference.places:
		found = SITE.get((doctype, reference.value))
		if found is not None:
			return found
	return None


FINDING = Formatter(
	translate=german, number=lambda value: number_text(value, decimal=",", group="."), find=find
)


class ReferenceTest(TestCase):
	def test_a_reference_is_shown_as_the_site_finds_it_with_its_title_when_titled(self):
		self.assertEqual(text(CUSTOMER, FINDING), "Example Customer GmbH (10004)")
		self.assertEqual(text(INVOICE, FINDING), "ANLP-10004-002")
		self.assertEqual(text(Reference("re-77", INVOICE.places), FINDING), "RE-77")
		self.assertEqual(
			text(Reference("re-77", INVOICE.places, titled=True), FINDING), "Example Supplier (RE-77)"
		)

	def test_a_cell_links_to_the_document_the_site_finds(self):
		self.assertEqual(
			cell(CUSTOMER, FINDING),
			{
				"text": "Example Customer GmbH (10004)",
				"link": {"doctype": "Customer", "name": "10004"},
				"amount": False,
			},
		)
		self.assertEqual(
			cell(Reference("re-77", INVOICE.places), FINDING)["link"],
			{"doctype": "Purchase Invoice", "name": "ACC-PINV-1"},
		)

	def test_what_the_site_does_not_find_or_the_reader_may_not_read_is_shown_as_stored(self):
		unknown = Reference("10005", (("Customer", "name"),), titled=True)
		self.assertEqual(text(unknown, FINDING), "10005")
		self.assertEqual(cell(unknown, FINDING)["link"], None)
		self.assertEqual(text(CUSTOMER, FORMATTER), "10004")

	def test_a_title_that_is_empty_or_the_name_itself_is_not_repeated(self):
		for title in (None, "", " ", "10004"):
			with self.subTest(title=title):
				formatter = Formatter(
					find=lambda reference, title=title: Found("Customer", "10004", "10004", title)
				)
				self.assertEqual(text(CUSTOMER, formatter), "10004")

	def test_a_site_that_fails_or_answers_with_something_else_finds_nothing(self):
		def broken(reference):
			raise RuntimeError("the site is down")

		for formatter in (Formatter(find=broken), Formatter(find=lambda reference: "10004")):
			with self.subTest(formatter=formatter):
				self.assertEqual(text(CUSTOMER, formatter), "10004")
				self.assertIsNone(cell(CUSTOMER, formatter)["link"])

	def test_a_reference_names_its_places_as_pairs_of_document_type_and_field(self):
		for places in ((), ("Customer",), (("Customer", ""),), (("", "name"),), [("Customer", "name")]):
			with self.subTest(places=places), self.assertRaises(InvalidView):
				Reference("10004", places)  # type: ignore[arg-type]
		with self.assertRaises(InvalidView):
			Reference("", (("Customer", "name"),))


class CurrencyTest(TestCase):
	def test_an_amount_without_a_currency_takes_the_currency_of_the_formatter(self):
		formatter = Formatter(number=FORMATTER.number, currency="EUR")
		self.assertEqual(text(Money(Decimal("1190")), formatter), "1.190,00 EUR")
		self.assertEqual(text(Money(Decimal("5"), "USD"), formatter), "5,00 USD")
		self.assertEqual(text(Decimal("3"), formatter), "3,00")


class PartsTest(TestCase):
	def test_a_sentence_in_parts_with_a_link_for_each_document_found(self):
		sentence = Sentence(
			"The text names the invoice {numbers} of {party}.",
			{"numbers": (INVOICE, Reference("x-1", INVOICE.places)), "party": CUSTOMER},
		)
		self.assertEqual(
			parts(sentence, FINDING),
			[
				{"text": "The text names the invoice ", "link": None},
				{"text": "ANLP-10004-002", "link": {"doctype": "Sales Invoice", "name": "ANLP-10004-002"}},
				{"text": ", x-1 of ", "link": None},
				{"text": "Example Customer GmbH (10004)", "link": {"doctype": "Customer", "name": "10004"}},
				{"text": ".", "link": None},
			],
		)
		self.assertEqual(
			"".join(part["text"] for part in parts(sentence, FINDING)), render(sentence, FINDING)
		)

	def test_parts_of_a_sentence_in_a_sentence_and_of_a_link(self):
		inner = Sentence("{party} pays", {"party": CUSTOMER})
		self.assertEqual(
			parts(
				Sentence(
					"Withdrawal of {amount} on {date}",
					{"amount": inner, "date": Link("Bank Account", "Giro")},
				),
				FINDING,
			),
			[
				{"text": "Ausgang über ", "link": None},
				{"text": "Example Customer GmbH (10004)", "link": {"doctype": "Customer", "name": "10004"}},
				{"text": " pays am ", "link": None},
				{"text": "Giro", "link": {"doctype": "Bank Account", "name": "Giro"}},
			],
		)

	def test_parts_of_a_plain_value_and_of_a_sentence_that_does_not_fill(self):
		self.assertEqual(parts("Fee", FINDING), [{"text": "Fee", "link": None}])
		self.assertEqual(parts(None, FINDING), [])
		self.assertEqual(parts(Sentence("Broken {"), FINDING), [{"text": "Broken {", "link": None}])
		self.assertEqual(
			parts(Sentence("{a} and {b}", {"a": "{b}"}), FINDING), [{"text": "{b} and …", "link": None}]
		)
		self.assertEqual(
			parts(Sentence("{a}{b}", {"a": "", "b": CUSTOMER}), FINDING)[0]["link"],
			{"doctype": "Customer", "name": "10004"},
		)

	def test_a_value_that_looks_like_a_marker_stays_text(self):
		self.assertEqual(
			parts(Sentence("{a} {b}", {"a": "\x000\x00", "b": CUSTOMER}), FINDING)[0],
			{"text": "\x000\x00 ", "link": None},
		)


class ProposalWhatTest(TestCase):
	def test_a_proposal_may_say_what_its_voucher_is_apart_from_whether_it_is_proposed(self):
		what = Sentence("bank fee")
		self.assertEqual(ProposalView(Sentence("Proposed: bank fee"), what=what).what, what)
		self.assertIsNone(ProposalView(Sentence("x")).what)
		with self.assertRaises(InvalidView):
			ProposalView(Sentence("x"), what="bank fee")  # type: ignore[arg-type]
