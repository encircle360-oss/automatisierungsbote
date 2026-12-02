"""The candidates of a bank row on an ERPNext site: the open invoices, the parties, the earlier bookings of the
counterparty and the invoices that are settled already, read from the database into the facts a model step takes.
The facts are provided only for a row that waits and a company that allows model steps."""

import json

import frappe
from frappe.utils import add_days

from automatisierungsbote.packs.accounting import candidates
from automatisierungsbote.tests.helpers import site_guard
from automatisierungsbote.tests.test_accounting_history_site import booked
from automatisierungsbote.tests.test_accounting_site import (
	COMPANY,
	DAY,
	GIRO,
	AccountingSiteTestCase,
	iban,
	invoice,
	party_with_iban,
	transaction,
)

setUpModule, tearDownModule = site_guard()

SETTINGS = "Automation Company Settings"
PROVIDER = "bank.candidates"


class CandidatesSiteTest(AccountingSiteTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists(SETTINGS, COMPANY):
			frappe.get_doc({"doctype": SETTINGS, "company": COMPANY}).insert(ignore_permissions=True)
		cls.payable = frappe.get_cached_value("Company", COMPANY, "default_payable_account")

	def setUp(self):
		super().setUp()
		self.allow(True)
		self.addCleanup(self.allow, False)

	def allow(self, allowed: bool) -> None:
		frappe.db.set_value(SETTINGS, COMPANY, "model_steps_allowed", int(allowed))

	def provided(self, name: str) -> dict:
		return self.registry.fact_provider(PROVIDER).provide(frappe.get_doc("Bank Transaction", name))

	def entry(self, provided: dict, invoice_number: str) -> dict:
		found = [item for item in candidates.entries_of(provided) if item.get("invoice") == invoice_number]
		self.assertEqual(len(found), 1, provided["candidate_context"])
		return found[0]

	def test_the_provider_declares_its_facts(self):
		provider = self.registry.fact_provider(PROVIDER)
		self.assertEqual(
			[fact.key for fact in provider.facts],
			[
				"candidate_options",
				"candidate_context",
				"candidate_count",
				"document_readings",
				"candidate_account_kinds",
			],
		)

	def test_the_kinds_of_the_accounts_the_company_names_are_provided_as_json(self):
		supplier = "Example Candidate Kinds"
		account = party_with_iban("Supplier", supplier, iban(7090))
		name = transaction(GIRO, DAY, withdrawal=12.34, bank_party_iban=account, description="Kinds")
		kinds = json.loads(self.provided(name)["candidate_account_kinds"])
		self.assertIsInstance(kinds, dict)
		self.assertLessEqual(set(kinds.values()), {"transfer", "payroll", "tax"})

	def test_a_purchase_invoice_named_in_the_text_is_the_first_candidate_and_gives_its_document(self):
		supplier = "Example Candidate Supplies"
		account = party_with_iban("Supplier", supplier, iban(7001))
		named = invoice("Supplier", supplier, 119.37, add_days(DAY, -10), "CAND-1001")
		invoice("Supplier", supplier, 50.11, add_days(DAY, -9), "CAND-1002")
		name = transaction(
			GIRO,
			DAY,
			withdrawal=119.37,
			bank_party_iban=account,
			bank_party_name=supplier,
			description="Payment CAND-1001",
		)
		provided = self.provided(name)
		self.assertEqual(provided["candidate_options"][-1], "none")
		self.assertEqual(provided["candidate_count"], len(provided["candidate_options"]) - 1)
		first = candidates.candidate_of(provided, "1")
		self.assertEqual(
			(first["type"], first["invoice"], first["document"], first["party"], first["gross"]),
			("purchase_invoice", "CAND-1001", named, supplier, "119.37"),
		)
		self.assertEqual(first["days_before_payment"], 10)
		self.assertLessEqual(
			{"number_in_row_text", "amount_equals_row", "party_owns_counterparty_account"},
			set(first["reasons"]),
		)
		other = self.entry(provided, "CAND-1002")
		self.assertNotIn("amount_equals_row", other["reasons"])
		parties = [item for item in candidates.entries_of(provided) if item["type"] == "supplier_party"]
		self.assertIn(supplier, [item["party"] for item in parties])

	def test_a_sales_invoice_is_quoted_by_its_name_for_a_deposit(self):
		customer = "Example Candidate Customer"
		account = party_with_iban("Customer", customer, iban(7002))
		sold = invoice("Customer", customer, 77.43, add_days(DAY, -10))
		name = transaction(GIRO, DAY, deposit=77.43, bank_party_iban=account, description=f"Thanks {sold}")
		first = candidates.candidate_of(self.provided(name), "1")
		self.assertEqual(
			(first["type"], first["invoice"], first["document"], first["party"]),
			("sales_invoice", sold, sold, customer),
		)
		self.assertIn("number_in_row_text", first["reasons"])

	def test_the_earlier_bookings_of_the_counterparty_are_listed_with_their_payments(self):
		supplier = "Example Candidate History"
		account = party_with_iban("Supplier", supplier, iban(7003))
		for days in (40, 20):
			day = add_days(DAY, -days)
			earlier = transaction(GIRO, day, withdrawal=80, bank_party_iban=account)
			booked(earlier, self.payable, supplier, day)
		name = transaction(GIRO, DAY, withdrawal=91.91, bank_party_iban=account, description="Monthly")
		provided = self.provided(name)
		found = [item for item in candidates.entries_of(provided) if item["type"] == "earlier_booking"]
		self.assertEqual(len(found), 1)
		self.assertEqual(
			(found[0]["booking"], found[0]["times"], found[0]["last_amount"]),
			(f"payment Supplier {supplier}", 2, "80.00"),
		)
		self.assertEqual(
			[payment["date"] for payment in found[0]["recent_payments"]],
			[str(add_days(DAY, -20)), str(add_days(DAY, -40))],
		)
		party = [item for item in candidates.entries_of(provided) if item.get("party") == supplier]
		self.assertEqual(
			[item["reasons"][0] for item in party if item["type"] == "supplier_party"],
			["earlier_bookings_with_this_counterparty:2"],
		)

	def test_an_opening_invoice_is_a_candidate_unless_the_original_is_paid(self):
		supplier = "Example Candidate Opening"
		account = party_with_iban("Supplier", supplier, iban(7004))
		open_one = invoice("Supplier", supplier, 61.17, add_days(DAY, -30), "OPEN-0001")
		settled = invoice("Supplier", supplier, 62.17, add_days(DAY, -30), "OPEN-0002")
		original = invoice("Supplier", supplier, 62.17, add_days(DAY, -60), "ORIG-100200")
		for name, number in ((open_one, "ORIG-100100"), (settled, "ORIG-100200")):
			frappe.db.set_value("Purchase Invoice", name, "is_opening", "Yes")
			frappe.db.set_value(
				"Purchase Invoice Item",
				{"parent": name},
				"description",
				f"{number} Opening balance",
			)
		frappe.db.set_value("Purchase Invoice", original, "outstanding_amount", 0)
		for amount, number in ((61.17, "ORIG-100100"), (62.17, "ORIG-100200")):
			name = transaction(
				GIRO,
				DAY,
				withdrawal=amount,
				bank_party_iban=account,
				description=f"Payment {number}",
			)
			numbers = {item.get("invoice") for item in candidates.entries_of(self.provided(name))}
			if number == "ORIG-100100":
				self.assertIn("OPEN-0001", numbers)
				self.assertEqual(
					self.entry(self.provided(name), "OPEN-0001")["text"], "ORIG-100100 Opening balance"
				)
			else:
				self.assertNotIn("OPEN-0002", numbers)

	def test_nothing_is_provided_where_model_steps_are_not_allowed(self):
		supplier = "Example Candidate Off"
		account = party_with_iban("Supplier", supplier, iban(7005))
		name = transaction(GIRO, DAY, withdrawal=33.33, bank_party_iban=account)
		self.assertIn("candidate_options", self.provided(name))
		self.allow(False)
		self.assertEqual(self.provided(name), {})

	def test_nothing_is_provided_for_a_row_that_waits_for_nobody(self):
		supplier = "Example Candidate Done"
		account = party_with_iban("Supplier", supplier, iban(7006))
		name = transaction(GIRO, DAY, withdrawal=33.34, bank_party_iban=account)
		frappe.db.set_value("Bank Transaction", name, "unallocated_amount", 0)
		self.assertEqual(self.provided(name), {})
