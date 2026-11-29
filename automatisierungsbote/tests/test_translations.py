"""Every text of the app a user reads has its German row in translations/de.csv: the texts of the block Über
Automatisierungsbote and the labels of the menu. The app's own name reads the same in both languages."""

import csv
import json
from pathlib import Path
from unittest import TestCase

from automatisierungsbote import about, hooks

APP = Path(__file__).resolve().parents[1]
TRANSLATIONS = APP / "translations" / "de.csv"
MENU = (
	*APP.glob("automatisierungsbote/sidebar/*/*.json"),
	*APP.glob("automatisierungsbote/workspace/*/*.json"),
	*APP.glob("dock/*/*.json"),
)


def translations() -> dict[str, str]:
	with TRANSLATIONS.open(encoding="utf-8", newline="") as file:
		return dict(csv.reader(file))


def menu_texts() -> set[str]:
	texts = set()
	for path in MENU:
		document = json.loads(path.read_text(encoding="utf-8"))
		texts |= {document.get("title") or "", document.get("label") or ""}
		texts |= {item.get("label") or item.get("title") or "" for item in document.get("items", [])}
		texts |= {shortcut["label"] for shortcut in document.get("shortcuts", [])}
	return texts - {""}


class TranslationsTest(TestCase):
	def setUp(self):
		self.german = translations()

	def test_every_text_of_the_block(self):
		self.assertEqual(sorted(set(about.TEXTS) - self.german.keys()), [])

	def test_every_label_of_the_menu(self):
		self.assertTrue(MENU)
		self.assertEqual(sorted(menu_texts() - self.german.keys() - {hooks.app_title}), [])

	def test_no_row_is_empty_or_twice(self):
		with TRANSLATIONS.open(encoding="utf-8", newline="") as file:
			rows = list(csv.reader(file))
		self.assertEqual([row for row in rows if len(row) != 2 or not all(part.strip() for part in row)], [])
		self.assertEqual(len(rows), len({row[0] for row in rows}))

	def test_every_row_translates_a_text_of_the_app(self):
		"""A row whose English text the app no longer has is removed with it."""
		self.assertEqual(sorted(self.german.keys() - set(about.TEXTS) - menu_texts()), [])

	def test_a_placeholder_survives_the_translation(self):
		for english, german in self.german.items():
			with self.subTest(text=english):
				self.assertEqual(english.count("{0}"), german.count("{0}"))
