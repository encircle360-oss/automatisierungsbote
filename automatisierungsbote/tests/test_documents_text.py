"""The text layer of a PDF."""

from unittest import TestCase, mock

from automatisierungsbote.packs.documents import text
from automatisierungsbote.tests import documents_files as files

LONG = "Rechnung RE-2026-0042 der Beispiel Handel GmbH ueber 119,00 EUR"


class TestTextLayer(TestCase):
	def test_the_text_of_each_page_in_order(self):
		layer = text.read(files.pdf([LONG, "Seite zwei"]))
		self.assertEqual(layer.reason, "")
		self.assertEqual(layer.pages, (LONG, "Seite zwei"))
		self.assertEqual(layer.text, f"{LONG}\n\nSeite zwei")
		self.assertTrue(layer.has_text)

	def test_a_page_without_text_is_an_empty_page_and_not_in_the_text(self):
		layer = text.read(files.pdf([LONG, "", "Ende"]))
		self.assertEqual(layer.pages, (LONG, "", "Ende"))
		self.assertEqual(layer.text, f"{LONG}\n\nEnde")

	def test_a_scan_has_no_text_layer(self):
		layer = text.read(files.pdf(["", ""]))
		self.assertEqual((layer.pages, layer.reason), (("", ""), ""))
		self.assertEqual(layer.text, "")
		self.assertFalse(layer.has_text)

	def test_a_few_characters_are_no_text_layer(self):
		self.assertFalse(text.read(files.pdf(["12"])).has_text)

	def test_a_file_that_restricts_a_reader_is_read(self):
		layer = text.read(files.restricted(files.pdf([LONG])))
		self.assertEqual(layer.pages, (LONG,))

	def test_a_file_that_needs_a_password_is_not_read(self):
		layer = text.read(files.locked(files.pdf([LONG]), "secret"))
		self.assertEqual((layer.pages, layer.reason), ((), text.ENCRYPTED_PDF))

	def test_what_is_no_pdf_has_no_pages(self):
		self.assertEqual(text.read(b"<xml/>"), ((), text.NOT_A_PDF))
		self.assertEqual(text.read(b""), ((), text.NOT_A_PDF))

	def test_a_damaged_pdf_has_no_pages(self):
		self.assertEqual(text.read(b"%PDF-1.4\nnot a document"), ((), text.UNREADABLE_PDF))

	def test_a_file_above_the_limit_is_not_opened(self):
		with mock.patch.object(text, "MAX_BYTES", 10):
			self.assertEqual(text.read(files.pdf([LONG])), ((), text.TOO_LARGE))
