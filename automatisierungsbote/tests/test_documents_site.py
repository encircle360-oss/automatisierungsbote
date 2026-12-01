"""The reads of the documents pack on an ERPNext site: the suppliers with their VAT IDs and Bank Accounts, the lines
of their submitted Purchase Invoices, and what the pack proposes for the master data. Nothing is written: the
suppliers and their Bank Accounts are as they were after each read. All names are invented; every IBAN has valid
check digits."""

from datetime import date
from decimal import Decimal

import frappe
from frappe.utils import add_days

from automatisierungsbote.packs.documents import documents_site
from automatisierungsbote.packs.documents.history import (
	IBAN_FIELD,
	NO_TAX,
	VAT_ID_FIELD,
	MasterDataProposal,
	summarise,
)
from automatisierungsbote.packs.documents.supplier import MatchReason, SupplierReading
from automatisierungsbote.tests.test_accounting_site import (
	ABBR,
	BANK,
	COMPANY,
	ITEM,
	AccountingSiteTestCase,
	account,
	iban,
	leaf,
	make,
	make_account,
)

SUPPLIES = "Example Documents Supplies GmbH"
PAPER = "Beispiel Papier Handel AG"
TWIN_A, TWIN_B = "Example Twin Alpha Ltd", "Example Twin Beta Ltd"
BARE = "Example Bare Services Ltd"
VAT_SUPPLIES, VAT_PAPER, VAT_TWIN = "DE811111111", "DE822222222", "DE833333333"
TEMPLATE = f"Example Input Tax 19 - {ABBR}"
DAY = date(2027, 2, 10)


def supplier(name: str, **values) -> str:
	return make("Supplier", name, {"supplier_name": name, "supplier_group": leaf("Supplier Group"), **values})


def bank_account(party: str, number: int) -> str:
	return make(
		"Bank Account",
		f"{party} {number} - {BANK}",
		{
			"account_name": f"{party} {number}",
			"bank": BANK,
			"party_type": "Supplier",
			"party": party,
			"iban": iban(number),
		},
	)


def tax_template() -> str:
	if not frappe.db.exists("Purchase Taxes and Charges Template", TEMPLATE):
		frappe.get_doc(
			{
				"doctype": "Purchase Taxes and Charges Template",
				"title": "Example Input Tax 19",
				"company": COMPANY,
				"taxes": [
					{
						"category": "Total",
						"add_deduct_tax": "Add",
						"charge_type": "On Net Total",
						"account_head": account("Value added tax"),
						"description": "Input tax",
						"rate": 19,
					}
				],
			}
		).insert()
	return TEMPLATE


def purchase_invoice(
	party: str, bill_date, lines: list[tuple[str, int]], taxed: bool = False, **values
) -> str:
	"""A submitted Purchase Invoice with one line per (expense account, net amount)."""
	document = {
		"doctype": "Purchase Invoice",
		"company": COMPANY,
		"supplier": party,
		"currency": "EUR",
		"set_posting_time": 1,
		"posting_date": bill_date,
		"bill_date": bill_date,
		"due_date": add_days(bill_date, 30),
		"items": [
			{
				"item_code": ITEM,
				"item_name": f"Line {index}",
				"qty": 1,
				"rate": rate,
				"expense_account": expense,
			}
			for index, (expense, rate) in enumerate(lines, 1)
		],
		**values,
	}
	if taxed:
		document["taxes_and_charges"] = tax_template()
		document["taxes"] = [
			{
				"category": "Total",
				"add_deduct_tax": "Add",
				"charge_type": "On Net Total",
				"account_head": account("Value added tax"),
				"description": "Input tax",
				"rate": 19,
			}
		]
	invoice = frappe.get_doc(document).insert()
	invoice.submit()
	return invoice.name


class DocumentsSiteTest(AccountingSiteTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.office = make_account(
			"Documents office supplies", "Indirect Expenses", "Expense", "Expense Account"
		)
		cls.post = make_account("Documents postage", "Indirect Expenses", "Expense", "Expense Account")
		supplier(SUPPLIES, tax_id=VAT_SUPPLIES)
		supplier(PAPER)
		supplier(TWIN_A, tax_id=VAT_TWIN)
		supplier(TWIN_B, tax_id=VAT_TWIN)
		supplier(BARE)
		for party, number in ((SUPPLIES, 7101), (PAPER, 7102)):
			bank_account(party, number)
		cls.ibans = {SUPPLIES: iban(7101), PAPER: iban(7102)}

	def snapshot(self) -> list:
		return [
			frappe.get_all(doctype, fields=["name", "modified"], order_by="name")
			for doctype in ("Supplier", "Bank Account")
		]

	def match(self, **reading):
		return documents_site.find_supplier(SupplierReading(**reading))

	def test_the_vat_id_finds_the_supplier(self):
		found = self.match(vat_ids=(VAT_SUPPLIES,))
		self.assertEqual((found.supplier, found.reason), (SUPPLIES, MatchReason.VAT_ID))

	def test_the_iban_of_a_bank_account_finds_the_supplier(self):
		found = self.match(account_numbers=(self.ibans[PAPER],))
		self.assertEqual((found.supplier, found.reason), (PAPER, MatchReason.ACCOUNT_NUMBER))

	def test_the_name_finds_the_supplier(self):
		found = self.match(name="Beispiel Papier Handel")
		self.assertEqual((found.supplier, found.reason), (PAPER, MatchReason.NAME))

	def test_a_vat_id_of_two_suppliers_is_ambiguous(self):
		found = self.match(vat_ids=(VAT_TWIN,))
		self.assertEqual((found.supplier, found.reason), (None, MatchReason.AMBIGUOUS))
		self.assertEqual(found.candidates, (TWIN_A, TWIN_B))

	def test_a_disabled_supplier_is_not_found(self):
		name = supplier("Example Retired Ltd", tax_id="DE844444444")
		frappe.db.set_value("Supplier", name, "disabled", 1)
		self.assertIsNone(self.match(vat_ids=("DE844444444",)).supplier)

	def test_the_lines_of_submitted_invoices_are_read_per_line(self):
		purchase_invoice(SUPPLIES, DAY, [(self.office, 10), (self.post, 5)], taxed=True)
		purchase_invoice(SUPPLIES, add_days(DAY, 5), [(self.office, 20)])
		lines = documents_site.earlier_lines(SUPPLIES, COMPANY)
		self.assertEqual(
			[(line.account, line.tax_case, line.net, line.text) for line in lines],
			[
				(self.office, TEMPLATE, Decimal("10.00"), "Line 1"),
				(self.post, TEMPLATE, Decimal("5.00"), "Line 2"),
				(self.office, NO_TAX, Decimal("20.00"), "Line 1"),
			],
		)
		self.assertEqual([line.posted for line in lines][:2], [DAY, DAY])
		found = summarise(lines, add_days(DAY, 6))
		self.assertEqual(
			(found.earlier_lines, found.latest_tax_case, found.split_over_accounts), (3, NO_TAX, True)
		)

	def test_a_draft_a_return_and_the_invoices_of_another_supplier_are_not_history(self):
		before = len(documents_site.earlier_lines(PAPER, COMPANY))
		draft = frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"company": COMPANY,
				"supplier": PAPER,
				"currency": "EUR",
				"items": [{"item_code": ITEM, "qty": 1, "rate": 3, "expense_account": self.office}],
			}
		).insert()
		self.assertEqual(draft.docstatus, 0)
		purchase_invoice(BARE, DAY, [(self.office, 4)])
		self.assertEqual(len(documents_site.earlier_lines(PAPER, COMPANY)), before)

	def test_the_proposals_name_what_the_document_prints_and_the_master_data_lack(self):
		reading = SupplierReading(
			vat_ids=("DE 855 555 555",), account_numbers=(self.ibans[PAPER], iban(7103))
		)
		found = documents_site.master_data_proposals(PAPER, reading)
		self.assertEqual(
			found,
			(
				MasterDataProposal(PAPER, VAT_ID_FIELD, "DE855555555"),
				MasterDataProposal(PAPER, IBAN_FIELD, iban(7103)),
			),
		)

	def test_the_proposals_leave_out_what_another_supplier_has(self):
		reading = SupplierReading(vat_ids=(VAT_SUPPLIES,), account_numbers=(self.ibans[SUPPLIES],))
		self.assertEqual(documents_site.master_data_proposals(PAPER, reading), ())

	def test_the_proposals_for_an_unknown_supplier_are_none(self):
		self.assertEqual(
			documents_site.master_data_proposals("No Such Supplier", SupplierReading(vat_ids=(VAT_PAPER,))),
			(),
		)

	def test_reading_changes_no_party(self):
		before = self.snapshot()
		self.match(
			vat_ids=(VAT_SUPPLIES,),
			account_numbers=(self.ibans[SUPPLIES],),
			name="Example Documents Supplies",
		)
		documents_site.earlier_lines(SUPPLIES, COMPANY)
		documents_site.master_data_proposals(
			PAPER, SupplierReading(vat_ids=("DE866666666",), account_numbers=(iban(7104),))
		)
		self.assertEqual(self.snapshot(), before)
