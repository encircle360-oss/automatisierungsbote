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

from automatisierungsbote import decisions, engine, rules, site_registry
from automatisierungsbote.automatisierungsbote.doctype.automation_company_settings import (
	automation_company_settings,
)
from automatisierungsbote.core.evaluation import StepFailed
from automatisierungsbote.packs.documents import chain_site
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, make_rule, user
from automatisierungsbote.tests.test_accounting_site import (
	ACTOR,
	BANK_IBAN,
	COMPANY,
	CUSTOMER,
	CUSTOMER_IBAN,
	DAY,
	GIRO,
	SUPPLIER,
	account,
	acting_as,
	exact,
	iban,
	invoice,
	ledger,
	make_user,
	party_with_iban,
	save_settings,
	set_up_the_company,
	transaction,
	transaction_state,
)

setUpModule, tearDownModule = helpers.site_guard()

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


class AccountingScenarioTestCase(IntegrationTestCase):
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


class BankFeeScenarioTest(AccountingScenarioTestCase):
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


class PartyPaymentScenarioTest(AccountingScenarioTestCase):
	"""A payment to a supplier of the master data that comes before its invoice: the first decision waits, the sweep
	looks at the row again, and once the invoice is submitted the next generation pays it automatically. An invoice
	rule released before the payment to the party existed still decides as it did."""

	def automatic(self, rule) -> None:
		frappe.db.set_value("Automation Rule", rule.name, "mode", "Automatic")
		before = frappe.db.get_value(SETTINGS, COMPANY, "automatic_allowed")
		frappe.db.set_value(SETTINGS, COMPANY, "automatic_allowed", 1)
		self.addCleanup(frappe.db.set_value, SETTINGS, COMPANY, "automatic_allowed", before)

	def decisions_about(self, name: str) -> list:
		return frappe.get_all(
			DECISION,
			filters={"subject_type": "Bank Transaction", "subject": name},
			fields=["name", "generation", "outcome", "mode", "executed", "result_document", "reasons"],
			order_by="generation",
		)

	def test_a_payment_before_its_invoice_waits_and_the_sweep_pays_it_once_the_invoice_is_there(self):
		supplier = "Example Waiting Supplies"
		account_iban = party_with_iban("Supplier", supplier, iban(3001))
		rule = make_rule(
			f"bank.supplier_payment_{frappe.generate_hash(length=8).lower()}",
			release=True,
			company=COMPANY,
			title="Payment to a supplier of the counterparty's account",
			rule_trigger="bank.transaction_submitted",
			action="bank.party_payment",
			parameters='{"max_days_invoice_after_payment": 31}',
			conditions=[
				{"condition_group": 1, "fact": "direction", "operator": "equals", "value": "withdrawal"},
				{
					"condition_group": 1,
					"fact": "counterparty_party_type",
					"operator": "equals",
					"value": "Supplier",
				},
				{"condition_group": 1, "fact": "counterparty_party", "operator": "equals", "value": supplier},
			],
		)
		self.automatic(rule)
		name = transaction(GIRO, DAY, withdrawal=77, bank_party_iban=account_iban, description="Order 4711")

		engine.evaluate("Bank Transaction", name, 1)
		(first,) = self.decisions_about(name)
		self.assertEqual((first.outcome, first.mode, first.executed), ("Proposal", "Proposal", 0))
		stored = frappe.get_doc(DECISION, first.name)
		failed = {check.check_name: check.reason_code for check in stored.checks if not check.passed}
		self.assertEqual(failed.get("bank.decision_certain"), "payment_on_account")
		self.assertEqual(engine._recheck_company(site_registry.registry(), COMPANY, 1000)[1], 0)

		bill = invoice("Supplier", supplier, 77, add_days(DAY, 3), "WS-0001")
		looked, changed = engine._recheck_company(site_registry.registry(), COMPANY, 1000)
		self.assertGreaterEqual(looked, 1)
		self.assertGreaterEqual(changed, 1)
		_first, second = self.decisions_about(name)
		self.assertEqual(
			(second.generation, second.outcome, second.mode, second.executed), (2, "Certain", "Automatic", 1)
		)
		self.assertIn("sweep_result_changed", second.reasons)
		entry = frappe.get_doc("Payment Entry", second.result_document)
		self.assertEqual([row.reference_name for row in entry.references], [bill])
		self.assertEqual(transaction_state(name), ("Reconciled", Decimal(0)))
		self.assertEqual(
			exact(frappe.db.get_value("Purchase Invoice", bill, "outstanding_amount")), Decimal(0)
		)

	def test_an_invoice_rule_released_before_still_decides_as_before(self):
		"""The content of version 1 of the starter rule for sales invoices: the direction and the pattern, nothing on
		the party of the counterparty."""
		make_rule(
			f"bank.sales_invoice_{frappe.generate_hash(length=8).lower()}",
			release=True,
			company=COMPANY,
			title="Payment of one sales invoice",
			rule_trigger="bank.transaction_submitted",
			action="bank.invoice_payment",
			parameters='{"remark": "Payment of {invoice}, Bank Transaction {bank_transaction}"}',
			conditions=[
				{"condition_group": 1, "fact": "direction", "operator": "equals", "value": "deposit"},
				{
					"condition_group": 1,
					"fact": "description",
					"operator": "matches pattern",
					"value": r"ACC-SINV-\d{4}-\d{5}",
				},
			],
		)
		sale = invoice("Customer", CUSTOMER, 321, add_days(DAY, -5))
		name = transaction(
			GIRO, DAY, deposit=321, bank_party_iban=CUSTOMER_IBAN, description=f"Payment {sale}"
		)
		engine.evaluate("Bank Transaction", name, 1)
		(decision,) = self.decisions_about(name)
		self.assertEqual((decision.outcome, decision.mode, decision.executed), ("Certain", "Shadow", 0))
		preview = json.loads(frappe.db.get_value(DECISION, decision.name, "preview"))
		self.assertEqual(
			(preview["action"], preview["voucher"]["invoice"], "references" in preview["voucher"]),
			("bank.invoice_payment", sale, False),
		)


RESTRICTED = "automatisierungsbote-restricted@example.com"
ACCESS_SAVEPOINT = "acting_user_access"


def restricted_user() -> str:
	"""An acting user with the roles of the job that a User Permission restricts to another company."""
	make_user(RESTRICTED, ["Accounts User", "Automatisierungsbote"])
	if not frappe.db.exists("User Permission", {"user": RESTRICTED, "allow": "Company"}):
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": RESTRICTED,
				"allow": "Company",
				"for_value": helpers.OTHER_COMPANY,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)
	return RESTRICTED


class ActingUserAccessTest(AccountingScenarioTestCase):
	"""An acting user who may not read the accounts of its company fails every case on its way to be booked, so the
	settings refuse it, the health names the company and the settings form says so."""

	def setUp(self):
		super().setUp()
		frappe.db.savepoint(ACCESS_SAVEPOINT)

	def tearDown(self):
		frappe.db.rollback(save_point=ACCESS_SAVEPOINT)
		frappe.clear_cache(user=RESTRICTED)
		super().tearDown()

	def test_the_settings_refuse_an_acting_user_who_cannot_read_the_accounts_of_the_company(self):
		for acting in (restricted_user(), user("acting")):
			with self.subTest(user=acting), self.assertRaises(frappe.ValidationError) as caught:
				frappe.get_doc(SETTINGS, COMPANY).update({"acting_user": acting}).save(
					ignore_permissions=True
				)
			self.assertIn(COMPANY, str(caught.exception))
			self.assertIn("User Permission", str(caught.exception))
		frappe.get_doc(SETTINGS, COMPANY).update({"acting_user": ACTOR}).save(ignore_permissions=True)

	def test_the_health_and_the_settings_form_name_a_company_whose_acting_user_lost_the_accounts(self):
		with as_user(user("manager")):
			self.assertEqual(engine.health(COMPANY)["accounts_unreadable"], [])
			self.assertEqual(automation_company_settings.acting_user_access(COMPANY), "")
		frappe.db.set_value(SETTINGS, COMPANY, "acting_user", restricted_user())
		with as_user(user("manager")):
			self.assertEqual(engine.health(COMPANY)["accounts_unreadable"], [COMPANY])
			self.assertIn(COMPANY, automation_company_settings.acting_user_access(COMPANY))
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			automation_company_settings.acting_user_access(COMPANY)

	def test_erpnext_refuses_the_tax_rule_template_to_such_a_user_and_the_step_names_the_class(self):
		reads = chain_site.SiteReads()
		with acting_as(ACTOR):
			reads.tax_rule_template(COMPANY, SUPPLIER, DAY)
		with acting_as(restricted_user()), self.assertRaises(StepFailed) as caught:
			engine._step(
				"Purchase Invoice:example",
				"follow_up",
				lambda: reads.tax_rule_template(COMPANY, SUPPLIER, DAY),
			)
		self.assertEqual((caught.exception.step, caught.exception.error), ("follow_up", "PermissionError"))
