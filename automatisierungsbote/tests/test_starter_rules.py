"""Loading the starter rules of the accounting pack into a company on a site: only the manager may, every rule
arrives as a draft in the mode Shadow and is never released, a key that exists is left as it is, a second load
changes nothing, and a rule whose settings are missing is not loaded but named with the setting it needs.

It uses the invented company of the accounting pack's own site tests, whose settings have no pattern of purchase
invoice numbers and no payees for social security or net wages."""

import json

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote.automatisierungsbote.doctype.bank_posting_settings.bank_posting_settings import (
	load_starter_rules,
)
from automatisierungsbote.packs.accounting import starter
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, user
from automatisierungsbote.tests.test_accounting_site import COMPANY, save_settings, set_up_the_company

RULE = "Automation Rule"
LOADED = (
	"transfer",
	"service_transfer",
	"service_transfer_bank",
	"sales_invoice",
	"fee",
	"interest",
	"wage_tax",
)


def key(case: str) -> str:
	return f"bank.{case}.ext"


class StarterRulesTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		save_settings()

	def setUp(self):
		for name in frappe.get_all(
			RULE, filters={"rule_key": ["like", "bank.%.ext"], "docstatus": 0}, pluck="name"
		):
			frappe.delete_doc(RULE, name, force=True, ignore_permissions=True)

	def load(self) -> dict:
		with as_user(user("manager")):
			return load_starter_rules(COMPANY)

	def test_the_rules_the_settings_allow_arrive_as_drafts_in_shadow(self):
		result = self.load()
		self.assertEqual(result["loaded"], [key(case) for case in LOADED])
		self.assertEqual(result["existing"], [])
		for case in LOADED:
			with self.subTest(case=case):
				rule = frappe.get_doc(RULE, f"{key(case)}-v1")
				self.assertEqual(
					(rule.docstatus, rule.state, rule.mode, rule.company, rule.version),
					(0, "Draft", "Shadow", COMPANY, 1),
				)
				self.assertEqual(
					(rule.rule_trigger, rule.title), ("bank.transaction_submitted", starter.TITLES[case])
				)
				parameters = json.loads(rule.parameters)
				self.assertEqual(parameters["remark"], starter.REMARKS[case])
				self.assertTrue(rule.conditions)
				self.assertEqual(rule.owner, user("manager"))

	def test_a_rule_whose_settings_are_missing_is_named_with_the_setting(self):
		missing = {item["key"]: item for item in self.load()["missing"]}
		self.assertEqual(
			sorted(missing),
			sorted(key(case) for case in ("purchase_invoice", "social_security", "net_wages")),
		)
		self.assertEqual(missing[key("purchase_invoice")]["settings"], "Pattern of Purchase Invoice Numbers")
		self.assertEqual(
			missing[key("social_security")]["settings"], "Liability Accounts and Payees (social_security)"
		)
		self.assertEqual(missing[key("net_wages")]["title"], "Net wages")
		self.assertFalse(frappe.db.exists(RULE, {"rule_key": key("purchase_invoice")}))

	def test_a_second_load_changes_nothing_and_an_existing_key_is_kept(self):
		with as_user(user("manager")):
			frappe.get_doc(
				helpers.rule_values(
					key("fee"),
					company=COMPANY,
					title="Fees as the bookkeeper set them up",
					rule_trigger="bank.transaction_submitted",
					action="bank.fee",
					parameters="{}",
					conditions=[
						{
							"condition_group": 1,
							"fact": "description",
							"operator": "contains",
							"value": "Entgelt",
						}
					],
				)
			).insert()
		first = self.load()
		self.assertEqual(first["existing"], [key("fee")])
		self.assertEqual(
			frappe.db.get_value(RULE, f"{key('fee')}-v1", "title"), "Fees as the bookkeeper set them up"
		)
		count = frappe.db.count(RULE)
		second = self.load()
		self.assertEqual(
			(second["loaded"], sorted(second["existing"])), ([], sorted(key(case) for case in LOADED))
		)
		self.assertEqual(frappe.db.count(RULE), count)

	def test_nothing_is_released(self):
		self.load()
		self.assertFalse(frappe.db.exists(RULE, {"rule_key": ["like", "bank.%.ext"], "docstatus": 1}))

	def test_only_the_manager_loads(self):
		for role in ("accounts_manager", "system_manager", "acting"):
			with self.subTest(role=role), as_user(user(role)), self.assertRaises(frappe.PermissionError):
				load_starter_rules(COMPANY)
		self.assertFalse(frappe.db.exists(RULE, {"rule_key": ["like", "bank.%.ext"]}))

	def test_a_company_without_bank_posting_settings(self):
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			load_starter_rules(helpers.OTHER_COMPANY)
