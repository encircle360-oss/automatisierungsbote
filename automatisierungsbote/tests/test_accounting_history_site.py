"""Proposals from history on an ERPNext site: a replay over an invented history of reconciled rows. The earlier rows
of a counterparty are read by its IBAN, its account number or its name, of the same company, Bank Account and
direction only; a booking that was undone does not count. What they agree on is proposed for the next row and, once
confirmed, posted and reconciled; a payment to their party is refused when the master data meanwhile name another
party for the IBAN."""

from decimal import Decimal

import frappe
from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
	create_journal_entry_bts,
)
from frappe.utils import add_days

from automatisierungsbote.packs.accounting import site
from automatisierungsbote.packs.accounting.actions.history_proposal import HISTORY_PROPOSAL, IBAN_KNOWN
from automatisierungsbote.tests.helpers import site_guard
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	COMPANY,
	DAY,
	GIRO,
	SAVINGS,
	SAVINGS_IBAN,
	AccountingSiteTestCase,
	account,
	acting_as,
	iban,
	leaf,
	make,
	make_account,
	party_with_iban,
	transaction,
	transaction_state,
)

setUpModule, tearDownModule = site_guard()

SUPPLIER = "Example History Supplies"


def booked(name: str, second_account: str, party: str | None = None, day=None) -> None:
	"""Reconciles a row by hand with a Bank Entry to the account, with the party where one is given."""
	create_journal_entry_bts(
		name,
		reference_number=name,
		reference_date=day or DAY,
		posting_date=day or DAY,
		entry_type="Bank Entry",
		second_account=second_account,
		party_type="Supplier" if party else None,
		party=party,
	)


class HistoryProposalSiteTest(AccountingSiteTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		make_account("Office supplies", "Indirect Expenses", "Expense", "Expense Account")
		make_account("Postage", "Indirect Expenses", "Expense", "Expense Account")
		make("Supplier", SUPPLIER, {"supplier_name": SUPPLIER, "supplier_group": leaf("Supplier Group")})
		cls.payable = frappe.get_cached_value("Company", COMPANY, "default_payable_account")

	def earlier(self, days: int, amount, second_account: str, party=None, bank_account=GIRO, **fields) -> str:
		day = add_days(DAY, -days)
		name = transaction(bank_account, day, withdrawal=amount, **fields)
		booked(name, second_account, party, day)
		return name

	def build(self, name: str, **parameters) -> dict:
		return self.preview(HISTORY_PROPOSAL, name, **parameters)

	def codes(self, preview: dict) -> list[str]:
		return [item["code"] for item in preview["reasons"]]

	def test_a_posting_to_the_account_the_earlier_rows_received_is_proposed_and_posted(self):
		counterparty = iban(6101)
		rows = [
			self.earlier(days, 23.10, account("Office supplies"), bank_party_iban=counterparty)
			for days in (40, 20)
		]
		name = transaction(GIRO, DAY, withdrawal=24.90, bank_party_iban=counterparty, description="Order 1")
		preview = self.build(name)
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", True), preview["reasons"])
		self.assertEqual(self.codes(preview)[:3], ["history_unanimous", "history_booking", "history_booking"])
		self.assertEqual([item["bank_transaction"] for item in preview["history"]["bookings"]], rows[::-1])
		lines = {line["account"]: (line["debit"], line["credit"]) for line in preview["voucher"]["lines"]}
		self.assertEqual(lines[account("Office supplies")], (Decimal("24.90"), Decimal(0)))
		self.assertEqual(
			self.failed(HISTORY_PROPOSAL, preview), {"bank.automatic_allowed": "proposed_from_history"}
		)
		with acting_as(ACTOR):
			reference = self.registry.action(HISTORY_PROPOSAL).execute(preview)
		self.assertEqual(reference["doctype"], "Journal Entry")
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))

	def test_a_payment_to_the_party_the_earlier_rows_paid_on_account(self):
		counterparty = iban(6102)
		for days in (50, 30, 10):
			self.earlier(days, 80, self.payable, SUPPLIER, bank_party_iban=counterparty)
		name = transaction(GIRO, DAY, withdrawal=80, bank_party_iban=counterparty, description="Monthly fee")
		preview = self.build(name)
		voucher = preview["voucher"]
		self.assertEqual(
			(voucher["doctype"], voucher["party"], voucher["references"]), ("Payment Entry", SUPPLIER, [])
		)
		failed = self.failed(HISTORY_PROPOSAL, preview)
		self.assertEqual(set(failed), {"bank.automatic_allowed", IBAN_KNOWN})
		facts = self.facts(name)
		self.assertFalse(self.registry.check(IBAN_KNOWN).evaluate(facts, preview).passed)
		self.assertIsNotNone(site.offer_iban(facts, preview))
		with acting_as(ACTOR):
			reference = self.registry.action(HISTORY_PROPOSAL).execute(preview)
		self.assertEqual(
			frappe.db.get_value("Payment Entry", reference["name"], ["party", "unallocated_amount"]),
			(SUPPLIER, 80),
		)

	def test_a_payment_is_refused_once_the_master_data_name_another_party(self):
		counterparty = iban(6103)
		for days in (50, 30):
			self.earlier(days, 81, self.payable, SUPPLIER, bank_party_iban=counterparty)
		name = transaction(GIRO, DAY, withdrawal=81, bank_party_iban=counterparty)
		preview = self.build(name)
		self.assertEqual(preview["voucher"]["party"], SUPPLIER)
		party_with_iban("Supplier", "Example Other Supplies", counterparty)
		with acting_as(ACTOR), self.assertRaises(site.Refused):
			self.registry.action(HISTORY_PROPOSAL).execute(preview)
		self.assertEqual(self.codes(self.build(name))[0], "history_other_party")

	def test_only_the_same_counterparty_on_the_same_account_and_direction(self):
		counterparty = iban(6104)
		self.earlier(30, 12, account("Office supplies"), bank_party_iban=counterparty)
		self.earlier(25, 12, account("Office supplies"), bank_account=SAVINGS, bank_party_iban=counterparty)
		self.earlier(20, 12, account("Office supplies"), bank_party_iban=iban(6105))
		deposit = transaction(GIRO, add_days(DAY, -15), deposit=12, bank_party_iban=counterparty)
		booked(deposit, account("Office supplies"), day=add_days(DAY, -15))
		name = transaction(GIRO, DAY, withdrawal=12, bank_party_iban=counterparty)
		preview = self.build(name)
		self.assertEqual(self.codes(preview), ["history_too_short"])

	def test_by_the_name_where_the_row_names_no_account(self):
		for days in (30, 20):
			self.earlier(days, 3.5, account("Postage"), bank_party_name="Example Post Office")
		name = transaction(GIRO, DAY, withdrawal=3.5, bank_party_name="example post office")
		self.assertEqual(self.build(name)["status"], "certain")
		other = transaction(
			GIRO, DAY, withdrawal=3.5, bank_party_name="Example Post", bank_party_iban=iban(6106)
		)
		self.assertEqual(self.codes(self.build(other)), ["history_too_short"])

	def test_an_undone_booking_does_not_count_and_another_account_breaks_unanimity(self):
		counterparty = iban(6107)
		first = self.earlier(30, 9, account("Office supplies"), bank_party_iban=counterparty)
		self.earlier(20, 9, account("Office supplies"), bank_party_iban=counterparty)
		name = transaction(GIRO, DAY, withdrawal=9, bank_party_iban=counterparty)
		self.assertEqual(self.build(name)["status"], "certain")
		(entry,) = frappe.get_all(
			"Bank Transaction Payments", filters={"parent": first}, pluck="payment_entry"
		)
		frappe.get_doc("Journal Entry", entry).cancel()
		self.assertEqual(self.codes(self.build(name)), ["history_too_short"])
		self.earlier(10, 9, account("Postage"), bank_party_iban=counterparty)
		self.assertEqual(self.codes(self.build(name)), ["history_not_unanimous"])

	def test_the_thresholds_of_the_rule(self):
		counterparty = iban(6108)
		for days in (40, 30):
			self.earlier(days, 7, account("Office supplies"), bank_party_iban=counterparty)
		name = transaction(GIRO, DAY, withdrawal=7, bank_party_iban=counterparty)
		self.assertEqual(self.codes(self.build(name, max_age_days=35)), ["history_too_short"])
		self.assertEqual(self.build(name, min_history=2, window=2)["status"], "certain")
		self.assertEqual(self.codes(self.build(name, min_history=3)), ["history_too_short"])

	def test_the_counterparty_of_a_rule_of_its_own_gets_no_proposal(self):
		name = transaction(GIRO, DAY, withdrawal=7, bank_party_iban=SAVINGS_IBAN)
		self.assertEqual(self.codes(self.build(name))[0], "history_counterparty_of_own_rule")
