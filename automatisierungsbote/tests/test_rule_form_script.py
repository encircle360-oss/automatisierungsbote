"""What the form of a rule shows of its keys and values, read from its script: the trigger, the action and the
prompt template by their titles with the key beside them, also on a released rule, whose fields the desk shows
through the formatter of the DocType's own field; the value of a yes-or-no fact as a word; the values of a condition
with several on one line, so that the row of the table does not cut them."""

import re
from pathlib import Path
from unittest import TestCase

SCRIPT = (
	Path(__file__).resolve().parents[1]
	/ "automatisierungsbote"
	/ "doctype"
	/ "automation_rule"
	/ "automation_rule.js"
)


def function(name: str) -> str:
	"""The body of a function of the script, up to the next function at the start of a line."""
	source = SCRIPT.read_text(encoding="utf-8")
	found = re.search(rf"^function {name}\(.*?(?=^function |^const |^frappe\.ui)", source, re.S | re.M)
	assert found, name
	return found.group(0)


class RuleFormScriptTest(TestCase):
	def test_the_keys_are_shown_by_their_titles_through_the_field_of_the_doctype(self):
		offer = function("offer")
		self.assertIn('frappe.meta.docfield_map["Automation Rule"]', offer)
		self.assertIn("key_html(", offer)
		self.assertIn("text-muted", function("key_html"))

	def test_a_yes_or_no_value_is_a_word(self):
		self.assertIn('fact.type === "boolean"', function("value_text"))
		self.assertIn("BOOLEAN_CHOICES()", function("value_text"))

	def test_several_values_stay_on_one_line(self):
		self.assertNotIn('"<br>"', function("value_text"))
		self.assertIn('.join(", ")', function("value_text"))
