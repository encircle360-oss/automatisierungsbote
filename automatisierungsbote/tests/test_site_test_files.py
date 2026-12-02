"""The site tests as their files declare them, read without a bench: every module of site tests declares the guard
that fails it when it leaves the site changed, and no test class takes over the tests of another class. Frappe sets
up a test class once and skips the set-up of a class whose parent class was set up already, and with it the rollback
at the end of the class, so that what the tests of such a class make stays on the site."""

import ast
import re
from pathlib import Path
from unittest import TestCase

TESTS = Path(__file__).resolve().parent
SITE = re.compile(r"^(?:import frappe|from frappe\b)", re.MULTILINE)
GUARD = re.compile(r"^setUpModule, tearDownModule = (?:helpers\.)?site_guard\(\)$", re.MULTILINE)


def sources() -> dict[str, str]:
	return {path.name: path.read_text(encoding="utf-8") for path in sorted(TESTS.glob("test_*.py"))}


def classes() -> dict[str, list[tuple[str, list[str], bool]]]:
	"""Each class of the test modules by name: its module, the names of its bases and whether it is a test class with
	tests of its own; a class without bases that holds tests for several test classes is none."""
	found: dict[str, list[tuple[str, list[str], bool]]] = {}
	for name, source in sources().items():
		for node in ast.parse(source).body:
			if isinstance(node, ast.ClassDef):
				bases = [base.id for base in node.bases if isinstance(base, ast.Name)]
				tests = bool(bases) and any(
					isinstance(item, ast.FunctionDef) and item.name.startswith("test") for item in node.body
				)
				found.setdefault(node.name, []).append((name, bases, tests))
	return found


class SiteTestFilesTest(TestCase):
	def test_every_module_of_site_tests_declares_the_guard_of_the_site(self):
		site = {name: source for name, source in sources().items() if SITE.search(source)}
		self.assertIn("test_automation_decision.py", site)
		self.assertEqual(sorted(name for name, source in site.items() if not GUARD.search(source)), [])

	def test_a_module_without_frappe_declares_no_guard(self):
		self.assertEqual(
			sorted(
				name for name, source in sources().items() if GUARD.search(source) and not SITE.search(source)
			),
			[],
		)

	def test_no_test_class_takes_over_the_tests_of_another_class(self):
		found = classes()
		inheriting = sorted(
			f"{module}: {name}({base})"
			for name, definitions in found.items()
			for module, bases, _tests in definitions
			for base in bases
			if any(tests for _module, _bases, tests in found.get(base, []))
		)
		self.assertEqual(inheriting, [])
