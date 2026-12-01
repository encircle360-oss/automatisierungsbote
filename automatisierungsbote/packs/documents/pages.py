"""The page images of a document and the hash of its file, without Frappe and without a model.

`render` takes the bytes of a PDF or of an image and answers the pages as JPEG, each with its long edge at
`LONG_EDGE` pixels (an image is only ever made smaller), and at most `PAGE_CAP` of them; a document with more pages
is marked as capped, so that what the reader did not see is recorded. It never raises."""

import hashlib
import io
from typing import NamedTuple

import pypdfium2
from PIL import Image, UnidentifiedImageError

LONG_EDGE = 2000
"""Pixels on the long edge: about 170 dpi on A4, below the size at which a reading model scales a page down."""
PAGE_CAP = 8
"""At most this many pages of a document are rendered, the first ones."""
JPEG_QUALITY = 85
MEDIA_TYPE = "image/jpeg"
MAX_BYTES = 25 * 1024 * 1024
"""The largest file rendered."""
IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")
"""The formats of an image that is read as a single page."""

NOT_A_DOCUMENT = "not_a_document"
TOO_LARGE = "too_large"
ENCRYPTED_PDF = "encrypted_pdf"
UNREADABLE = "unreadable"


class Pages(NamedTuple):
	"""The rendered pages, how many the document has, and why there are none."""

	images: tuple[bytes, ...]
	total: int
	reason: str

	@property
	def capped(self) -> bool:
		"""Whether the document has more pages than were rendered."""
		return self.total > len(self.images)


def file_hash(content: bytes) -> str:
	"""The SHA-256 of the file as lower-case hexadecimal, the identity of a document."""
	return hashlib.sha256(content).hexdigest()


def render(content: bytes) -> Pages:
	"""The page images of a PDF or an image file; no images and the reason for any other file or a damaged one."""
	if len(content) > MAX_BYTES:
		return Pages((), 0, TOO_LARGE)
	try:
		if b"%PDF-" in content[:1024]:
			return _render_pdf(content)
		return _render_image(content)
	except pypdfium2.PdfiumError as error:
		return Pages((), 0, ENCRYPTED_PDF if "password" in str(error).lower() else UNREADABLE)
	except UnidentifiedImageError, Image.DecompressionBombError:
		return Pages((), 0, NOT_A_DOCUMENT)
	except OSError, ValueError, ZeroDivisionError:
		return Pages((), 0, UNREADABLE)


def _render_pdf(content: bytes) -> Pages:
	document = pypdfium2.PdfDocument(content)
	try:
		total = len(document)
		images = []
		for index in range(min(total, PAGE_CAP)):
			page = document[index]
			scale = LONG_EDGE / max(page.get_size())
			images.append(_jpeg(page.render(scale=scale).to_pil()))
		return Pages(tuple(images), total, "")
	finally:
		document.close()


def _render_image(content: bytes) -> Pages:
	with Image.open(io.BytesIO(content)) as image:
		if image.format not in IMAGE_FORMATS:
			return Pages((), 0, NOT_A_DOCUMENT)
		image.load()
		longest = max(image.size)
		if longest > LONG_EDGE:
			image = image.resize(
				tuple(max(1, round(side * LONG_EDGE / longest)) for side in image.size),
				Image.Resampling.LANCZOS,
			)
		return Pages((_jpeg(image),), 1, "")


def _jpeg(image: Image.Image) -> bytes:
	"""The image as JPEG; transparency is flattened onto white, as a printed page has no transparency."""
	if image.mode in ("RGBA", "LA", "P"):
		image = image.convert("RGBA")
		flat = Image.new("RGB", image.size, "white")
		flat.paste(image, mask=image.getchannel("A"))
		image = flat
	elif image.mode != "RGB":
		image = image.convert("RGB")
	buffer = io.BytesIO()
	image.save(buffer, "JPEG", quality=JPEG_QUALITY)
	return buffer.getvalue()
