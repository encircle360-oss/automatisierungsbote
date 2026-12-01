"""The reads of the documents pack from the site: the module changes no record. It never calls what creates, saves,
submits, cancels, deletes or sets a value, because creating or changing a Supplier or Customer that has a VAT ID
can start a confirmation of that VAT ID outside the site."""

import ast
from pathlib import Path
from unittest import TestCase

SITE = Path(__file__).resolve().parents[1] / "packs" / "documents" / "documents_site.py"
WRITES = {
	"insert",
	"save",
	"submit",
	"cancel",
	"delete",
	"delete_doc",
	"new_doc",
	"get_doc",
	"copy_doc",
	"rename_doc",
	"set_value",
	"db_set",
	"db_insert",
	"db_update",
	"sql",
	"commit",
	"bulk_insert",
}


class ReadsOnlyTest(TestCase):
	def test_the_module_calls_nothing_that_writes(self):
		called = set()
		for node in ast.walk(ast.parse(SITE.read_text(encoding="utf-8"))):
			if isinstance(node, ast.Call):
				func = node.func
				called.add(func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", ""))
		self.assertEqual(sorted(called & WRITES), [])
		self.assertTrue({"get_all"} <= called)

	def test_the_module_reads_suppliers_and_purchase_invoices_only(self):
		doctypes = {
			node.value
			for node in ast.walk(ast.parse(SITE.read_text(encoding="utf-8")))
			if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value[:1].isupper()
		}
		self.assertTrue({"Supplier", "Purchase Invoice", "Bank Account"} <= doctypes)
		self.assertFalse(doctypes & {"Customer", "Sales Invoice", "Contact", "Address"})
