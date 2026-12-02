"""The role Automatisierungsbote Reviewer on a site, for a user who has no other role of the app: it reads the
decisions, rules, settings and reports, works through the proposals (confirm, change, reject), undoes an executed
decision, evaluates a document again and saves a draft of a rule from a decision, which only a manager releases; it
writes, releases, retires and changes the mode of no rule, changes no settings and runs no sweep, and each refusal
of the app names the role that is needed."""

from contextlib import contextmanager

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote import decisions, engine, rules
from automatisierungsbote.core.lifecycle import MANAGER, REVIEWER
from automatisierungsbote.tests import helpers, pack
from automatisierungsbote.tests.helpers import COMPANY, as_user, user
from automatisierungsbote.tests.test_automation_decision import make_note, nothing, proposal, released_rule
from automatisierungsbote.tests.test_reports import REPORTS, report

setUpModule, tearDownModule = helpers.site_guard()

DECISION, RULE = "Automation Decision", "Automation Rule"
SETTINGS = "Automation Company Settings"


class ReviewerTest(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def setUp(self):
		context = helpers.test_pack()
		context.__enter__()
		self.addCleanup(context.__exit__, None, None, None)
		self.rule = released_rule("Proposal")

	def open_proposal(self) -> str:
		return decisions.record(proposal(make_note(), self.rule), company=COMPANY)

	@contextmanager
	def refused(self, role: str):
		"""A refusal of the app for a missing role, with a sentence that names the role needed."""
		with self.assertRaises(frappe.PermissionError) as caught:
			yield
		self.assertIn(role, str(caught.exception))

	def test_the_reviewer_has_only_its_own_role_of_the_app(self):
		roles = frappe.get_roles(user("reviewer"))
		self.assertIn(REVIEWER, roles)
		self.assertNotIn(MANAGER, roles)
		self.assertEqual(frappe.db.get_value("Role", REVIEWER, "desk_access"), 1)

	def test_confirms_and_undoes_a_proposal(self):
		name = self.open_proposal()
		with as_user(user("reviewer")):
			decisions.confirm(name)
			decisions.undo(name, "Booked twice")
		stored = frappe.get_doc(DECISION, name)
		self.assertEqual(
			(stored.executed, stored.review, stored.reviewed_by, stored.undone_by),
			(1, "Confirmed", user("reviewer"), user("reviewer")),
		)
		self.assertEqual(frappe.db.get_value("ToDo", stored.result_document, "status"), "Cancelled")

	def test_changes_and_rejects_a_proposal(self):
		changed, rejected = self.open_proposal(), self.open_proposal()
		with as_user(user("reviewer")):
			decisions.change(changed, '{"priority": "High"}')
			decisions.reject(rejected, "Not an invoice")
		self.assertEqual(frappe.db.get_value(DECISION, changed, ["executed", "review"]), (1, "Changed"))
		self.assertEqual(frappe.db.get_value(DECISION, rejected, "review"), "Rejected")

	def test_reads_the_decision_and_the_queue(self):
		name = self.open_proposal()
		with as_user(user("reviewer")):
			self.assertTrue(frappe.has_permission(DECISION, "read", doc=name))
			self.assertTrue(decisions.verify(name)["valid"])
			self.assertEqual(decisions.presentation(name)["status"]["label"], "Open Proposal")
			self.assertGreaterEqual(decisions.open_proposal_count()["value"], 1)

	def test_saves_a_draft_from_a_decision_that_only_a_manager_releases(self):
		name = decisions.record(nothing(make_note()), company=COMPANY)
		with as_user(user("reviewer")):
			draft = decisions.rule_draft(name)
			rule = frappe.get_doc(
				{
					"doctype": RULE,
					**draft["fields"],
					"title": "Notes of the reviewer",
					"action": pack.ACTION,
					"parameters": '{"description": "Check the note", "priority": "Low"}',
					"conditions": [
						{"condition_group": 1, "fact": pack.TITLE, "operator": "starts with", "value": "Note"}
					],
				}
			).insert()
			self.assertEqual((rule.state, rule.mode, rule.docstatus), ("Draft", "Shadow", 0))
			rule.title = "Changed by the reviewer"
			with self.assertRaises(frappe.PermissionError):
				rule.save()
			with self.assertRaises(frappe.PermissionError):
				frappe.get_doc(RULE, rule.name).submit()
			with self.refused(MANAGER):
				rules.change_mode(rule.name, "Proposal", "Ready")
			with self.refused(MANAGER):
				rules.change_state(rule.name, "discard", "")
		self.assertEqual(frappe.db.get_value(RULE, rule.name, ["state", "docstatus"]), ("Draft", 0))
		with as_user(user("manager")):
			frappe.get_doc(RULE, rule.name).submit()
		self.assertEqual(frappe.db.get_value(RULE, rule.name, "state"), "Released")

	def test_changes_no_released_rule(self):
		with as_user(user("reviewer")):
			self.assertTrue(frappe.has_permission(RULE, "read", doc=self.rule.name))
			for ptype in ("write", "submit", "delete", "cancel", "amend"):
				with self.subTest(ptype=ptype):
					self.assertFalse(frappe.has_permission(RULE, ptype, doc=self.rule.name))
			with self.refused(MANAGER):
				rules.change_state(self.rule.name, "suspend", "A reason")
			with self.refused(MANAGER):
				rules.change_mode(self.rule.name, "Off", "A reason")
			with self.refused(MANAGER):
				rules.amend(self.rule.name)
		self.assertEqual(
			frappe.db.get_value(RULE, self.rule.name, ["state", "mode"]), ("Released", "Proposal")
		)

	def test_reads_and_changes_no_settings(self):
		with as_user(user("reviewer")):
			for doctype in (SETTINGS, "Bank Posting Settings"):
				with self.subTest(doctype=doctype):
					self.assertTrue(frappe.has_permission(doctype, "read"))
					for ptype in ("write", "create", "delete"):
						self.assertFalse(frappe.has_permission(doctype, ptype))
			settings = frappe.get_doc(SETTINGS, COMPANY)
			settings.automatic_allowed = 1
			with self.assertRaises(frappe.PermissionError):
				settings.save()

	def test_runs_no_sweep_and_reads_no_health(self):
		with as_user(user("reviewer")):
			with self.refused(MANAGER):
				engine.run_sweep(COMPANY)
			with self.refused(MANAGER):
				engine.health(COMPANY)

	def test_opens_the_reports(self):
		with as_user(user("reviewer")):
			for name in REPORTS:
				with self.subTest(report=name):
					report(name, company=COMPANY)

	def test_without_the_role_a_person_is_told_which_roles_handle_proposals(self):
		name = self.open_proposal()
		with as_user(user("accounts_user")):
			with self.refused(REVIEWER):
				decisions.confirm(name)
			with self.refused(REVIEWER):
				engine.reevaluate("Note", frappe.db.get_value(DECISION, name, "subject"))
		self.assertEqual(frappe.db.get_value(DECISION, name, "executed"), 0)
