"""The facts of a document on a site, and the reads of the chain that need a file: the company and the day, the file
that is read with its text and its pages, the e-invoice of a bundle, and the bytes of a file only for a user who may
read it. Every file here is invented."""

import json

import frappe

from automatisierungsbote.packs.documents import chain_site, intake
from automatisierungsbote.tests import documents_files as invented
from automatisierungsbote.tests.helpers import as_user, user
from automatisierungsbote.tests.test_documents_intake_site import FILE, IntakeTestCase, make_file

TEXT = "Rechnung RE-2026-0042 Beispiel Handel GmbH ueber 119,00 EUR"


class ChainSiteTest(IntakeTestCase):
	def folder_of_the_company(self) -> str:
		return self.folder(f"{intake.INTAKE}/{self.company}")

	def test_the_facts_of_a_document_in_the_folder_of_its_company(self):
		name = make_file("rechnung.pdf", self.folder_of_the_company(), invented.pdf([TEXT]))
		found = chain_site.provide(frappe.get_doc(FILE, name))
		self.assertEqual(found["document_company"], self.company)
		self.assertEqual((found["document_file"], found["document_text"]), (name, TEXT))
		self.assertEqual((found["page_total"], found["page_count"]), (1, 1))
		self.assertIn(self.company, found["company_master_data"])
		self.assertEqual(found["document_received"], frappe.get_doc(FILE, name).creation.date())

	def test_a_bundle_of_an_xml_alone_has_no_file_to_read(self):
		name = make_file("rechnung.xml", self.folder_of_the_company(), invented.cii())
		found = chain_site.provide(frappe.get_doc(FILE, name))
		self.assertEqual(
			(found["document_file"], found["document_text"], found["page_count"]), (None, None, None)
		)

	def test_the_e_invoice_of_a_bundle_is_the_structure_of_its_first_file_that_carries_one(self):
		name = make_file("rechnung.xml", self.folder_of_the_company(), invented.cii())
		listed = json.dumps(
			[{"file": name, "name": "rechnung.xml", "role": intake.DATA, "hash": "x", "reason": ""}]
		)
		found = chain_site.SiteReads().einvoice(listed)
		self.assertTrue(found["document"]["number"])
		plain = make_file("plain.pdf", self.folder_of_the_company(), invented.pdf([TEXT]))
		listed = json.dumps(
			[{"file": plain, "name": "plain.pdf", "role": intake.DOCUMENT, "hash": "x", "reason": ""}]
		)
		self.assertIsNone(chain_site.SiteReads().einvoice(listed))
		self.assertIsNone(chain_site.SiteReads().einvoice("not json"))
		self.assertIsNone(chain_site.SiteReads().einvoice("{}"))

	def test_the_bytes_of_a_file_are_read_only_for_a_user_who_may_read_it(self):
		name = make_file("rechnung.pdf", self.folder_of_the_company(), invented.pdf([TEXT]))
		self.assertTrue(chain_site.file_bytes(name).startswith(b"%PDF"))
		with as_user(user("plain")), self.assertRaises(frappe.PermissionError):
			chain_site.file_bytes(name)
