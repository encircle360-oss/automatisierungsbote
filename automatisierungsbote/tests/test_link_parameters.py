"""Link parameters on a site, with the action of the test pack that takes a supplier, a list of suppliers, an account
of the rule's company and an active employee of it: the form offers each with its document type and the filters
the dialog applies and reads it with its title; applying the dialog writes the names and names what does not fit;
and saving, releasing and executing refuse a document that does not exist, is disabled or does not fit, with a
sentence that says what is wrong. All names are invented."""

import json
from dataclasses import replace

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote import decisions, engine, rules, site_registry
from automatisierungsbote.records.values import parse_object
from automatisierungsbote.tests import helpers, pack
from automatisierungsbote.tests.helpers import COMPANY, as_user, make_rule, user
from automatisierungsbote.tests.test_accounting_site import COMPANY as CHART_COMPANY
from automatisierungsbote.tests.test_accounting_site import account, employee, leaf, set_up_the_company
from automatisierungsbote.tests.test_automation_decision import make_note, proposal
from automatisierungsbote.tests.test_engine import (
	EngineTestCase,
	codes,
	decisions_about,
	transaction,
	transaction_rule,
)

setUpModule, tearDownModule = helpers.site_guard()

RULE = "Automation Rule"
DECISION = "Automation Decision"
NOT_LISTED = ["Bank", "Cash", "Receivable", "Payable"]


def make_supplier(prefix: str = "Example Linked Supplies") -> str:
	"""An enabled supplier of its own, so that a test may disable it."""
	name = f"{prefix} {frappe.generate_hash(length=6)}"
	frappe.get_doc(
		{"doctype": "Supplier", "supplier_name": name, "supplier_group": leaf("Supplier Group")}
	).insert(ignore_permissions=True)
	return name


def disable(supplier: str) -> None:
	frappe.db.set_value("Supplier", supplier, "disabled", 1)


def new_key() -> str:
	return f"test.l{frappe.generate_hash(length=10)}"


def linked_rule(parameters: dict, *, company: str = COMPANY, release: bool = False, **changes):
	return make_rule(
		new_key(),
		release=release,
		company=company,
		action=pack.LINK_ACTION,
		parameters=json.dumps({"description": "Ask the supplier", **parameters}),
		**changes,
	)


def linked_proposal(note: str, rule):
	"""The proposal the engine would record for a note with the action that takes link parameters."""
	decision = proposal(note, rule)
	return replace(decision, preview=pack.build_linked(decision.facts, json.loads(rule.parameters)))


def in_german(call):
	before = frappe.local.lang
	frappe.local.lang = "de"
	try:
		return call()
	finally:
		frappe.local.lang = before


def refusal(call) -> str:
	"""The message a call is refused with."""
	with IntegrationTestCase().assertRaises(frappe.ValidationError) as raised:
		call()
	return str(raised.exception)


class LinkTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		cls.employee = employee()

	def setUp(self):
		context = site_registry.using(pack.linked_registry())
		context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)


class LinkFormTest(LinkTestCase):
	def test_the_form_offers_each_link_with_its_document_type_and_filters_and_reads_it_with_its_title(self):
		"""The title shows only to a reader who may read the document; the manager of the tests may not read
		employees, the Administrator may."""
		stored = json.dumps({"employee": self.employee, "account": account("Bank fees"), "suppliers": []})
		with as_user(user("manager")):
			form = rules.parameter_form(pack.LINK_ACTION, stored, CHART_COMPANY)
		by_key = {item["key"]: item for item in form["parameters"]}
		self.assertEqual(
			[(item["key"], item["type"], item["document_type"]) for item in form["parameters"]],
			[
				("supplier", "link", "Supplier"),
				("suppliers", "links", "Supplier"),
				("account", "link", "Account"),
				("employee", "link", "Employee"),
			],
		)
		self.assertEqual(by_key["supplier"]["filters"], [["Supplier", "disabled", "=", 0]])
		self.assertEqual(
			by_key["account"]["filters"],
			[
				["Account", "disabled", "=", 0],
				["Account", "company", "=", CHART_COMPANY],
				["Account", "is_group", "=", 0],
				["Account", "account_type", "not in", NOT_LISTED],
			],
		)
		self.assertEqual(
			by_key["employee"]["filters"],
			[["Employee", "company", "=", CHART_COMPANY], ["Employee", "status", "=", "Active"]],
		)
		self.assertEqual(
			form["values"],
			{"supplier": "", "suppliers": [], "account": account("Bank fees"), "employee": self.employee},
		)
		self.assertEqual(
			form["texts"],
			{"supplier": "", "suppliers": "", "account": account("Bank fees"), "employee": self.employee},
		)
		title = frappe.db.get_value("Employee", self.employee, "employee_name")
		self.assertEqual(
			rules.parameter_form(pack.LINK_ACTION, stored, CHART_COMPANY)["texts"]["employee"],
			self.employee if title == self.employee else f"{title} ({self.employee})",
		)
		self.assertEqual(form["other"], '{\n  "suppliers": []\n}')
		json.dumps(form)

	def test_a_link_the_reader_may_not_search_says_which_roles_may(self):
		"""The manager of the tests reads no accounts, suppliers or employees, so the dialog could offer none; it says
		so, with the roles that may read them, and grants nothing."""
		with as_user(user("manager")):
			form = rules.parameter_form(pack.LINK_ACTION, None, CHART_COMPANY)
			german = in_german(lambda: rules.parameter_form(pack.LINK_ACTION, None, CHART_COMPANY))
			self.assertFalse(frappe.has_permission("Account", "read"))
		by_key = {item["key"]: item for item in form["parameters"]}
		self.assertIn("You may not read Account", by_key["account"]["unreadable"])
		self.assertIn("Accounts User", by_key["account"]["unreadable"])
		self.assertIn("Supplier", by_key["suppliers"]["unreadable"])
		self.assertIn("Employee", by_key["employee"]["unreadable"])
		self.assertIn(
			"nicht lesen", {item["key"]: item for item in german["parameters"]}["supplier"]["unreadable"]
		)
		administrator = rules.parameter_form(pack.LINK_ACTION, None, CHART_COMPANY)
		self.assertEqual({item["unreadable"] for item in administrator["parameters"]}, {""})

	def test_without_a_company_the_filters_on_it_find_nothing(self):
		with as_user(user("manager")):
			form = rules.parameter_form(pack.LINK_ACTION, None)
		(employee_parameter,) = [item for item in form["parameters"] if item["key"] == "employee"]
		self.assertEqual(employee_parameter["filters"][0], ["Employee", "company", "=", ""])

	def test_applying_the_dialog_writes_the_names_and_names_what_does_not_fit_in_the_language_of_the_user(
		self,
	):
		supplier, disabled = make_supplier(), make_supplier()
		disable(disabled)
		values = {"supplier": supplier, "suppliers": [supplier, disabled], "account": account("Bank fees")}
		with as_user(user("manager")):
			applied = rules.parameters_from_form(
				pack.LINK_ACTION, json.dumps({**values, "suppliers": [supplier]}), "", CHART_COMPANY
			)
			refused = in_german(
				lambda: rules.parameters_from_form(
					pack.LINK_ACTION,
					json.dumps({**values, "account": account("Giro"), "employee": "HR-EMP-NOBODY"}),
					"",
					CHART_COMPANY,
				)
			)
		self.assertEqual(applied["problems"], [])
		self.assertEqual(
			parse_object(applied["parameters"]),
			{"supplier": supplier, "suppliers": [supplier], "account": account("Bank fees")},
		)
		self.assertNotIn("parameters", refused)
		self.assertEqual(len(refused["problems"]), 3)
		self.assertIn(disabled, refused["problems"][0])
		self.assertIn("deaktiviert", refused["problems"][0])
		self.assertIn(account("Giro"), refused["problems"][1])
		self.assertIn("accounts whose type is not Bank, Cash, Receivable or Payable", refused["problems"][1])
		self.assertIn("HR-EMP-NOBODY", refused["problems"][2])
		self.assertIn("gibt es nicht", refused["problems"][2])


class LinkSaveAndReleaseTest(LinkTestCase):
	def test_saving_refuses_a_document_that_does_not_exist_is_disabled_or_does_not_fit(self):
		supplier, disabled = make_supplier(), make_supplier()
		disable(disabled)
		for parameters, expected in (
			({"supplier": "Nobody Ltd"}, "Nobody Ltd"),
			({"suppliers": [supplier, disabled]}, disabled),
			({"account": account("Giro")}, account("Giro")),
			({"account": account("Bank fees")}, "accounts of the company of the rule"),
			({"employee": self.employee}, "employees of the company of the rule"),
			({"supplier": 5}, "5"),
		):
			with self.subTest(parameters=parameters):
				self.assertIn(expected, refusal(lambda parameters=parameters: linked_rule(parameters)))
		rule = linked_rule(
			{"supplier": supplier, "account": account("Bank fees"), "employee": self.employee},
			company=CHART_COMPANY,
		)
		self.assertEqual(
			parse_object(rule.parameters),
			{
				"description": "Ask the supplier",
				"supplier": supplier,
				"account": account("Bank fees"),
				"employee": self.employee,
			},
		)
		self.assertEqual(len(rule.content_hash), 64)

	def test_releasing_refuses_a_document_disabled_since_the_draft_was_saved(self):
		supplier = make_supplier()
		rule = linked_rule({"suppliers": [supplier]})
		disable(supplier)
		with as_user(user("manager")):
			draft = frappe.get_doc(RULE, rule.name)
			self.assertIn(supplier, refusal(draft.submit))
		self.assertEqual(frappe.db.get_value(RULE, rule.name, ["docstatus", "state"]), (0, "Draft"))

	def test_a_change_of_state_does_not_ask_the_documents_again(self):
		supplier = make_supplier()
		rule = linked_rule({"supplier": supplier}, release=True)
		disable(supplier)
		with as_user(user("manager")):
			self.assertEqual(rules.change_state(rule.name, "suspend", "For the test"), "Suspended")


class LinkExecutionTest(LinkTestCase):
	def setUp(self):
		super().setUp()
		self.supplier = make_supplier()
		self.rule = linked_rule({"supplier": self.supplier}, release=True)
		with as_user(user("manager")):
			rules.change_mode(self.rule.name, "Proposal", "For the test")
		self.rule = frappe.get_doc(RULE, self.rule.name)
		self.name = decisions.record(linked_proposal(make_note(), self.rule), company=COMPANY)

	def test_the_proposal_reads_the_document_it_names(self):
		with as_user(user("manager")):
			view = decisions.presentation(self.name)
		self.assertIn(self.supplier, json.dumps(view))

	def test_confirm_refuses_a_document_disabled_since_the_release_and_executes_nothing(self):
		disable(self.supplier)
		with as_user(user("manager")):
			message = refusal(lambda: decisions.confirm(self.name))
		self.assertIn(self.supplier, message)
		self.assertEqual(frappe.db.get_value(DECISION, self.name, "executed"), 0)

	def test_change_refuses_own_values_that_name_a_document_that_does_not_exist(self):
		with as_user(user("manager")):
			message = refusal(lambda: decisions.change(self.name, '{"supplier": "Nobody Ltd"}'))
			self.assertIn("Nobody Ltd", message)
			decisions.change(self.name, json.dumps({"suppliers": [self.supplier]}))
		self.assertEqual(frappe.db.get_value(DECISION, self.name, "executed"), 1)


class LinkEngineTest(EngineTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		set_up_the_company()

	def setUp(self):
		super().setUp()
		self.use_registry(pack.linked_registry())

	def test_an_automatic_execution_refuses_a_document_disabled_since_the_release(self):
		self.settings(automatic_allowed=1)
		supplier = make_supplier()
		transaction_rule(
			"Automatic",
			action=pack.LINK_ACTION,
			parameters=json.dumps({"description": "Book the fee", "supplier": supplier}),
		)
		disable(supplier)
		name = transaction()
		record = engine.evaluate("Bank Transaction", name, 1)
		(row,) = decisions_about(name)
		self.assertEqual((row.name, row.outcome, row.executed), (record, "Proposal", 0))
		self.assertEqual(codes(row), ["execution_failed"])
		self.assertIn(supplier, json.loads(row.reasons)[0]["detail"])
		self.assertIsNone(row.result_document)
