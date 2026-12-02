"""The action `bank.candidate_choice` on an ERPNext site: the candidate a model chose, read from the list of the row,
becomes the payment of that invoice, the payment to that party or nothing, is checked, and is posted and reconciled
like the booking of the action that makes it. A payment is refused for a party when the IBAN of the row is recorded
for another party."""

from decimal import Decimal

import frappe
from frappe.utils import add_days

from automatisierungsbote.packs.accounting import candidates, site
from automatisierungsbote.packs.accounting.actions.candidate_choice import (
	CANDIDATE_CHOICE,
	NOT_OTHER_PARTY,
)
from automatisierungsbote.tests.helpers import site_guard
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	COMPANY,
	DAY,
	GIRO,
	RULE,
	AccountingSiteTestCase,
	acting_as,
	iban,
	invoice,
	outstanding,
	party_with_iban,
	transaction,
	transaction_state,
)

setUpModule, tearDownModule = site_guard()

SETTINGS = "Automation Company Settings"
PROVIDER = "bank.candidates"
PARAMETERS = {"rule": RULE | {"answer_as": "choice"}}


class CandidateChoiceSiteTest(AccountingSiteTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists(SETTINGS, COMPANY):
			frappe.get_doc({"doctype": SETTINGS, "company": COMPANY}).insert(ignore_permissions=True)

	def setUp(self):
		super().setUp()
		frappe.db.set_value(SETTINGS, COMPANY, "model_steps_allowed", 1)
		self.addCleanup(frappe.db.set_value, SETTINGS, COMPANY, "model_steps_allowed", 0)

	def provided(self, name: str) -> dict:
		return self.registry.fact_provider(PROVIDER).provide(frappe.get_doc("Bank Transaction", name))

	def option_of(self, provided: dict, **wanted) -> str:
		"""The option of the one entry of the list that has these values."""
		found = [
			str(entry["n"])
			for entry in candidates.entries_of(provided)
			if all(entry.get(key) == value for key, value in wanted.items())
		]
		self.assertEqual(len(found), 1, (wanted, provided["candidate_context"]))
		return found[0]

	def choose(self, name: str, answer: str) -> tuple[dict, dict]:
		"""The facts of the case with the answer of the model, and the preview of the action built from them."""
		facts = {**self.facts(name), **self.provided(name), "choice": answer}
		return facts, self.registry.action(CANDIDATE_CHOICE).build(facts, PARAMETERS)

	def failed(self, action: str, preview: dict, facts: dict | None = None) -> dict:
		return {
			check.name: result.reason.code
			for check in self.registry.checks_for(action)
			for result in (check.evaluate(facts or {}, preview),)
			if not result.passed
		}

	def test_the_payment_of_the_chosen_invoice_is_posted_and_undone(self):
		supplier = "Example Choice Supplies"
		account = party_with_iban("Supplier", supplier, iban(7101))
		bill = invoice("Supplier", supplier, 119.37, add_days(DAY, -10), "CHOICE-1001")
		name = transaction(
			GIRO,
			DAY,
			withdrawal=119.37,
			bank_party_iban=account,
			bank_party_name=supplier,
			description="Monthly",
		)
		option = self.option_of(self.provided(name), document=bill)
		facts, preview = self.choose(name, option)
		self.assertEqual(
			(preview["status"], preview["proposal_only"]), ("certain", False), preview["reasons"]
		)
		self.assertEqual(preview["reasons"][0]["code"], "candidate_chosen")
		self.assertEqual((preview["voucher"]["invoice"], preview["voucher"]["party"]), (bill, supplier))
		self.assertEqual(self.failed(CANDIDATE_CHOICE, preview, facts), {})
		with acting_as(ACTOR):
			reference = self.registry.action(CANDIDATE_CHOICE).execute(preview)
		self.assertEqual(reference["doctype"], "Payment Entry")
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		self.assertEqual(outstanding("Purchase Invoice", bill), Decimal(0))
		with acting_as(ACTOR):
			self.registry.action(CANDIDATE_CHOICE).undo(
				{"doctype": reference["doctype"], "name": reference["name"]}, "wrong choice"
			)
		self.assertEqual(outstanding("Purchase Invoice", bill), Decimal("119.37"))

	def test_the_chosen_party_is_paid_on_account_where_no_invoice_fits(self):
		supplier = "Example Choice On Account"
		account = party_with_iban("Supplier", supplier, iban(7102))
		name = transaction(
			GIRO, DAY, withdrawal=91.91, bank_party_iban=account, bank_party_name=supplier, description="Fee"
		)
		option = self.option_of(self.provided(name), type="supplier_party", party=supplier)
		facts, preview = self.choose(name, option)
		self.assertEqual(preview["status"], "certain", preview["reasons"])
		self.assertEqual((preview["voucher"]["party"], preview["voucher"]["references"]), (supplier, []))
		self.assertEqual(
			self.failed(CANDIDATE_CHOICE, preview, facts), {"bank.automatic_allowed": "proposal_only"}
		)
		with acting_as(ACTOR):
			reference = self.registry.action(CANDIDATE_CHOICE).execute(preview)
		self.assertEqual(
			frappe.db.get_value("Payment Entry", reference["name"], ["party", "unallocated_amount"]),
			(supplier, 91.91),
		)
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))

	def test_none_books_nothing_and_leaves_the_row_open(self):
		supplier = "Example Choice None"
		account = party_with_iban("Supplier", supplier, iban(7103))
		name = transaction(GIRO, DAY, withdrawal=33.33, bank_party_iban=account, bank_party_name=supplier)
		facts, preview = self.choose(name, "none")
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertEqual([item["code"] for item in preview["reasons"]], ["candidate_none"])
		self.assertIn("bank.decision_certain", self.failed(CANDIDATE_CHOICE, preview, facts))
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal("33.33")))

	def test_an_invoice_of_another_party_than_the_owner_of_the_iban_is_refused(self):
		owner = "Example Choice Owner"
		other = "Example Choice Other"
		account = party_with_iban("Supplier", owner, iban(7104))
		party_with_iban("Supplier", other, iban(7105))
		bill = invoice("Supplier", other, 44.44, add_days(DAY, -10), "CHOICE-2001")
		name = transaction(GIRO, DAY, withdrawal=44.44, bank_party_iban=account, description="Payment")
		option = self.option_of(self.provided(name), document=bill)
		facts, preview = self.choose(name, option)
		self.assertEqual(preview["voucher"]["party"], other)
		self.assertEqual(
			self.failed(CANDIDATE_CHOICE, preview, facts).get(NOT_OTHER_PARTY),
			"counterparty_iban_of_other_party",
		)
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action(CANDIDATE_CHOICE).execute(preview)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal("44.44")))
