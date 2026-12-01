"""The documentation in English and German: every English page has its German mirror and the other way round, with
the same headings in the same order and levels, and each German page names the SHA-256 of the English page it was
translated from, so that a change to an English page fails here until its German mirror follows
(docs/en/development.md, "Translations")."""

import hashlib
import re
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[2]
ENGLISH_DOCS = ROOT / "docs" / "en"
GERMAN_DOCS = ROOT / "docs" / "de"
# The pages outside docs/ that have a German mirror next to them.
ROOT_PAGES = {ROOT / "README.md": ROOT / "README.de.md", ROOT / "CHANGELOG.md": ROOT / "CHANGELOG.de.md"}
MARKER = re.compile(r"<!-- translated from (?P<source>\S+) sha256 (?P<digest>[0-9a-f]{64}) -->")
FENCE = re.compile(r"^(```|~~~)")
HEADING = re.compile(r"^(#{1,6}) \S")


def mirrors() -> dict[Path, Path]:
	"""Every English page with the path its German mirror has."""
	pages = {page: GERMAN_DOCS / page.name for page in sorted(ENGLISH_DOCS.glob("*.md"))}
	return pages | ROOT_PAGES


def marker(english: Path) -> str:
	digest = hashlib.sha256(english.read_bytes()).hexdigest()
	return f"<!-- translated from {english.relative_to(ROOT).as_posix()} sha256 {digest} -->"


def heading_levels(markdown: str) -> list[int]:
	"""The level of each heading of a Markdown page, outside fenced code."""
	levels, fenced = [], False
	for line in markdown.splitlines():
		if FENCE.match(line):
			fenced = not fenced
		elif not fenced and (match := HEADING.match(line)):
			levels.append(len(match[1]))
	return levels


def mirror_link(page: Path, mirror: Path) -> str:
	"""The link from a page to its mirror: beside it, or in the folder of the other language."""
	return mirror.name if page.parent == mirror.parent else f"../{mirror.parent.name}/{mirror.name}"


class MirrorTest(TestCase):
	def test_both_languages_have_the_same_pages(self):
		english = sorted(page.name for page in ENGLISH_DOCS.glob("*.md"))
		german = sorted(page.name for page in GERMAN_DOCS.glob("*.md"))
		self.assertEqual(german, english)
		self.assertIn("index.md", english)
		self.assertEqual(sorted(path.name for path in (ROOT / "docs").iterdir()), ["bilder", "de", "en"])
		for english_page, german_page in ROOT_PAGES.items():
			with self.subTest(page=english_page.name):
				self.assertTrue(english_page.is_file())
				self.assertTrue(german_page.is_file())

	def test_each_german_page_names_the_english_page_it_was_translated_from(self):
		for english, german in mirrors().items():
			with self.subTest(page=german.relative_to(ROOT).as_posix()):
				first_line = german.read_text(encoding="utf-8").splitlines()[0]
				self.assertEqual(
					first_line,
					marker(english),
					"the English page changed: update the German page, then its first line",
				)

	def test_no_english_page_carries_a_marker(self):
		for english in mirrors():
			with self.subTest(page=english.relative_to(ROOT).as_posix()):
				self.assertIsNone(MARKER.search(english.read_text(encoding="utf-8")))

	def test_both_languages_have_the_same_headings(self):
		for english, german in mirrors().items():
			with self.subTest(page=german.relative_to(ROOT).as_posix()):
				levels = heading_levels(english.read_text(encoding="utf-8"))
				self.assertTrue(levels)
				self.assertEqual(levels[0], 1)
				self.assertEqual(heading_levels(german.read_text(encoding="utf-8")), levels)

	def test_each_page_links_its_mirror(self):
		for english, german in mirrors().items():
			for page, other in ((english, german), (german, english)):
				with self.subTest(page=page.relative_to(ROOT).as_posix()):
					self.assertIn(f"]({mirror_link(page, other)})", page.read_text(encoding="utf-8"))

	def test_a_heading_inside_fenced_code_is_no_heading(self):
		self.assertEqual(heading_levels("# Title\n\n```text\n# not a heading\n```\n\n## Section\n"), [1, 2])
		self.assertEqual(heading_levels("#no heading\n####### neither\n### Third"), [3])
