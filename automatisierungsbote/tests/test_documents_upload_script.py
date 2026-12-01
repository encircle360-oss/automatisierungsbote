"""The script of the action Upload Documents on the list of Purchase Invoices: it is loaded through the hooks, it sends
the files in one request to the method that stores them as one bundle, and it writes no markup from a value."""

import re
from pathlib import Path
from unittest import TestCase

from automatisierungsbote import hooks
from automatisierungsbote.packs.documents import intake

APP = Path(__file__).resolve().parents[1]
SCRIPT = APP / hooks.doctype_list_js["Purchase Invoice"]
UPLOAD = APP / "documents_upload.py"


class UploadScriptTest(TestCase):
	def setUp(self):
		self.source = SCRIPT.read_text(encoding="utf-8")

	def test_the_action_is_named_by_a_translated_label(self):
		self.assertIn('add_inner_button(__("Upload Documents")', self.source)

	def test_it_extends_the_settings_of_the_list_instead_of_replacing_them(self):
		self.assertIn('frappe.listview_settings["Purchase Invoice"] ||', self.source)
		self.assertIn("const previous = settings.onload;", self.source)
		self.assertIn("previous.call(this, listview)", self.source)

	def test_the_files_go_to_the_method_that_stores_a_bundle_in_one_request(self):
		method = re.search(r'METHOD = "([^"]+)"', self.source).group(1)
		module, function = method.rsplit(".", 1)
		self.assertEqual(module, "automatisierungsbote.documents_upload")
		self.assertIn(f"def {function}(", UPLOAD.read_text(encoding="utf-8"))
		self.assertEqual(len(re.findall(r"fetch\(", self.source)), 1)
		self.assertIn('body.append("files", file, file.name)', self.source)
		self.assertIn('"X-Frappe-CSRF-Token": frappe.csrf_token', self.source)

	def test_it_writes_no_markup_from_a_value(self):
		self.assertNotIn("innerHTML", self.source)
		self.assertNotIn("eval(", self.source)
		self.assertIn("frappe.utils.escape_html(", self.source)

	def test_the_method_is_whitelisted_for_post_and_takes_what_the_script_sends(self):
		source = UPLOAD.read_text(encoding="utf-8")
		self.assertIn('@frappe.whitelist(methods=["POST"])', source)
		self.assertIn('body.append("company", company)', self.source)
		self.assertIn('request.files.getlist("files")', source)
		self.assertIn("insert(ignore_permissions=True)", source)
		self.assertIn('"is_private": 1', source)

	def test_the_files_the_script_takes_are_the_files_the_server_takes(self):
		self.assertEqual(intake.UPLOAD_EXTENSIONS, {"pdf", "xml", "png", "jpg", "jpeg", "webp"})
