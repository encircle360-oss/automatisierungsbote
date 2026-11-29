"""The page of the accounting pack names every reason code in both languages, so a code is never added without
saying what it means."""

from pathlib import Path
from unittest import TestCase

from automatisierungsbote.packs.accounting.results import Code

ROOT = Path(__file__).resolve().parents[2]
PAGES = (ROOT / "docs" / "en" / "accounting.md", ROOT / "docs" / "de" / "accounting.md")


class ReasonCodeDocsTest(TestCase):
	def test_each_reason_code_is_described_on_the_page_of_the_pack(self):
		for page in PAGES:
			text = page.read_text(encoding="utf-8")
			for code in Code:
				with self.subTest(page=page.relative_to(ROOT).as_posix(), code=code.value):
					self.assertIn(f"`{code.value}`", text)
