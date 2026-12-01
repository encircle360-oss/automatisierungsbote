"""A trigger that computes the company and the date of its documents, as one on a document type without such fields
does: a decision made by hand takes the company from the trigger, and the reports list the decisions about such a
document by the day they were made, because a query cannot read a computed date."""

import frappe
from frappe.utils import add_days, getdate, today

from automatisierungsbote import decisions, engine, reports
from automatisierungsbote.tests import pack
from automatisierungsbote.tests.helpers import COMPANY, OTHER_COMPANY
from automatisierungsbote.tests.test_engine import EngineTestCase, transaction, transaction_rule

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
