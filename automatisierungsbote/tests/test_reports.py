"""The reports and the rule sheet on a site: who may open them, that a user restricted to another company sees
nothing and is told nothing, what each report shows of decisions the test pack and the accounting pack make, and the
print format Rule Sheet.

The reports run as the desk runs them, through `frappe.desk.query_report.run`."""

import json
from decimal import Decimal
from unittest import mock

import frappe
from frappe.desk.query_report import run
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days

from automatisierungsbote import decisions, engine, reports, rules
from automatisierungsbote.core.results import Reason
from automatisierungsbote.tests import helpers, pack
from automatisierungsbote.tests.helpers import COMPANY, OTHER_COMPANY, as_user, make_rule, user
from automatisierungsbote.tests.test_accounting_site import COMPANY as BANK_COMPANY
from automatisierungsbote.tests.test_accounting_site import DAY as BANK_DAY
from automatisierungsbote.tests.test_accounting_site import (
	GIRO,
	GIRO_IBAN,
	SAVINGS,
	SAVINGS_IBAN,
	save_settings,
	set_up_the_company,
	transaction,
)
from automatisierungsbote.tests.test_automation_decision import make_note, proposal

setUpModule, tearDownModule = helpers.site_guard()

DECISION = "Automation Decision"
RULE = "Automation Rule"
REPORTS = ("Automatic Postings by Month", "Open Money in Transit", "Shadow Comparison", "Rule Register")
RESTRICTED = "automatisierungsbote-restricted@example.com"


def restricted_user() -> str:
	"""An accounts manager whom a User Permission restricts to the second company."""
	helpers.make_user(RESTRICTED, ["Accounts Manager"])
	if not frappe.db.exists("User Permission", {"user": RESTRICTED, "allow": "Company"}):
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": RESTRICTED,
				"allow": "Company",
				"for_value": OTHER_COMPANY,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)
	return RESTRICTED


def released(key: str, **changes):
	"""A rule of the test pack that the manager makes and releases. Frappe keeps no Version log in its tests unless
	asked, and the release is part of that log, so the submit asks for it as the desk does."""
	rule = make_rule(key, **changes)
	with as_user(user("manager")):
		rule = frappe.get_doc(RULE, rule.name)
		rule.docstatus = 1
		rule.save(ignore_version=False)
	return frappe.get_doc(RULE, rule.name)


def report(name: str, **filters) -> dict:
	return run(name, filters=json.dumps(filters, default=str))


def rows_of(result: dict) -> list[dict]:
	return [row for row in result["result"] if isinstance(row, dict)]


class ReportTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		restricted_user()

	def setUp(self):
		context = helpers.test_pack()
		context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)

	def confirmed_and_undone(self):
		"""A released rule of the test pack in the mode Proposal, and a decision about a note that a manager confirmed
		and then undid."""
		rule = released(f"test.rep{frappe.generate_hash(length=8).lower()}")
		with as_user(user("manager")):
			rules.change_mode(rule.name, "Proposal", "For the report")
		rule = frappe.get_doc(RULE, rule.name)
		name = decisions.record(proposal(make_note(), rule), company=COMPANY)
		with as_user(user("manager")):
			decisions.confirm(name)
			decisions.undo(name, "Wrong note")
		return rule, name


class AccessTest(ReportTestCase):
	def test_a_user_restricted_to_another_company_gets_nothing_and_no_hint(self):
		self.confirmed_and_undone()
		for name in REPORTS:
			with self.subTest(report=name), as_user(RESTRICTED):
				result = report(name, company=COMPANY)
				self.assertEqual(result["result"], [])
				self.assertFalse(result.get("message"))
		with as_user(user("accounts_manager")):
			self.assertTrue(rows_of(report("Automatic Postings by Month", company=COMPANY)))
			self.assertTrue(rows_of(report("Rule Register", company=COMPANY)))

	def test_a_company_that_does_not_exist_or_is_not_given_shows_nothing(self):
		with as_user(user("accounts_manager")):
			for name in REPORTS:
				with self.subTest(report=name):
					self.assertEqual(report(name, company="No Such Company")["result"], [])
					self.assertEqual(report(name)["result"], [])

	def test_only_the_roles_that_report_on_decisions_and_rules_open_the_reports(self):
		for key in ("accounts_user", "engine", "plain"):
			for name in REPORTS:
				with (
					self.subTest(user=key, report=name),
					as_user(user(key)),
					self.assertRaises(frappe.PermissionError),
				):
					report(name, company=COMPANY)
		for key in ("manager", "accounts_manager", "auditor", "system_manager"):
			with self.subTest(user=key), as_user(user(key)):
				report("Rule Register", company=COMPANY)


class AutomaticPostingsTest(ReportTestCase):
	def test_the_month_counts_the_confirmed_and_undone_decision(self):
		rule, name = self.confirmed_and_undone()
		with as_user(user("auditor")):
			rows = rows_of(report("Automatic Postings by Month", company=COMPANY))
		(row,) = [row for row in rows if row.get("rule_key") == rule.rule_key]
		self.assertEqual(
			(row["decisions"], row["confirmed"], row["undone"], row["automatic"], row["rule_version"]),
			(1, 1, 1, 0, 1),
		)
		self.assertEqual(
			row["month"],
			frappe.utils.getdate(frappe.db.get_value(DECISION, name, "creation")).strftime("%Y-%m"),
		)
		self.assertIn("Total", [row.get("rule_key") for row in rows])

	def test_the_list_of_postings_names_the_voucher_who_and_the_undo(self):
		rule, name = self.confirmed_and_undone()
		with as_user(user("accounts_manager")):
			result = report("Automatic Postings by Month", company=COMPANY, postings=1)
		(row,) = [row for row in rows_of(result) if row.get("decision") == name]
		stored = frappe.get_doc(DECISION, name)
		self.assertEqual(
			(row["voucher_type"], row["voucher"], row["subject_type"], row["subject"]),
			("ToDo", stored.result_document, "Note", stored.subject),
		)
		self.assertEqual(
			(row["execution"], row["executed_by"], row["undone"], row["undo_reason"]),
			("Confirmed", user("manager"), 1, "Wrong note"),
		)
		self.assertEqual((row["rule_key"], row["content_hash"]), (rule.rule_key, rule.content_hash[:12]))
		self.assertEqual(result["columns"][0]["fieldname"], "posting_date")

	def test_in_german_the_labels_and_words_are_german(self):
		self.confirmed_and_undone()
		with as_user(user("accounts_manager")):
			frappe.local.lang = "de"
			try:
				result = report("Automatic Postings by Month", company=COMPANY)
			finally:
				frappe.local.lang = "en"
		labels = [column["label"] for column in result["columns"]]
		self.assertIn("Automatisch ausgeführt", labels)
		self.assertIn("Summe", [row.get("rule_key") for row in rows_of(result)])

	def test_a_report_beyond_its_bound_says_that_it_is_cut(self):
		self.confirmed_and_undone()
		with mock.patch.object(reports, "LIMIT", 0), as_user(user("accounts_manager")):
			result = report("Automatic Postings by Month", company=COMPANY)
		self.assertIn("0", result["message"])
		self.assertEqual(result["result"][0]["rule_key"], result["message"])


class ShadowComparisonTest(ReportTestCase):
	def test_a_disagreeing_shadow_decision_by_its_basis_and_in_the_list(self):
		rule = released(f"test.sha{frappe.generate_hash(length=8).lower()}")
		note = make_note()
		name = decisions.record(proposal(note, rule), company=COMPANY)
		decisions.record_shadow_comparison(
			name, False, basis=Reason("other_title"), compared_with={"doctype": "Note", "name": note}
		)
		with as_user(user("accounts_manager")):
			rows = rows_of(report("Shadow Comparison", company=COMPANY))
			listed = rows_of(report("Shadow Comparison", company=COMPANY, disagreements=1))
		mine = [row for row in rows if row.get("rule_key") == rule.rule_key]
		self.assertEqual(
			(mine[0]["shadow"], mine[0]["agreed"], mine[0]["disagreed"], mine[0]["pending"]), (1, 0, 1, 0)
		)
		self.assertTrue(mine[0]["gate"])
		self.assertEqual((mine[1]["basis"], mine[1]["disagreed"]), ("other_title", 1))
		(row,) = [row for row in listed if row.get("decision") == name]
		self.assertEqual(
			(row["compared_type"], row["compared_document"], row["difference"]), ("Note", note, "other_title")
		)
		self.assertEqual(row["proposed"], f"Proposed: {pack.ACTION}")
		self.assertEqual(row["rule_version"], 1)


class RuleRegisterTest(ReportTestCase):
	def test_each_version_with_its_release_its_suspension_and_its_decisions(self):
		rule, _name = self.confirmed_and_undone()
		with as_user(user("manager")):
			rules.change_state(rule.name, "suspend", "Checking the register")
		with as_user(user("auditor")):
			rows = rows_of(report("Rule Register", company=COMPANY))
		(row,) = [row for row in rows if row.get("rule") == rule.name]
		self.assertEqual(
			(row["state"], row["mode"], row["released_by"], row["created_by"]),
			("Suspended", "Proposal", user("manager"), user("manager")),
		)
		self.assertEqual((row["ended"], row["ended_reason"]), ("Suspended", "Checking the register"))
		self.assertEqual(row["decisions"], 1)
		self.assertEqual(row["content_hash"], rule.content_hash)


class RuleSheetTest(ReportTestCase):
	def test_the_sheet_for_whoever_may_read_the_rule(self):
		rule, _name = self.confirmed_and_undone()
		with as_user(user("accounts_user")):
			sheet = reports.rule_sheet(rule.name)
		self.assertEqual(
			(sheet["key"], sheet["version"], sheet["hash"]), (rule.rule_key, 1, rule.content_hash)
		)
		self.assertEqual(sheet["conditions"][0]["title"], "Group 1")
		self.assertIn("Released", [item["what"] for item in sheet["history"]])
		self.assertIn("Mode changed from Shadow to Proposal", [item["what"] for item in sheet["history"]])
		self.assertEqual([item["version"] for item in sheet["versions"]], [1])
		for key in ("plain",):
			with self.subTest(user=key), as_user(user(key)), self.assertRaises(frappe.PermissionError):
				reports.rule_sheet(rule.name)
		with as_user(RESTRICTED), self.assertRaises(frappe.PermissionError):
			reports.rule_sheet(rule.name)

	def test_the_print_format_lays_out_the_sheet_escaped(self):
		rule = released(
			f"test.pri{frappe.generate_hash(length=8).lower()}", title="Notes <b>about</b> invoices"
		)
		title = frappe.db.get_value(RULE, rule.name, "title")
		with as_user(user("accounts_manager")):
			html = frappe.get_print(RULE, rule.name, "Rule Sheet", no_letterhead=1)
		self.assertIn(rule.rule_key, html)
		self.assertIn(f"<h1>Rule Sheet: {frappe.utils.escape_html(title)}</h1>", html)
		self.assertIn("Title of the Note starts with “Invoice”", html)
		self.assertIn("Group 1", html)
		self.assertIn(rule.content_hash, html)


class OpenMoneyInTransitTest(IntegrationTestCase):
	"""Two legs of a transfer between the giro and the savings account of the accounting pack's test company, each
	proposed by a transfer rule and confirmed by the manager."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()
		set_up_the_company()
		save_settings()
		if not frappe.db.exists("Automation Company Settings", BANK_COMPANY):
			frappe.get_doc(
				{
					"doctype": "Automation Company Settings",
					"company": BANK_COMPANY,
					"evaluation_enabled": 1,
					"evaluate_from": add_days(BANK_DAY, -30),
					"automatic_allowed": 0,
					"acting_user": "automatisierungsbote-actor@example.com",
				}
			).insert(ignore_permissions=True)

	def setUp(self):
		patcher = mock.patch("frappe.enqueue")
		patcher.start()
		self.addCleanup(patcher.stop)

	def posted(self, name: str) -> str:
		decision = engine.evaluate("Bank Transaction", name, 1)
		with as_user(user("manager")):
			decisions.confirm(decision)
		return decision

	def test_a_leg_is_open_until_its_other_leg_is_posted(self):
		token = frappe.generate_hash(length=8).upper()
		rule = make_rule(
			f"bank.transit_{token.lower()}",
			release=True,
			company=BANK_COMPANY,
			title="Transfers between own accounts",
			rule_trigger="bank.transaction_submitted",
			action="bank.transfer_leg",
			parameters="",
			conditions=[
				{
					"condition_group": 1,
					"fact": "counterparty_is_own_account",
					"operator": "equals",
					"value": "yes",
				},
				{"condition_group": 1, "fact": "description", "operator": "contains", "value": token},
			],
		)
		with as_user(user("manager")):
			rules.change_mode(rule.name, "Proposal", "For the report")
		first_day, second_day = add_days(BANK_DAY, -20), add_days(BANK_DAY, -18)
		first = transaction(
			GIRO, first_day, withdrawal=1234.56, bank_party_iban=SAVINGS_IBAN, description=f"Transfer {token}"
		)
		second = transaction(
			SAVINGS, second_day, deposit=1234.56, bank_party_iban=GIRO_IBAN, description=f"Transfer {token}"
		)
		leg = self.posted(first)
		self.assertTrue(frappe.db.get_value(DECISION, leg, "executed"))

		def shown(day):
			with as_user(user("accounts_manager")):
				return rows_of(report("Open Money in Transit", company=BANK_COMPANY, key_date=day))

		rows = shown(add_days(first_day, 1))
		(open_leg,) = [row for row in rows if row.get("bank_transaction") == first]
		self.assertEqual(
			(
				open_leg["decision"],
				Decimal(str(open_leg["amount"])),
				open_leg["days_open"],
				open_leg["bank_account"],
			),
			(leg, Decimal("1234.56"), 1, GIRO),
		)
		self.assertEqual(open_leg["direction"], "Withdrawal")
		self.posted(second)
		rows = shown(second_day)
		self.assertEqual([row for row in rows if row.get("bank_transaction") in (first, second)], [])
		summary = {
			(row["line"], row["currency"]): Decimal(str(row["amount"]))
			for row in rows
			if row.get("date") and str(row["date"]) == str(second_day) and not row.get("bank_transaction")
		}
		listed = sum((Decimal(str(row["amount"])) for row in rows if row.get("bank_transaction")), Decimal(0))
		self.assertEqual(summary[("Open legs", "EUR")], listed)
		self.assertEqual(
			summary[("Difference", "EUR")],
			summary[("Balance in the general ledger", "EUR")]
			- summary[("Open legs", "EUR")]
			- summary[("Posted by hand or by something else", "EUR")],
		)

	def test_without_a_transit_account_the_report_says_so(self):
		with (
			mock.patch("automatisierungsbote.packs.accounting.site.load_settings", return_value=None),
			as_user(user("accounts_manager")),
		):
			result = report("Open Money in Transit", company=BANK_COMPANY)
		self.assertEqual(result["result"], [])
		self.assertIn(BANK_COMPANY, result["message"])
