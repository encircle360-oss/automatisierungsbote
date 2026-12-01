"""The scripts of the form and the list of decisions write markup only from escaped values: every value in a template
of markup goes through `e`, which escapes it, or is markup that a function of the script built the same way (its
name ends in `_html`). A text of a bank row or of a model's answer therefore never reaches the page as markup."""

import re
from pathlib import Path
from unittest import TestCase

DOCTYPE = Path(__file__).resolve().parents[1] / "automatisierungsbote" / "doctype" / "automation_decision"
SCRIPTS = (DOCTYPE / "automation_decision.js", DOCTYPE / "automation_decision_list.js")
TEMPLATE = re.compile(r"`([^`]*)`")
VALUE = re.compile(r"\$\{([^}]*)\}")
ALLOWED = re.compile(r"(e\(|[a-z_]+_html(\(|$)|frappe\.router\.slug\(|encodeURIComponent\()")


def templates(path: Path) -> list[str]:
	return TEMPLATE.findall(path.read_text(encoding="utf-8"))


class MarkupTest(TestCase):
	def test_every_value_in_markup_is_escaped_or_markup_built_from_escaped_values(self):
		for path in SCRIPTS:
			found = [template for template in templates(path) if "<" in template]
			self.assertTrue(found, path.name)
			for template in found:
				for value in VALUE.findall(template):
					with self.subTest(script=path.name, value=value):
						self.assertRegex(value.strip(), ALLOWED)

	def test_a_template_without_markup_carries_no_markup_either(self):
		for path in SCRIPTS:
			for template in templates(path):
				if "<" not in template:
					for value in VALUE.findall(template):
						with self.subTest(script=path.name, value=value):
							self.assertNotIn("_html", value)

	def test_escaping_is_the_desk_s_own(self):
		for path in SCRIPTS:
			source = path.read_text(encoding="utf-8")
			with self.subTest(script=path.name):
				self.assertIn("frappe.utils.escape_html(", source)
				self.assertNotIn("innerHTML", source)
				self.assertNotIn("eval(", source)

	def test_the_list_asks_once_per_page_and_never_per_row(self):
		source = (DOCTYPE / "automation_decision_list.js").read_text(encoding="utf-8")
		calls = re.compile(r"frappe\s*\.call\(")
		# One call for the summaries of each page, and one for the note of the setups that changed lately, which the
		# list asks once when it is opened.
		self.assertEqual(len(calls.findall(source)), 2)
		self.assertEqual(source.count("automatisierungsbote.model_setup.recent_changes"), 1)
		self.assertIn("refresh(listview)", source)
		self.assertIsNone(calls.search(source.split("formatters:")[1].split("refresh(listview)")[0]))
