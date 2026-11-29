"""The engine with the accounting pack on an ERPNext site, end to end: a bank fee on a submitted Bank Transaction is
first decided in shadow, which posts nothing; with the rule in the mode Proposal the transaction is evaluated again,
a person confirms the proposal, the fee is posted as a Journal Entry and reconciled with the transaction, and the
undo cancels the voucher and leaves the transaction unreconciled again.

It uses the invented company, accounts and acting user of the accounting pack's own site tests."""

import json
from decimal import Decimal
from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days

from automatisierungsbote import decisions, engine, rules
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, make_rule, user
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	BANK_IBAN,
	COMPANY,
	DAY,
	GIRO,
	account,
	ledger,
	save_settings,
	set_up_the_company,
	transaction,
	transaction_state,
)

DECISION = "Automation Decision"
SETTINGS = "Automation Company Settings"


def fee_rule():
	"""A released rule in shadow: the fees of the own bank, up to 50.00, by the phrase "account fee"."""
	return make_rule(
		f"bank.fee_{frappe.generate_hash(length=8).lower()}",
		release=True,
		company=COMPANY,
		title="Account fees of the bank",
		rule_trigger="bank.transaction_submitted",
		action="bank.fee",
		parameters='{"phrases": ["account fee"], "max_amount": 50.00}',
		conditions=[
			{"condition_group": 1, "fact": "description", "operator": "starts with", "value": "Account fee"},
			{"condition_group": 1, "fact": "counterparty_iban", "operator": "equals", "value": BANK_IBAN},
		],
	)


class BankFeeScenarioTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		save_settings()
		if not frappe.db.exists(SETTINGS, COMPANY):
			frappe.get_doc(
				{
					"doctype": SETTINGS,
					"company": COMPANY,
					"evaluation_enabled": 1,
					"evaluate_from": add_days(DAY, -30),
					"automatic_allowed": 0,
					"acting_user": ACTOR,
				}
			).insert(ignore_permissions=True)

	def setUp(self):
		patcher = mock.patch("frappe.enqueue")
		self.enqueue = patcher.start()
		self.addCleanup(patcher.stop)

	def test_shadow_then_proposal_confirmed_posted_reconciled_and_undone(self):
		rule = fee_rule()
		name = transaction(
			GIRO, DAY, withdrawal=7.5, bank_party_iban=BANK_IBAN, description="Account fee 11/2026"
		)

		shadow = engine.evaluate("Bank Transaction", name, 1)
		stored = frappe.get_doc(DECISION, shadow)
		self.assertEqual((stored.outcome, stored.mode, stored.executed), ("Certain", "Shadow", 0))
		self.assertTrue(all(check.passed for check in stored.checks), [c.reason_code for c in stored.checks])
		self.assertEqual(json.loads(stored.preview)["voucher"]["doctype"], "Journal Entry")
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal("7.5")))
		self.assertFalse(frappe.db.exists("Journal Entry", {"cheque_no": name, "docstatus": 1}))

		with as_user(user("manager")):
			rules.change_mode(rule.name, "Proposal", "Shadow agrees")
			with mock.patch.object(engine, "_enqueue_after_commit") as scheduled:
				self.assertEqual(engine.reevaluate("Bank Transaction", name), {"generation": 2})
		scheduled.assert_called_once_with("Bank Transaction", name, 2)
		proposal = engine.evaluate("Bank Transaction", name, 2)
		stored = frappe.get_doc(DECISION, proposal)
		self.assertEqual((stored.outcome, stored.mode, stored.executed), ("Proposal", "Proposal", 0))
		self.assertIn(proposal, [row.name for row in decisions.open_proposals(COMPANY, limit=1000)])

		with as_user(user("manager")):
			decisions.confirm(proposal)
		stored = frappe.get_doc(DECISION, proposal)
		self.assertEqual(
			(stored.executed, stored.review, stored.result_type), (1, "Confirmed", "Journal Entry")
		)
		voucher = stored.result_document
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		self.assertEqual(
			ledger("Journal Entry", voucher),
			[
				(account("Bank fees"), Decimal("7.5"), Decimal(0), None, DAY),
				(account("Giro"), Decimal(0), Decimal("7.5"), None, DAY),
			],
		)
		self.assertEqual(frappe.db.get_value("Journal Entry", voucher, "owner"), ACTOR)
		self.assertEqual(frappe.db.get_value("Journal Entry", voucher, "automation_decision"), proposal)

		with as_user(user("manager")):
			decisions.undo(proposal, "Booked by hand")
		self.assertEqual(frappe.db.get_value("Journal Entry", voucher, "docstatus"), 2)
		self.assertEqual(transaction_state(name), ("Unreconciled", Decimal("7.5")))
		self.assertIsNotNone(frappe.db.get_value(DECISION, proposal, "undone_at"))
