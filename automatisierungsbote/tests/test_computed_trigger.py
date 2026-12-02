"""A trigger that computes the company and the date of its documents, as one on a document type without such fields
does: a decision made by hand takes the company from the trigger, and the reports list the decisions about such a
document by the day they were made, because a query cannot read a computed date."""

import frappe
from frappe.utils import add_days, getdate, today

from automatisierungsbote import decisions, engine, reports
from automatisierungsbote.tests import pack
from automatisierungsbote.tests.helpers import COMPANY, OTHER_COMPANY, site_guard, user
from automatisierungsbote.tests.test_engine import EngineTestCase, transaction, transaction_rule

setUpModule, tearDownModule = site_guard()

DECISION = "Automation Decision"
SHOWN = {
	"candidates": [{"rank": 1, "kind": "bank.fee", "reference": None, "reasons": ["The text names a fee"]}],
	"chosen": 0,
	"preview_digest": "f" * 64,
}


def missed(company, start):
	return frappe.qb.from_(frappe.qb.DocType("Bank Transaction"))


def make_todo() -> str:
	return (
		frappe.get_doc({"doctype": "ToDo", "description": "Posted by hand"})
		.insert(ignore_permissions=True)
		.name
	)


class ComputedTriggerTest(EngineTestCase):
	def test_a_decision_by_hand_takes_the_company_the_trigger_computes(self):
		self.use_registry(pack.engine_registry(company_of=lambda document: OTHER_COMPANY, missed=missed))
		row = transaction()
		name, created = decisions.record_by_hand("Bank Transaction", row, ("ToDo", make_todo()), SHOWN)
		self.assertTrue(created)
		self.assertEqual(frappe.db.get_value(DECISION, name, "company"), OTHER_COMPANY)

	def test_a_decision_by_hand_takes_the_company_field_where_nothing_is_computed(self):
		row = transaction()
		name, _created = decisions.record_by_hand("Bank Transaction", row, ("ToDo", make_todo()), SHOWN)
		self.assertEqual(frappe.db.get_value(DECISION, name, "company"), COMPANY)

	def test_decisions_about_documents_with_a_computed_date_are_listed_by_the_day_they_were_made(self):
		self.use_registry(pack.engine_registry(date_of=lambda document: document.date, missed=missed))
		transaction_rule("Shadow")
		record = engine.evaluate("Bank Transaction", transaction())
		self.assertIsNotNone(record)
		self.assertNotIn("Bank Transaction", reports._dated_types())
		listed, cut = reports._decisions(
			COMPANY, getdate(add_days(today(), -1)), getdate(add_days(today(), 1))
		)
		self.assertFalse(cut)
		self.assertEqual(
			[(row.name, row["document_date"]) for row in listed if row.name == record],
			[(record, getdate(today()))],
		)

	def test_a_document_type_with_a_date_field_is_dated_by_it(self):
		self.assertEqual(reports._dated_types().get("Bank Transaction"), "date")


class RoutingTest(EngineTestCase):
	"""A document whose facts say it belongs to another company is decided there, with that company's rules, and only
	there; where that company cannot evaluate it, the first evaluation stands."""

	def registry(self, target):
		return pack.engine_registry(
			company_of=lambda document: document.flags.get("rerouted_to") or document.company,
			missed=missed,
			reroute=lambda facts: target,
		)

	def other_settings(self, enabled: int = 1) -> None:
		"""The settings of the other company as the test needs them, whether an earlier test left some or not."""
		if frappe.db.exists("Automation Company Settings", OTHER_COMPANY):
			self.settings(OTHER_COMPANY, evaluation_enabled=enabled, evaluate_from="2020-01-01")
			return
		frappe.get_doc(
			{
				"doctype": "Automation Company Settings",
				"company": OTHER_COMPANY,
				"evaluation_enabled": enabled,
				"evaluate_from": "2020-01-01",
				"acting_user": user("acting"),
			}
		).insert(ignore_permissions=True)

	def decisions_of(self, name):
		return frappe.get_all(
			DECISION,
			{"subject_type": "Bank Transaction", "subject": name},
			["company", "outcome", "generation"],
		)

	def test_the_document_is_decided_in_the_company_the_facts_name_and_not_in_the_one_it_started_in(self):
		self.use_registry(self.registry(OTHER_COMPANY))
		self.other_settings()
		transaction_rule("Shadow", company=OTHER_COMPANY)
		name = transaction()
		engine.evaluate("Bank Transaction", name)
		self.assertEqual([row.company for row in self.decisions_of(name)], [OTHER_COMPANY])

	def test_where_the_other_company_has_no_valid_scope_the_first_evaluation_stands(self):
		self.use_registry(self.registry(OTHER_COMPANY))
		self.other_settings(enabled=0)
		transaction_rule("Shadow")
		name = transaction()
		engine.evaluate("Bank Transaction", name)
		self.assertEqual([row.company for row in self.decisions_of(name)], [COMPANY])

	def test_a_document_that_is_routed_to_the_company_it_is_in_stays_and_a_failing_trigger_says_nothing(self):
		transaction_rule("Shadow")
		for reroute in (lambda facts: COMPANY, lambda facts: None, lambda facts: 1 / 0):
			self.use_registry(
				pack.engine_registry(
					company_of=lambda document: document.flags.get("rerouted_to") or document.company,
					missed=missed,
					reroute=reroute,
				)
			)
			name = transaction()
			engine.evaluate("Bank Transaction", name)
			self.assertEqual([row.company for row in self.decisions_of(name)], [COMPANY])

	def test_the_sweep_of_a_company_takes_only_the_documents_whose_company_it_is(self):
		self.use_registry(pack.engine_registry(company_of=lambda document: OTHER_COMPANY, missed=missed))
		transaction_rule("Shadow")
		with self.scheduled():
			name = transaction()
		with self.scheduled() as scheduled:
			engine._sweep_company(engine.site_registry.registry(), COMPANY)
		self.assertNotIn(("Bank Transaction", name, 1), scheduled)
