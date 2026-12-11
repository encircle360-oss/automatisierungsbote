"""The pictures of the README: both READMEs show the same pictures in the same order, each lies under docs/bilder,
every picture there is shown, `readme_pictures/shoot.py` takes exactly these, and each is a small PNG without
metadata (docs/en/development.md, "Pictures of the README"). The gallery shows every picture once at the width of
280; a picture shown again above it at another width is one of the gallery's."""

import re
import struct
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[2]
PICTURES = ROOT / "docs" / "bilder"
READMES = (ROOT / "README.md", ROOT / "README.de.md")
SHOOTER = ROOT / "automatisierungsbote" / "tests" / "readme_pictures" / "shoot.py"
SHOWN = re.compile(r'<img src="docs/bilder/(?P<name>[a-z0-9-]+)\.png" width="280" alt="[^"]+">')
LINKED = re.compile(
	r'<a href="docs/bilder/(?P<link>[a-z0-9-]+)\.png"><img src="docs/bilder/(?P<name>[a-z0-9-]+)\.png"'
)
ANY_WIDTH = re.compile(r'<img src="docs/bilder/(?P<name>[a-z0-9-]+)\.png" width="\d+" alt="[^"]+">')
TAKEN = re.compile(r'Picture\(\s*"(?P<name>[a-z0-9-]+)"')
LARGEST = 150_000
SIGNATURE = b"\x89PNG\r\n\x1a\n"
METADATA = {b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"tIME"}


def shown(readme: Path) -> list[str]:
	return [match["name"] for match in SHOWN.finditer(readme.read_text())]


def every_picture(readme: Path) -> list[str]:
	"""The pictures of a README at any width, in order, the gallery's and those shown again above it."""
	return [match["name"] for match in ANY_WIDTH.finditer(readme.read_text())]


def chunks(png: bytes) -> list[bytes]:
	"""The types of the chunks of a PNG, in order."""
	found, offset = [], len(SIGNATURE)
	while offset < len(png):
		(length,) = struct.unpack(">I", png[offset : offset + 4])
		found.append(png[offset + 4 : offset + 8])
		offset += 12 + length
	return found


class ReadmePicturesTest(TestCase):
	def test_both_readmes_show_the_same_pictures_in_the_same_order(self):
		english, german = (shown(readme) for readme in READMES)
		self.assertGreaterEqual(len(english), 4)
		self.assertEqual(german, english)
		self.assertEqual(*(every_picture(readme) for readme in READMES))

	def test_a_picture_shown_outside_the_gallery_is_one_of_the_gallery(self):
		for readme in READMES:
			with self.subTest(readme=readme.name):
				self.assertLessEqual(set(every_picture(readme)), set(shown(readme)))

	def test_each_picture_shown_links_itself_in_full_size(self):
		for readme in READMES:
			with self.subTest(readme=readme.name):
				linked = list(LINKED.finditer(readme.read_text()))
				self.assertEqual([match["link"] for match in linked], [match["name"] for match in linked])
				self.assertEqual([match["name"] for match in linked], every_picture(readme))
				self.assertEqual(
					readme.read_text().count('<img src="docs/bilder/'), len(every_picture(readme))
				)

	def test_every_picture_shown_lies_under_docs_bilder_and_every_one_there_is_shown(self):
		self.assertEqual(sorted(path.stem for path in PICTURES.iterdir()), sorted(shown(READMES[0])))
		self.assertEqual({path.suffix for path in PICTURES.iterdir()}, {".png"})

	def test_the_shooter_takes_exactly_the_pictures_shown(self):
		self.assertEqual([match["name"] for match in TAKEN.finditer(SHOOTER.read_text())], shown(READMES[0]))

	def test_each_picture_is_a_small_png_without_metadata(self):
		for path in sorted(PICTURES.glob("*.png")):
			with self.subTest(picture=path.name):
				png = path.read_bytes()
				self.assertTrue(png.startswith(SIGNATURE))
				self.assertLessEqual(len(png), LARGEST)
				self.assertEqual(METADATA & set(chunks(png)), set())

	def test_the_chunks_of_a_png_are_read_in_order(self):
		def chunk(kind: bytes, data: bytes = b"") -> bytes:
			return struct.pack(">I", len(data)) + kind + data + b"\0\0\0\0"

		png = SIGNATURE + chunk(b"IHDR", b"x" * 13) + chunk(b"tEXt", b"a\0b") + chunk(b"IEND")
		self.assertEqual(chunks(png), [b"IHDR", b"tEXt", b"IEND"])
