"""The text layer of a PDF."""

from unittest import TestCase, mock

from automatisierungsbote.packs.documents import text
from automatisierungsbote.tests import documents_files as files

LONG = "Rechnung RE-2026-0042 der Beispiel Handel GmbH ueber 119,00 EUR"


LABELS = (("Invoice no.:", "INV2025001"), ("Customer no.:", "10016"), ("Date:", "31.01.2025"))


def header_block() -> bytes:
	"""Labels in one column and their values in the next, set so tightly that a reader that goes by the
	distance between cells joins the lines."""
	cells = [(72, 760 - 9 * row, label) for row, (label, _) in enumerate(LABELS)]
	cells += [(200, 760 - 9 * row, value) for row, (_, value) in enumerate(LABELS)]
	return files.pdf([cells])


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


class TestLayout(TestCase):
	def test_the_cells_of_a_header_block_are_never_glued(self):
		layer = text.read(header_block())
		self.assertEqual(layer.reason, "")
		self.assertEqual(
			layer.pages[0].split("\n"),
			["Invoice no.:", "Customer no.:", "Date:", "INV2025001", "10016", "31.01.2025"],
		)
		for label, value in LABELS:
			self.assertNotIn(label + value, layer.text.replace("\n", ""))

	def test_the_line_breaks_are_plain_line_feeds(self):
		self.assertNotIn("\r", text.read(header_block()).text)

	def test_a_table_row_stays_on_one_line_and_its_words_are_separated(self):
		row = [(72, 600, "Consulting"), (250, 600, "2"), (300, 600, "50.00"), (400, 600, "100.00")]
		self.assertEqual(text.read(files.pdf([row])).pages, ("Consulting 2 50.00 100.00",))

	def test_text_set_at_an_angle_is_read_in_reading_order(self):
		for angle in (90, 180, 270):
			layer = text.read(files.pdf([[(300, 400, "Imprint Example GmbH HRB 1", angle)]]))
			self.assertEqual(layer.pages, ("Imprint Example GmbH HRB 1",), angle)

	def test_a_file_encrypted_with_an_owner_password_only_is_read(self):
		layer = text.read(files.owner_locked(files.pdf([LONG])))
		self.assertEqual((layer.pages, layer.reason), ((LONG,), ""))

	def test_a_page_that_cannot_be_read_makes_the_file_unreadable(self):
		with mock.patch.object(text, "_page_text", side_effect=text.pypdfium2.PdfiumError("bad page")):
			self.assertEqual(text.read(files.pdf([LONG])), ((), text.UNREADABLE_PDF))
