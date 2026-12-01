"""The facts of the document a file is: the company and the day, the file that is read, its text layer and pages, and the
master data the model is told of. Without a site: the bytes of the file are passed in. Every name is invented."""

import io
from datetime import date, datetime
from unittest import TestCase

from PIL import Image

from automatisierungsbote.packs.documents import document_facts as df
from automatisierungsbote.packs.documents import intake, pages
from automatisierungsbote.packs.documents.structure_templates import CompanyMasterData, Entity
from automatisierungsbote.tests import documents_files as files

LONG = "Rechnung RE-2026-0042 der Beispiel Handel GmbH ueber 119,00 EUR"
MASTER = CompanyMasterData(Entity("Example Trading GmbH", vat_id="DE999999999"))


def member(file, role, name="x.pdf"):
	return intake.Member(file, name, role, "abc", "")


def png() -> bytes:
	out = io.BytesIO()
	Image.new("RGB", (40, 30), "white").save(out, "PNG")
	return out.getvalue()


class ReadMemberTest(TestCase):
	def test_the_file_that_is_read_is_the_first_document_of_the_bundle(self):
		members = [
			member("A", intake.DATA, "x.xml"),
			member("B", intake.EMBEDDED),
			member("C", intake.DOCUMENT),
		]
		self.assertEqual(df.read_member(members).file, "B")
		self.assertEqual(df.read_member([member("C", intake.DOCUMENT)]).file, "C")

	def test_a_bundle_without_a_document_has_none(self):
		self.assertIsNone(df.read_member([member("A", intake.DATA, "x.xml"), member("O", intake.OTHER)]))
		self.assertIsNone(df.read_member([]))


class DayTest(TestCase):
	def test_a_moment_is_its_day_and_a_date_is_itself_and_anything_else_is_none(self):
		self.assertEqual(df.day_of(datetime(2026, 12, 1, 8, 30)), date(2026, 12, 1))
		self.assertEqual(df.day_of(date(2026, 12, 1)), date(2026, 12, 1))
		self.assertIsNone(df.day_of("2026-12-01"))


class PageFactsTest(TestCase):
	def test_a_pdf_with_a_text_layer_gives_the_text_and_its_pages(self):
		found = df.page_facts(files.pdf([LONG, "Seite zwei"]))
		self.assertEqual(found[df.TEXT_FACT], f"{LONG}\n\nSeite zwei")
		self.assertEqual((found["page_total"], found["page_count"]), (2, 2))

	def test_pages_beyond_the_cap_are_counted_but_not_sent(self):
		found = df.page_facts(files.pdf([LONG] * (pages.PAGE_CAP + 2)))
		self.assertEqual((found["page_total"], found["page_count"]), (pages.PAGE_CAP + 2, pages.PAGE_CAP))

	def test_the_remains_of_a_scan_are_no_text(self):
		found = df.page_facts(files.pdf(["", ""]))
		self.assertIsNone(found[df.TEXT_FACT])
		self.assertEqual((found["page_total"], found["page_count"]), (2, 2))

	def test_an_image_is_one_page_without_text(self):
		self.assertEqual(df.page_facts(png()), {df.TEXT_FACT: None, "page_total": 1, "page_count": 1})

	def test_a_file_that_is_no_document_has_no_page(self):
		self.assertEqual(
			df.page_facts(b"not a document"), {df.TEXT_FACT: None, "page_total": None, "page_count": None}
		)

	def test_a_pdf_that_cannot_be_read_has_no_page(self):
		found = df.page_facts(b"%PDF-1.4 damaged")
		self.assertEqual((found[df.TEXT_FACT], found["page_total"], found["page_count"]), (None, None, None))


class FactsTest(TestCase):
	def test_the_facts_of_a_document_with_a_file_that_is_read(self):
		found = df.facts(
			"Example Trading GmbH",
			datetime(2026, 12, 1, 8, 0),
			[member("FILE-1", intake.DOCUMENT)],
			files.pdf([LONG]),
			MASTER,
		)
		self.assertEqual(found["document_company"], "Example Trading GmbH")
		self.assertEqual(found["document_received"], date(2026, 12, 1))
		self.assertEqual(found[df.FILE_FACT], "FILE-1")
		self.assertEqual((found[df.TEXT_FACT], found["page_count"]), (LONG, 1))
		self.assertIn("Example Trading GmbH", found["company_master_data"])

	def test_a_bundle_without_a_document_or_whose_file_was_not_read_has_no_file_and_no_text(self):
		for members, content in (
			([member("A", intake.DATA, "x.xml")], b"<x/>"),
			([member("F", intake.DOCUMENT)], None),
		):
			with self.subTest(members=members):
				found = df.facts("C", date(2026, 12, 1), members, content, None)
				self.assertEqual(
					(found[df.FILE_FACT], found[df.TEXT_FACT], found["page_count"], found["page_total"]),
					(None, None, None, None),
				)
				self.assertIsNone(found["company_master_data"])

	def test_every_fact_it_gives_is_declared(self):
		found = df.facts("C", date(2026, 12, 1), [member("F", intake.DOCUMENT)], files.pdf([LONG]), MASTER)
		self.assertEqual(set(found), {fact.key for fact in df.FACTS})


class EInvoiceAloneTest(TestCase):
	XML = (member("X", intake.DATA, "rechnung.xml"),)

	def test_a_bundle_of_an_xml_alone_is_an_einvoice_and_nothing_else(self):
		self.assertTrue(df.einvoice_only(self.XML, "RE-1", None))
		self.assertFalse(df.einvoice_only([member("P", intake.DOCUMENT)], "RE-1", LONG))
		self.assertFalse(df.einvoice_only([], None, None))
		self.assertFalse(df.einvoice_only([member("E", intake.EMBEDDED)], "RE-1", LONG))

	def test_a_pdf_that_prints_the_number_of_the_xml_is_its_view_and_one_that_does_not_is_an_attachment(self):
		members = [*self.XML, member("P", intake.DOCUMENT)]
		self.assertFalse(df.einvoice_only(members, "RE-2026-0042", LONG))
		self.assertFalse(df.einvoice_only(members, "re 2026 0042", LONG))
		self.assertTrue(df.einvoice_only(members, "RE-2026-9999", LONG))
		self.assertTrue(df.einvoice_only(members, None, LONG))
		self.assertTrue(df.einvoice_only(members, "RE-2026-0042", None))

	def test_the_number_is_shown_only_where_both_are_given(self):
		self.assertTrue(df.shows("A-1", "invoice a1 of"))
		self.assertFalse(df.shows("", "anything"))
		self.assertFalse(df.shows(None, None))

	def test_the_facts_say_it(self):
		alone = df.facts("C", date(2026, 12, 1), self.XML, None, None, xml_number="RE-1")
		self.assertIs(alone["einvoice_only"], True)
		self.assertIsNone(alone[df.FILE_FACT])
		view = df.facts(
			"C",
			date(2026, 12, 1),
			[*self.XML, member("P", intake.DOCUMENT)],
			files.pdf([LONG]),
			None,
			xml_number="RE-2026-0042",
		)
		self.assertIs(view["einvoice_only"], False)
		other = df.facts(
			"C",
			date(2026, 12, 1),
			[*self.XML, member("P", intake.DOCUMENT)],
			files.pdf([LONG]),
			None,
			xml_number="RE-5",
		)
		self.assertIs(other["einvoice_only"], True)
		self.assertEqual(other[df.FILE_FACT], "P")
		plain = df.facts("C", date(2026, 12, 1), [member("P", intake.DOCUMENT)], files.pdf([LONG]), None)
		self.assertIs(plain["einvoice_only"], False)
