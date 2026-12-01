"""What a row of the site means to the chain: the tax case a template books, the template of a document, an account
of the chart, the master data of the company and a purchase invoice seen before. Every name and amount is invented."""

from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.documents import duplicates
from automatisierungsbote.packs.documents import site_values as values
from automatisierungsbote.packs.documents.history import NO_TAX
from automatisierungsbote.packs.documents.structure_templates import BankAccount
from automatisierungsbote.packs.documents.supplier import SupplierRecord


def template(name, *rows):
	return values.TaxTemplate(name, tuple(values.TaxRow(*row) for row in rows))


NONE = template("No tax")
NINETEEN = template("Input Tax 19", ("On Net Total", "Add", Decimal(19)))
SEVEN = template("Input Tax 7", ("On Net Total", "Add", Decimal(7)))
REVERSE = template(
	"Reverse Charge", ("On Net Total", "Add", Decimal(19)), ("On Net Total", "Deduct", Decimal(19))
)
ACTUAL = template("Actual", ("Actual", "Add", Decimal(5)))
NEGATIVE = template("Odd", ("On Net Total", "Add", Decimal(0)))


class ClassifyTest(TestCase):
	def test_a_template_without_rows_books_no_tax(self):
		self.assertEqual(values.classify(NONE), ("no_tax", Decimal(0)))

	def test_a_template_with_one_row_that_adds_a_rate_on_the_net_total_is_domestic_input_tax(self):
		self.assertEqual(values.classify(NINETEEN), ("domestic", Decimal(19)))

	def test_a_template_whose_rows_do_not_say_is_unclassified(self):
		for each in (REVERSE, ACTUAL, NEGATIVE):
			with self.subTest(each=each.name):
				self.assertIsNone(values.classify(each))

	def test_the_rate_a_template_adds_to_the_net_total_is_what_is_added_less_what_is_deducted(self):
		self.assertEqual(values.net_rate(NONE), 0)
		self.assertEqual(values.net_rate(NINETEEN), 19)
		self.assertEqual(values.net_rate(REVERSE), 0)
		self.assertIsNone(values.net_rate(ACTUAL))
		self.assertIsNone(values.net_rate(template("x", ("On Net Total", "Other", Decimal(1)))))


class TemplateMapTest(TestCase):
	def test_the_domestic_template_is_the_one_of_the_rate_the_document_prints(self):
		found = values.tax_template_map([NINETEEN, SEVEN, NONE, REVERSE], [Decimal(19)])
		self.assertEqual(found, {"domestic": "Input Tax 19", "no_tax": "No tax"})
		self.assertEqual(
			values.tax_template_map([NINETEEN, SEVEN], [Decimal(7), Decimal(7)])["domestic"], "Input Tax 7"
		)

	def test_no_domestic_template_is_chosen_for_two_rates_or_for_none_that_fits(self):
		self.assertNotIn("domestic", values.tax_template_map([NINETEEN, SEVEN], [Decimal(19), Decimal(7)]))
		self.assertNotIn("domestic", values.tax_template_map([NINETEEN], [Decimal(7)]))
		self.assertNotIn("domestic", values.tax_template_map([NINETEEN], [Decimal(0)]))

	def test_no_template_is_chosen_where_two_fit(self):
		twin = template("Input Tax 19 again", ("On Net Total", "Add", Decimal(19)))
		self.assertNotIn("domestic", values.tax_template_map([NINETEEN, twin], [Decimal(19)]))
		self.assertEqual(values.tax_template_map([NONE, template("Empty")], []), {"no_tax": NO_TAX})

	def test_the_case_without_a_template_is_compared_as_the_history_names_it(self):
		self.assertEqual(values.tax_template_map([], []), {"no_tax": NO_TAX})


class RowsTest(TestCase):
	def test_an_account_of_the_chart_from_its_row(self):
		account = values.chart_account(
			{
				"name": "4930 - Office - MH",
				"account_number": "4930",
				"account_name": "Office",
				"root_type": "Expense",
				"is_group": 0,
				"disabled": 1,
			}
		)
		self.assertEqual(
			(
				account.name,
				account.number,
				account.title,
				account.root_type,
				account.is_group,
				account.disabled,
			),
			("4930 - Office - MH", "4930", "Office", "Expense", False, True),
		)
		bare = values.chart_account({"name": "Petty cash - MH"})
		self.assertEqual((bare.number, bare.title, bare.root_type), ("", "Petty cash - MH", ""))

	def test_the_master_data_are_the_company_and_the_other_entities_of_the_group(self):
		own = values.entity(
			{
				"company_name": "Example Trading GmbH",
				"tax_id": "DE999999999",
				"email": "a@example.com",
				"phone_no": "1",
				"website": "example.com",
			},
			["Teststrasse 1, 12345 Teststadt"],
			[BankAccount("DE02120300000000202051", "Example Bank")],
		)
		other = values.entity({"name": "Example Holding GmbH"})
		found = values.master_data(own, [other])
		self.assertEqual(
			(found.company.name, found.company.vat_id, found.company.addresses),
			("Example Trading GmbH", "DE999999999", ("Teststrasse 1, 12345 Teststadt",)),
		)
		self.assertEqual((found.group[0].name, found.group[0].vat_id), ("Example Holding GmbH", ""))
		self.assertEqual(values.master_data(own).group, ())
		self.assertEqual(values.entity({}).name, "")

	def test_an_invoice_that_exists_is_a_document_seen_with_the_keys_of_its_seller(self):
		record = SupplierRecord("SUP-1", "Example Supplier GmbH", "DE123456789", ())
		seen = values.seen_document(
			{"name": "PINV-1", "supplier": "SUP-1", "bill_no": "RE-7", "is_return": 0}, record
		)
		self.assertEqual((seen.ref, seen.number, seen.document_type), ("PINV-1", "RE-7", "invoice"))
		self.assertTrue({"supplier:SUP-1", "vat_id:de123456789", "name:examplesuppliergmbh"} <= seen.sellers)
		reading = {
			"seller": {"vat_id": "DE 123 456 789", "name": "other"},
			"document": {"number": "RE-7", "type": "invoice"},
		}
		self.assertEqual(duplicates.find_duplicate(reading, [seen]).code.value, "duplicate_document")

	def test_a_return_is_a_credit_note_and_a_supplier_the_site_does_not_know_has_only_its_own_key(self):
		seen = values.seen_document({"name": "PINV-2", "supplier": "SUP-9", "is_return": 1}, None)
		self.assertEqual(
			(seen.document_type, seen.number, seen.sellers),
			("credit_note", "", frozenset({"supplier:SUP-9"})),
		)
