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
	optional_starter_rules,
)
from automatisierungsbote.packs.accounting import starter
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import as_user, user
from automatisierungsbote.tests.test_accounting_site import (
	COMPANY,
	account,
	make_account,
	save_settings,
	set_up_the_company,
)

RULE = "Automation Rule"
LOADED = (
	"transfer",
	"service_transfer",
	"service_transfer_bank",
	"sales_invoice",
	"fee",
	"interest",
	"wage_tax",
	"service_fees",
	"direct_debit_return",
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

	def load(self, optional=None) -> dict:
		with as_user(user("manager")):
			return load_starter_rules(COMPANY, optional)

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

	def test_the_fees_of_the_payment_service_name_the_fee_expense_account(self):
		self.load()
		parameters = json.loads(frappe.db.get_value(RULE, f"{key('service_fees')}-v1", "parameters"))
		self.assertEqual(
			{name: parameters[name] for name in ("account", "deposits", "withdrawals", "max_amount")},
			{"account": account("Bank fees"), "deposits": True, "withdrawals": True, "max_amount": 100},
		)
		returns = json.loads(frappe.db.get_value(RULE, f"{key('direct_debit_return')}-v1", "parameters"))
		self.assertEqual(set(returns), {"remark"})


class OptionalStarterRulesTest(IntegrationTestCase):
	"""Money of others passed through the payment service is loaded only when the manager chooses it, with an account
	that fits the parameter; the dialog offers it with its warning and the filters of its account."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		make_account("Money of others", "Current Liabilities", "Liability")
		save_settings()

	def setUp(self):
		for name in frappe.get_all(RULE, filters={"rule_key": ["like", "bank.%.ext"]}, pluck="name"):
			frappe.delete_doc(RULE, name, force=True, ignore_permissions=True)

	def load(self, optional=None) -> dict:
		with as_user(user("manager")):
			return load_starter_rules(COMPANY, optional)

	def test_it_is_not_loaded_unless_chosen(self):
		for optional in (None, "", "{}", {}):
			with self.subTest(optional=optional):
				result = self.load(optional)
				self.assertNotIn(key("third_party_money"), result["loaded"] + result["existing"])
				self.assertFalse(frappe.db.exists(RULE, {"rule_key": key("third_party_money")}))

	def test_chosen_with_its_account_it_arrives_as_a_draft_in_shadow(self):
		chosen = json.dumps({"third_party_money": {"account": account("Money of others")}})
		result = self.load(chosen)
		self.assertIn(key("third_party_money"), result["loaded"])
		rule = frappe.get_doc(RULE, f"{key('third_party_money')}-v1")
		self.assertEqual((rule.docstatus, rule.mode, rule.action), (0, "Shadow", "bank.account_posting"))
		self.assertEqual(json.loads(rule.parameters)["account"], account("Money of others"))
		self.assertEqual(
			sorted((row.condition_group, row.fact, row.value) for row in rule.conditions),
			[
				(1, "direction", "deposit"),
				(1, "service_event_code", "T0006"),
				(2, "direction", "withdrawal"),
				(2, "service_event_code", "T1107"),
			],
		)

	def test_a_choice_without_an_account_or_with_one_that_does_not_fit_is_refused(self):
		for optional in (
			{"third_party_money": {}},
			{"third_party_money": {"account": account("Giro")}},
			{"third_party_money": {"account": "No such account"}},
			{"no_such_rule": {}},
			{"third_party_money": "yes"},
			"[1, 2",
		):
			with self.subTest(optional=optional), self.assertRaises(frappe.ValidationError):
				self.load(json.dumps(optional) if isinstance(optional, dict) else optional)
		self.assertFalse(frappe.db.exists(RULE, {"rule_key": ["like", "bank.%.ext"]}))

	def test_the_dialog_offers_the_rule_with_its_warning_and_the_filters_of_its_account(self):
		with as_user(user("manager")):
			(offered,) = optional_starter_rules(COMPANY)
		self.assertEqual(
			(offered["case"], offered["title"]), ("third_party_money", starter.TITLES["third_party_money"])
		)
		self.assertEqual(offered["warning"], starter.WARNINGS["third_party_money"])
		(asked,) = offered["asks"]
		self.assertEqual((asked["key"], asked["doctype"]), ("account", "Account"))
		self.assertIn(["Account", "company", "=", COMPANY], asked["filters"])
		self.assertIn(["Account", "is_group", "=", 0], asked["filters"])
		with as_user(user("accounts_manager")), self.assertRaises(frappe.PermissionError):
			optional_starter_rules(COMPANY)
