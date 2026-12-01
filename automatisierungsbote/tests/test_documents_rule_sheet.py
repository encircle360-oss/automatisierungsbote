"""The rule sheet of the step that assigns an account to each line: its version, its sixteen rules with their
sources, and the block it is offered as."""

import re
from unittest import TestCase

from automatisierungsbote.core import context
from automatisierungsbote.packs.documents import rule_sheet

PINNED_VERSION = "sheet-2026-12-01-b"
PINNED_SHA256 = "735386430081f670756c3649df83abb3572924d49da1c7fd03288d44f01a60f4"
"""The text of the sheet is pinned with its version: a change of a word changes the hash, and the hash changes only
together with the version."""

RULE = re.compile(r"^(\d+)\. (FIXED|MODEL)", re.MULTILINE)
UNCITED = [4, 7, 14, 15]
SOURCES = re.compile(r"§|UStAE|BMF|UStDV|VersStG|HGB|EStG|UStG")


class SheetTest(TestCase):
	def test_the_version_and_the_text_are_pinned_together(self):
		self.assertEqual(rule_sheet.SHEET_VERSION, PINNED_VERSION)
		self.assertEqual(rule_sheet.sha256(), PINNED_SHA256)
		self.assertEqual(rule_sheet.sha256(), context.text_hash(rule_sheet.RULE_SHEET))

	def test_there_are_sixteen_rules_in_order_each_marked_fixed_or_model(self):
		numbers = [int(number) for number, _ in RULE.findall(rule_sheet.RULE_SHEET)]
		self.assertEqual(numbers, list(range(1, 17)))

	def test_the_rules_cite_a_statute_or_guideline_except_four_that_rest_on_another_rule_or_on_practice(self):
		rules = re.split(r"^(?=\d+\. )", rule_sheet.RULE_SHEET, flags=re.MULTILINE)[1:]
		self.assertEqual(len(rules), 16)
		uncited = [int(text.split(".")[0]) for text in rules if not SOURCES.search(text)]
		self.assertEqual(uncited, UNCITED)

	def test_the_sheet_names_what_the_program_has_decided_and_what_the_model_decides(self):
		sheet = rule_sheet.RULE_SHEET
		self.assertIn("FIXED = the program has already decided it", sheet)
		self.assertIn("MODEL = you decide", sheet)
		self.assertIn("Tax case", sheet)
		self.assertIn("Assets and accounts", sheet)

	def test_the_sheet_names_no_private_origin(self):
		for word in ("research", "benchmark", "measure", "opus", "model answered"):
			self.assertNotIn(word, rule_sheet.RULE_SHEET.lower())
		self.assertNotRegex(rule_sheet.RULE_SHEET, r"\bD\d{1,2}\b")


class BlockTest(TestCase):
	def test_the_sheet_is_a_block_that_is_on_until_an_operator_ticks_it_off(self):
		block = rule_sheet.BLOCK
		self.assertEqual((block.name, block.title), ("rule_sheet", "Rule sheet"))
		self.assertTrue(block.default)
		self.assertFalse(block.required)
		self.assertEqual(context.select([block]), ("rule_sheet",))
		self.assertEqual(context.select([block], []), ())
