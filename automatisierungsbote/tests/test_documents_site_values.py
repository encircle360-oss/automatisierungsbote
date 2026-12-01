"""What a row of the site means to the chain: the tax case a template books, the template of a document, an account
of the chart, the master data of the company and a purchase invoice seen before. Every name and amount is invented."""

from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.documents import duplicates
from automatisierungsbote.packs.documents import site_values as values
from automatisierungsbote.packs.documents.history import NO_TAX
from automatisierungsbote.packs.documents.structure_templates import BankAccount
from automatisierungsbote.packs.documents.supplier import SupplierRecord
from automatisierungsbote.tests import documents_taxes as taxes


def template(name, *rows):
	return values.TaxTemplate(name, tuple(rows))


def kinds(templates):
	return {item.name: values.kind_of(item) for item in templates}


class ItemTaxTemplatesTest(TestCase):
	def test_templates_are_identified_by_what_they_post_where_the_rates_lie_in_the_accounts(self):
		self.assertEqual(
			kinds(taxes.LOCALISED),
			{
				"Domestic Input Tax": "domestic",
				"Intra-community Acquisition": "eu_goods",
				"Reverse Charge 13b": "b13",
			},
		)
		self.assertEqual(
			values.identify(taxes.LOCALISED).templates.keys(),
			values.identify(taxes.standard(taxes.SKR03)).templates.keys(),
		)

	def test_a_company_carries_its_rates_in_item_templates_where_no_row_has_a_rate(self):
		self.assertTrue(all(values.rates_in_accounts(item) for item in taxes.LOCALISED))
		self.assertFalse(any(values.rates_in_accounts(item) for item in taxes.standard(taxes.SKR03)))
		self.assertFalse(values.rates_in_accounts(template("No tax")))

	def test_each_rate_has_the_item_template_that_gives_exactly_that_rate_to_its_account(self):
		domestic = taxes.LOCALISED[0]
		found = values.item_templates(domestic, taxes.item_templates(taxes.LOCALISED))
		self.assertEqual(found, {Decimal(19): "19 %", Decimal(7): "7 %"})

	def test_a_rate_no_item_template_gives_has_none_and_a_renamed_template_is_found_by_what_it_maps(self):
		domestic = taxes.LOCALISED[0]
		everything = taxes.item_templates(taxes.LOCALISED)
		renamed = tuple(values.ItemTaxTemplate(f"Satz {item.name}", item.rates) for item in everything[:2])
		self.assertEqual(
			values.item_templates(domestic, renamed), {Decimal(19): "Satz 19 %", Decimal(7): "Satz 7 %"}
		)
		self.assertEqual(values.item_templates(domestic, everything[1:]), {Decimal(7): "7 %"})
		self.assertEqual(values.item_templates(domestic, ()), {})
		wrong = (values.ItemTaxTemplate("Mixed", {row.account: Decimal(19) for row in domestic.rows}),)
		self.assertEqual(values.item_templates(domestic, wrong), {})

	def test_a_rate_is_named_without_the_zeros_it_was_written_with(self):
		self.assertEqual(
			[values.rate_key(Decimal(text)) for text in ("19", "19.0", "7.00", "5.50", "0")],
			["19", "19", "7", "5.5", "0"],
		)


class KindTest(TestCase):
	def test_a_template_is_known_by_what_it_posts_on_every_standard_chart(self):
		for chart in (taxes.SKR03, taxes.SKR04, taxes.STANDARD):
			with self.subTest(chart=chart["d19"]):
				self.assertEqual(
					kinds(taxes.standard(chart)),
					{
						"Domestic Input Tax": "domestic",
						"Intra-community Acquisition": "eu_goods",
						"Reverse Charge 13b": "b13",
					},
				)

	def test_a_template_without_rows_books_no_tax(self):
		self.assertEqual(values.kind_of(template("No tax")), "none")

	def test_what_the_rows_do_not_say_is_not_identified(self):
		asset = taxes.row("Add", 19, "1576", "Asset", "Input tax")
		liability = taxes.row("Deduct", 19, "1787", "Liability", "Tax owed")
		for rows in (
			(taxes.row("Add", 19, "1576", "Asset", "Input tax", charge="Actual"),),
			(taxes.row("Add", 0, "1576", "Asset", "Input tax"),),
			(taxes.row("Add", 19, "1576", "Liability", "Input tax"),),
			(asset, taxes.row("Deduct", 7, "1787", "Liability", "Tax owed")),
			(asset, taxes.row("Deduct", 19, "1787", "Asset", "Tax owed")),
			(taxes.row("Deduct", 19, "1787", "Liability", "Tax owed"),),
			(asset, liability),
			(taxes.row("Add", 19, "1787", "Asset", "Input tax"),),
			(
				taxes.row("Add", 19, "1574", "Asset", "Input tax"),
				taxes.row("Deduct", 19, "1787", "Liability", "Tax owed"),
			),
		):
			with self.subTest(rows=[row.account for row in rows]):
				self.assertIsNone(values.kind_of(template("x", *rows)))

	def test_the_role_of_an_account_is_its_number_in_a_standard_chart_and_else_the_words_of_its_name(self):
		self.assertEqual(taxes.row("Add", 19, "1574", "Asset", "x").role, "ig_input")
		self.assertEqual(taxes.row("Deduct", 19, "3837", "Liability", "x").role, "b13_tax")
		self.assertEqual(taxes.row("Add", 19, "", "Asset", "Vorsteuer nach 13b").role, "b13_input")
		self.assertEqual(taxes.row("Deduct", 19, "", "Liability", "USt innergem. Erwerb").role, "ig_tax")
		self.assertEqual(taxes.row("Add", 19, "9999", "Asset", "Input tax").role, "")


class IdentifyTest(TestCase):
	def names(self, templates, preferred=()):
		found = values.identify(templates, preferred)
		return {case: item.name for case, item in found.templates.items()}, found.missing

	def test_every_tax_case_that_needs_a_template_is_identified_on_each_standard_chart(self):
		for chart in (taxes.SKR03, taxes.SKR04, taxes.STANDARD):
			with self.subTest(chart=chart["d19"]):
				found, missing = self.names(taxes.standard(chart))
				self.assertEqual(missing, ())
				self.assertEqual(found["domestic"], "Domestic Input Tax")
				self.assertEqual(found["eu_goods"], "Intra-community Acquisition")
				self.assertEqual(found["eu_service_rc"], found["third_country_rc"])
				self.assertEqual(found["eu_service_rc"], "Reverse Charge 13b")

	def test_renamed_templates_are_identified_all_the_same(self):
		found, missing = self.names(
			taxes.standard(taxes.SKR03, "Vorsteuer 19/7", "Erwerb EU", "Leistung 13b")
		)
		self.assertEqual(
			(missing, found["domestic"], found["eu_goods"], found["eu_service_rc"]),
			((), "Vorsteuer 19/7", "Erwerb EU", "Leistung 13b"),
		)

	def test_the_import_of_goods_and_templates_that_post_something_else_are_not_identified(self):
		import_goods = template(
			"Einfuhr",
			taxes.row("Add", 19, "1576", "Asset", "Vorsteuer"),
			values.TaxRow(
				"On Net Total",
				"Deduct",
				Decimal(0),
				"1588 - x",
				"1588",
				"Asset",
				"Entstandene Einfuhrumsatzsteuer",
			),
		)
		self.assertEqual(self.names([import_goods]), ({}, values.NEEDS_TEMPLATE))

	def test_an_account_without_a_standard_number_is_told_by_the_words_of_its_name(self):
		found, missing = self.names(taxes.standard(taxes.UNNUMBERED))
		self.assertEqual(missing, ())
		self.assertEqual(found["eu_goods"], "Intra-community Acquisition")
		self.assertEqual(found["third_country_rc"], "Reverse Charge 13b")

	def test_a_reverse_charge_with_accounts_nothing_tells_apart_is_not_identified_and_the_case_is_named(self):
		own = [
			template(
				"A",
				taxes.row("Add", 19, "4711", "Asset", "Input"),
				taxes.row("Deduct", 19, "4712", "Liability", "Owed"),
			),
			template(
				"B",
				taxes.row("Add", 19, "4713", "Asset", "Input"),
				taxes.row("Deduct", 19, "4714", "Liability", "Owed"),
			),
			taxes.standard(taxes.SKR03)[0],
		]
		found, missing = self.names(own)
		self.assertEqual(found, {"domestic": "Domestic Input Tax"})
		self.assertEqual(missing, ("eu_goods", "eu_service_rc", "third_country_rc"))

	def test_templates_that_post_differently_for_one_case_identify_none_for_it(self):
		twin = template("Domestic other", taxes.row("Add", 19, "1599", "Asset", "Other input tax"))
		found, missing = self.names([*taxes.standard(taxes.SKR03), twin])
		self.assertNotIn("domestic", found)
		self.assertEqual(missing, ("domestic",))

	def test_templates_that_post_the_same_are_one_choice_the_one_the_supplier_used_last_where_it_is_among_them(
		self,
	):
		twin = template("A twin", *taxes.DOMESTIC.rows)
		self.assertEqual(self.names([twin, *taxes.TEMPLATES])[0]["domestic"], "A twin")
		self.assertEqual(
			self.names([twin, *taxes.TEMPLATES], {"Domestic Input Tax"})[0]["domestic"], "Domestic Input Tax"
		)
		self.assertEqual(self.names([twin, *taxes.TEMPLATES], {"Something else"})[0]["domestic"], "A twin")

	def test_no_template_at_all_identifies_none_and_the_case_without_tax_is_compared_as_a_line_without_one(
		self,
	):
		found = values.identify([])
		self.assertEqual((dict(found.templates), found.missing), ({}, values.NEEDS_TEMPLATE))
		self.assertEqual(found.names, {"no_tax": NO_TAX})
		self.assertEqual(values.identify(taxes.TEMPLATES).names["domestic"], "Domestic Input Tax")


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
