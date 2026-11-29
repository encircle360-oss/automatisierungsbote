"""Every text of the app a user reads has its German row in translations/de.csv: the texts of the block Über
Automatisierungsbote, the labels of the menu, the names, labels, descriptions and options of the DocTypes, the
messages of the settings of the accounting pack and the labels of its facts. The app's own name reads the same in
both languages."""

import csv
import json
from pathlib import Path
from unittest import TestCase

from automatisierungsbote import about, hooks
from automatisierungsbote.packs.accounting.reading import FACTS
from automatisierungsbote.packs.accounting.settings import TEXTS

APP = Path(__file__).resolve().parents[1]
TRANSLATIONS = APP / "translations" / "de.csv"
MENU = (
	*APP.glob("automatisierungsbote/sidebar/*/*.json"),
	*APP.glob("automatisierungsbote/workspace/*/*.json"),
	*APP.glob("dock/*/*.json"),
)
DOCTYPES = tuple(APP.glob("automatisierungsbote/doctype/*/*.json"))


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


def doctype_texts() -> set[str]:
	texts = set()
	for path in DOCTYPES:
		document = json.loads(path.read_text(encoding="utf-8"))
		texts.add(document["name"])
		for field in document["fields"]:
			texts |= {field.get("label") or "", field.get("description") or ""}
			if field["fieldtype"] == "Select":
				texts |= set((field.get("options") or "").split("\n"))
	return texts - {""}


def pack_texts() -> set[str]:
	return {text.value for text in TEXTS} | {fact.label for fact in FACTS}


class TranslationsTest(TestCase):
	def setUp(self):
		self.german = translations()

	def test_every_text_of_the_block(self):
		self.assertEqual(sorted(set(about.TEXTS) - self.german.keys()), [])

	def test_every_label_of_the_menu(self):
		self.assertTrue(MENU)
		self.assertEqual(sorted(menu_texts() - self.german.keys() - {hooks.app_title}), [])

	def test_every_text_of_the_doctypes(self):
		self.assertTrue(DOCTYPES)
		self.assertEqual(sorted(doctype_texts() - self.german.keys()), [])

	def test_every_text_of_the_accounting_pack(self):
		self.assertEqual(sorted(pack_texts() - self.german.keys()), [])

	def test_no_row_is_empty_or_twice(self):
		with TRANSLATIONS.open(encoding="utf-8", newline="") as file:
			rows = list(csv.reader(file))
		self.assertEqual([row for row in rows if len(row) != 2 or not all(part.strip() for part in row)], [])
		self.assertEqual(len(rows), len({row[0] for row in rows}))

	def test_every_row_translates_a_text_of_the_app(self):
		"""A row whose English text the app no longer has is removed with it."""
		self.assertEqual(
			sorted(self.german.keys() - set(about.TEXTS) - menu_texts() - doctype_texts() - pack_texts()), []
		)

	def test_a_placeholder_survives_the_translation(self):
		for english, german in self.german.items():
			with self.subTest(text=english):
				for placeholder in ("{0}", "{1}"):
					self.assertEqual(english.count(placeholder), german.count(placeholder))
