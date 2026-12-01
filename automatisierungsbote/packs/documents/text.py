"""The text layer of a PDF, without Frappe and without a model.

`read` takes the bytes of a file and answers the text of each page, or no text and why; it never raises. A page
that is an image has no text layer: a document whose pages are all empty is a scan, and `has_text` says so.

The text is the one a PDF renderer extracts. Each cell of a table is kept apart from its neighbours: cells above
each other come on lines of their own, so that a label and its value are never joined into one token, and cells
beside each other, such as the columns of an item row, stay on one line separated by a blank. Lines end in a plain
line feed. Text set at an angle is read in reading order. A file encrypted with an owner password only is read."""

from typing import NamedTuple

import pypdfium2

MAX_BYTES = 25 * 1024 * 1024
"""The largest file read: a PDF above it is not opened."""
MIN_CHARACTERS = 40
"""A text layer shorter than this is taken for the remains of a scan, not for a text."""

NOT_A_PDF = "not_a_pdf"
TOO_LARGE = "too_large"
ENCRYPTED_PDF = "encrypted_pdf"
UNREADABLE_PDF = "unreadable_pdf"


class TextLayer(NamedTuple):
	"""The text of each page, in order; no pages and the reason when the bytes could not be read."""

	pages: tuple[str, ...]
	reason: str

	@property
	def text(self) -> str:
		"""The pages joined by a blank line, without the empty ones."""
		return "\n\n".join(page for page in self.pages if page)

	@property
	def has_text(self) -> bool:
		"""Whether the layer is a text and not the remains of a scan."""
		return len(self.text) >= MIN_CHARACTERS


def read(content: bytes) -> TextLayer:
	"""The text layer of a PDF. A file that is no PDF, is too large, needs a password or is damaged has no pages
	and a reason."""
	if b"%PDF-" not in content[:1024]:
		return TextLayer((), NOT_A_PDF)
	if len(content) > MAX_BYTES:
		return TextLayer((), TOO_LARGE)
	try:
		document = pypdfium2.PdfDocument(content)
	except pypdfium2.PdfiumError as error:
		return TextLayer((), ENCRYPTED_PDF if "password" in str(error).lower() else UNREADABLE_PDF)
	try:
		return TextLayer(tuple(_page_text(document[index]) for index in range(len(document))), "")
	except pypdfium2.PdfiumError, ValueError, OSError:
		return TextLayer((), UNREADABLE_PDF)
	finally:
		document.close()


def _page_text(page: pypdfium2.PdfPage) -> str:
	text_page = page.get_textpage()
	try:
		return text_page.get_text_range().replace("\r\n", "\n").strip()
	finally:
		text_page.close()
		page.close()
