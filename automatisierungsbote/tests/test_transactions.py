"""Rolling back to a savepoint of the app when the database has already ended the transaction, as it does on a
deadlock or a conflict of snapshot isolation: the savepoint is gone with it, and the error of rolling back to it must
neither hide the error that ended the transaction nor leave Frappe's side of the transaction behind."""

from unittest import mock

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote.tests.helpers import site_guard
from automatisierungsbote.transactions import rollback_to

setUpModule, tearDownModule = site_guard()


def note(title: str) -> str:
	return frappe.get_doc({"doctype": "ToDo", "description": title}).insert(ignore_permissions=True).name


def ended_by_the_database() -> None:
	"""What a deadlock does: the database rolls back the whole transaction, savepoints included, without Frappe."""
	frappe.db._cursor.execute("rollback")


class RollbackToTest(IntegrationTestCase):
	def test_a_savepoint_that_stands_is_rolled_back_to(self):
		before = note("Before the savepoint of the test")
		frappe.db.savepoint("automatisierungsbote_test")
		after = note("After the savepoint of the test")
		self.assertTrue(rollback_to("automatisierungsbote_test"))
		self.assertTrue(frappe.db.exists("ToDo", before))
		self.assertFalse(frappe.db.exists("ToDo", after))

	def test_a_transaction_the_database_ended_is_rolled_back_on_frappes_side_too(self):
		frappe.db.savepoint("automatisierungsbote_test")
		note("Lost with the transaction")
		called = []
		frappe.db.after_commit.add(lambda: called.append("after commit"))
		ended_by_the_database()
		self.assertFalse(rollback_to("automatisierungsbote_test"))
		self.assertFalse(frappe.db.exists("ToDo", {"description": "Lost with the transaction"}))
		frappe.db.commit()
		self.assertEqual(called, [])
		self.assertTrue(frappe.db.sql("select 1"))

	def test_any_other_error_is_raised(self):
		with (
			mock.patch.object(frappe.db, "rollback", side_effect=frappe.QueryTimeoutError("the test")),
			self.assertRaises(frappe.QueryTimeoutError),
		):
			rollback_to("automatisierungsbote_test")
