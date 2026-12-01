"""The text layer of a PDF, without Frappe and without a model.

`read` takes the bytes of a file and answers the text of each page, or no text and why; it never raises. A page
that is an image has no text layer: a document whose pages are all empty is a scan, and `has_text` says so."""

import io
from typing import NamedTuple

from pypdf import PasswordType, PdfReader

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
	"""The text layer of a PDF. A file that is no PDF, is too large, is protected by a password or is damaged
	has no pages and a reason."""
	if b"%PDF-" not in content[:1024]:
		return TextLayer((), NOT_A_PDF)
	if len(content) > MAX_BYTES:
		return TextLayer((), TOO_LARGE)
	try:
		reader = PdfReader(io.BytesIO(content))
		# A file that only restricts printing or copying has an empty user password.
		if reader.is_encrypted and reader.decrypt("") == PasswordType.NOT_DECRYPTED:
			return TextLayer((), ENCRYPTED_PDF)
		return TextLayer(tuple((page.extract_text() or "").strip() for page in reader.pages), "")
	except Exception:  # a damaged file can fail with any error of the reader
		return TextLayer((), UNREADABLE_PDF)
