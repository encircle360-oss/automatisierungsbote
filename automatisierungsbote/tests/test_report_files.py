"""The reports and the print format of the app as their files fix them, read without a bench: four script reports
of the module, each open only to roles that may report on its DocType and asking for a company, and the print format
Rule Sheet on Automation Rule, whose template escapes every value and loads nothing from outside."""

import ast
import json
import re
from pathlib import Path
from unittest import TestCase

APP = Path(__file__).resolve().parents[1]
MODULE = APP / "automatisierungsbote"
REPORTS = MODULE / "report"
SHEET = MODULE / "print_format" / "rule_sheet"
DOCTYPES = MODULE / "doctype"
EXPECTED = {
	"Automatic Postings by Month": ("Automation Decision", "automatic_postings"),
	"Open Money in Transit": ("Automation Decision", "open_money_in_transit"),
	"Shadow Comparison": ("Automation Decision", "shadow_comparison"),
	"Rule Register": ("Automation Rule", "rule_register"),
}
# A value in the template: {{ ... }}.
VALUE = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)


def folder(name: str) -> Path:
	return REPORTS / name.lower().replace(" ", "_")


def definition(name: str) -> dict:
	path = folder(name)
	return json.loads((path / f"{path.name}.json").read_text(encoding="utf-8"))


def functions_of_the_reports() -> set[str]:
	"""The functions of automatisierungsbote/reports.py, which imports Frappe and is read here as a file."""
	tree = ast.parse((APP / "reports.py").read_text(encoding="utf-8"))
	return {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}


def reporters(doctype: str) -> set[str]:
	"""The roles that may report on a DocType of the module."""
	path = DOCTYPES / doctype.lower().replace(" ", "_")
	permissions = json.loads((path / f"{path.name}.json").read_text(encoding="utf-8"))["permissions"]
	return {row["role"] for row in permissions if row.get("report")}


class ReportFilesTest(TestCase):
	def test_the_module_ships_exactly_the_four_reports(self):
		found = sorted(
			json.loads(path.read_text(encoding="utf-8"))["name"] for path in REPORTS.glob("*/*.json")
		)
		self.assertEqual(found, sorted(EXPECTED))

	def test_each_is_a_standard_script_report_of_the_module_on_its_doctype(self):
		for name, (doctype, _method) in EXPECTED.items():
			with self.subTest(report=name):
				report = definition(name)
				self.assertEqual(
					{
						key: report[key]
						for key in ("doctype", "name", "report_name", "report_type", "is_standard", "module")
					},
					{
						"doctype": "Report",
						"name": name,
						"report_name": name,
						"report_type": "Script Report",
						"is_standard": "Yes",
						"module": "Automatisierungsbote",
					},
				)
				self.assertEqual(report["ref_doctype"], doctype)
				self.assertEqual((report["disabled"], report["prepared_report"]), (0, 0))

	def test_only_roles_that_may_report_on_its_doctype_open_a_report(self):
		"""Frappe runs a report only for a user who may report on its DocType; the acting user and the role
		Accounts User read decisions and rules but report on neither."""
		for name, (doctype, _method) in EXPECTED.items():
			with self.subTest(report=name):
				roles = {row["role"] for row in definition(name)["roles"]}
				self.assertEqual(roles, reporters(doctype))
				self.assertNotIn("Automatisierungsbote", roles)
				self.assertNotIn("Accounts User", roles)

	def test_the_script_of_each_report_hands_its_filters_to_the_reports_of_the_app(self):
		for name, (_doctype, method) in EXPECTED.items():
			with self.subTest(report=name):
				path = folder(name)
				source = (path / f"{path.name}.py").read_text(encoding="utf-8")
				tree = ast.parse(source)
				(execute,) = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
				self.assertEqual(execute.name, "execute")
				self.assertIn(f"return reports.{method}(filters)", source)
				self.assertIn(method, functions_of_the_reports())
				self.assertTrue((path / "__init__.py").is_file())

	def test_each_report_asks_for_a_company(self):
		for name in EXPECTED:
			with self.subTest(report=name):
				path = folder(name)
				script = (path / f"{path.name}.js").read_text(encoding="utf-8")
				self.assertIn(f'frappe.query_reports["{name}"]', script)
				company = script.split('fieldname: "company"', 1)[1].split("}", 1)[0]
				self.assertIn('options: "Company"', company)
				self.assertIn("reqd: 1", company)


class RuleSheetFilesTest(TestCase):
	def setUp(self):
		self.format = json.loads((SHEET / "rule_sheet.json").read_text(encoding="utf-8"))
		self.template = (SHEET / "rule_sheet.html").read_text(encoding="utf-8")

	def test_a_standard_jinja_print_format_of_the_module_on_automation_rule(self):
		self.assertEqual(
			{
				key: self.format[key]
				for key in (
					"doctype",
					"name",
					"doc_type",
					"module",
					"standard",
					"custom_format",
					"print_format_type",
					"disabled",
					"raw_printing",
				)
			},
			{
				"doctype": "Print Format",
				"name": "Rule Sheet",
				"doc_type": "Automation Rule",
				"module": "Automatisierungsbote",
				"standard": "Yes",
				"custom_format": 1,
				"print_format_type": "Jinja",
				"disabled": 0,
				"raw_printing": 0,
			},
		)
		self.assertEqual(self.format["html"], "", "the template is the file beside it")

	def test_every_value_of_the_template_is_escaped(self):
		values = VALUE.findall(self.template)
		self.assertTrue(values)
		for value in values:
			with self.subTest(value=value.strip()):
				self.assertRegex(value, r"\|\s*e\s*$")

	def test_the_template_only_lays_out_and_loads_nothing_from_outside(self):
		for forbidden in ("http", "src=", "@import", "url(", "<script", "frappe.", "| safe", "|safe"):
			with self.subTest(forbidden=forbidden):
				self.assertNotIn(forbidden, self.template)
		self.assertIn("size: A4", self.template)
		self.assertIn("doc.rule_sheet", self.template)
