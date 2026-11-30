"""The layout of the package: the core imports neither Frappe nor a pack, a pack imports no Frappe at its top
level, each pack is a package below packs/ that the list of packs names, and the integrations with other apps are
reached only through their hooks and import nothing of those apps."""

import ast
from pathlib import Path
from unittest import TestCase

from automatisierungsbote.packs import PACKS

APP = Path(__file__).resolve().parents[1]
CORE = APP / "core"
PACKS_DIRECTORY = APP / "packs"
INTEGRATIONS = APP / "integrations"
# The modules of the Frappe side that hold no Frappe, so that the tests without a bench reach them completely.
PURE = (*sorted((APP / "records").rglob("*.py")), APP / "site_registry.py", INTEGRATIONS / "contract.py")
# The tests of the integrations, which call them as the other app does.
INTEGRATION_TESTS = ("test_integrations_bankbote.py", "test_integrations_contract.py")


def imported_modules(path: Path) -> set[str]:
	"""Every module a file imports, anywhere in it, by its full dotted name."""
	found = set()
	for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
		if isinstance(node, ast.Import):
			found |= {alias.name for alias in node.names}
		elif isinstance(node, ast.ImportFrom):
			found.add("." * node.level + (node.module or ""))
	return found


def top_level_imports(path: Path) -> set[str]:
	found = set()
	for node in ast.parse(path.read_text(encoding="utf-8")).body:
		if isinstance(node, ast.Import):
			found |= {alias.name for alias in node.names}
		elif isinstance(node, ast.ImportFrom):
			found.add("." * node.level + (node.module or ""))
	return found


def is_frappe(module: str) -> bool:
	return module.split(".")[0] in {"frappe", "erpnext"}


class CoreTest(TestCase):
	def test_the_core_imports_neither_frappe_nor_a_pack_nor_the_rest_of_the_app(self):
		for path in sorted(CORE.rglob("*.py")):
			for module in imported_modules(path):
				with self.subTest(file=path.name, module=module):
					self.assertFalse(is_frappe(module))
					self.assertFalse(module.startswith("."), "relative import")
					if module.startswith("automatisierungsbote"):
						self.assertTrue(module.startswith("automatisierungsbote.core"))


class PureModulesTest(TestCase):
	def test_the_records_and_the_registry_of_the_site_import_no_frappe(self):
		self.assertTrue((APP / "records" / "__init__.py").is_file())
		for path in PURE:
			for module in imported_modules(path):
				with self.subTest(file=str(path.relative_to(APP)), module=module):
					self.assertFalse(is_frappe(module))
					self.assertFalse(module.startswith("."), "relative import")


class PackLayoutTest(TestCase):
	def test_each_package_below_packs_is_a_pack_of_the_list(self):
		packages = sorted(path.parent.name for path in PACKS_DIRECTORY.glob("*/__init__.py"))
		self.assertEqual(packages, sorted(pack.__name__.rsplit(".", 1)[1] for pack in PACKS))

	def test_a_pack_is_named_like_its_package(self):
		for pack in PACKS:
			with self.subTest(pack=pack.__name__):
				self.assertEqual(pack.NAME, pack.__name__.rsplit(".", 1)[1])

	def test_no_pack_imports_frappe_at_its_top_level(self):
		"""A pack is imported to build the registry, also where no Frappe is installed."""
		for path in sorted(PACKS_DIRECTORY.rglob("*.py")):
			for module in top_level_imports(path):
				with self.subTest(file=str(path.relative_to(APP)), module=module):
					self.assertFalse(is_frappe(module))


class IntegrationsTest(TestCase):
	def test_nothing_outside_the_integrations_depends_on_them(self):
		"""The provider for Bankbote is reached only through the hook that names it; no module of the app outside
		integrations/ imports it, so removing it leaves the rest of the app as it is."""
		self.assertTrue((INTEGRATIONS / "bankbote.py").is_file())
		for path in sorted(APP.rglob("*.py")):
			if INTEGRATIONS in path.parents or path.name in INTEGRATION_TESTS:
				continue
			for module in imported_modules(path):
				with self.subTest(file=str(path.relative_to(APP)), module=module):
					self.assertFalse(module.startswith("automatisierungsbote.integrations"))
		named = [
			path.relative_to(APP).as_posix()
			for path in sorted(APP.rglob("*.py"))
			if INTEGRATIONS not in path.parents
			and path.name not in (*INTEGRATION_TESTS, "test_layout.py", "test_app_files.py")
			and "automatisierungsbote.integrations" in path.read_text(encoding="utf-8")
		]
		self.assertEqual(named, ["hooks.py"])

	def test_the_integrations_import_nothing_of_the_other_app(self):
		for path in sorted(INTEGRATIONS.rglob("*.py")):
			for module in imported_modules(path):
				with self.subTest(file=str(path.relative_to(APP)), module=module):
					self.assertNotEqual(module.split(".")[0], "bankbote")
