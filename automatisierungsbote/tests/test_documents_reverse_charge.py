"""The German rate of each line of a reverse charge: what the document prints there is 0, so the rate comes from the
supplier's earlier invoices on the same account under the same tax case, else from a rate the reading gives the line,
else it is proposed. Every name and amount is invented."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.documents import reverse_charge
from automatisierungsbote.packs.documents.history import HistoryLine
from automatisierungsbote.packs.documents.line_accounts import BookedLine
from automatisierungsbote.tests import documents_taxes as taxes

OFFICE, BOOKS = "4930 - Office supplies - EXT", "4940 - Books - EXT"
REVERSE = taxes.LOCALISED_REVERSE
TEMPLATES = {REVERSE.name: REVERSE}
ITEMS = taxes.item_templates(taxes.LOCALISED)
DAY = date(2026, 3, 2)


def line(number=1, account=OFFICE, rate=None):
	return BookedLine(
		number,
		"Consulting",
		"",
		"",
		Decimal(1),
		None,
		None,
		None,
		Decimal(100),
		rate,
		account,
		None,
		"",
		True,
	)


def earlier(day=1, account=OFFICE, template=REVERSE.name, item="19 %"):
	return HistoryLine(f"PINV-{day:02d}", date(2026, 2, day), account, template, "x", Decimal(10), item)


def rates(lines, history, before=DAY):
	return reverse_charge.line_rates(lines, history, before, TEMPLATES, ITEMS)


class LineRatesTest(TestCase):
	def test_the_supplier_s_earlier_lines_on_the_account_give_the_rate(self):
		self.assertEqual(
			rates([line(), line(2, BOOKS)], [earlier(1), earlier(2), earlier(3, BOOKS, item="7 %")]),
			[
				{"line": 1, "rate": "19", "source": "history"},
				{"line": 2, "rate": "7", "source": "history"},
			],
		)

	def test_earlier_lines_at_different_rates_give_none(self):
		self.assertEqual(
			rates([line()], [earlier(1), earlier(2, item="7 %")]),
			[{"line": 1, "rate": None, "source": "none"}],
		)

	def test_what_does_not_count_as_history(self):
		for history in (
			[earlier(1, BOOKS)],
			[earlier(1, template="Domestic Input Tax")],
			[earlier(1, item="")],
			[earlier(1, item="No such template")],
			[earlier(1, item="0 %")],
			[HistoryLine("PINV-9", date(2026, 3, 5), OFFICE, REVERSE.name, "x", Decimal(1), "19 %")],
		):
			with self.subTest(history=history):
				self.assertEqual(rates([line()], history), [{"line": 1, "rate": None, "source": "none"}])
		self.assertEqual(rates([line()], [earlier(1)], before=None)[0]["source"], "history")

	def test_a_rate_the_reading_gives_the_line_is_taken_where_the_history_gives_none(self):
		self.assertEqual(
			rates([line(rate=Decimal(7)), line(2, rate=Decimal(0))], []),
			[
				{"line": 1, "rate": "7", "source": "reading"},
				{"line": 2, "rate": None, "source": "none"},
			],
		)

	def test_the_rate_an_item_tax_template_gives_a_template_is_the_one_of_its_adding_rows(self):
		by_name = {item.name: item for item in ITEMS}
		self.assertEqual(reverse_charge.item_rate(by_name["19 %"], REVERSE), Decimal(19))
		self.assertEqual(reverse_charge.item_rate(by_name["7 %"], REVERSE), Decimal(7))
		self.assertIsNone(reverse_charge.item_rate(by_name["0 %"], REVERSE))
