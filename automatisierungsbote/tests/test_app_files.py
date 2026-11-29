"""The app as bench installs it, read from the files without a bench: its package data, its version and its hooks."""

import json
import re
import tomllib
from pathlib import Path
from unittest import TestCase

from automatisierungsbote import __version__, hooks

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
MODULE = APP / "automatisierungsbote"
# PEP 440: a release X.Y.Z, or the development version X.Y.Z.devN before it.
VERSION = re.compile(r"\d+\.\d+\.\d+(?:\.dev\d+)?")


class PackageTest(TestCase):
	def setUp(self):
		self.project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

	def test_names_the_app_its_licence_and_the_versions_of_frappe_and_erpnext(self):
		project = self.project["project"]
		self.assertEqual(project["name"], "automatisierungsbote")
		self.assertEqual(project["license"], "AGPL-3.0-or-later")
		self.assertEqual(project["dynamic"], ["version"])
		self.assertEqual(project["requires-python"], ">=3.14")
		self.assertEqual(project["dependencies"], [])
		self.assertEqual(
			self.project["tool"]["bench"]["frappe-dependencies"],
			{"frappe": ">=16.0.0,<17.0.0", "erpnext": ">=16.0.0,<17.0.0"},
		)
		self.assertEqual(self.project["build-system"]["build-backend"], "flit_core.buildapi")

	def test_the_version_is_a_pep_440_version(self):
		self.assertIsNotNone(VERSION.fullmatch(__version__))

	def test_the_package_is_the_only_python_package_of_the_repository(self):
		"""flit builds the package named like the project."""
		packages = sorted(path.parent.name for path in ROOT.glob("*/__init__.py"))
		self.assertEqual(packages, ["automatisierungsbote"])


class HooksTest(TestCase):
	def test_name_the_app_and_need_erpnext(self):
		self.assertEqual((hooks.app_name, hooks.app_title), ("automatisierungsbote", "Automatisierungsbote"))
		self.assertEqual(hooks.app_publisher, "encircle360 GmbH")
		self.assertEqual(hooks.app_license, "AGPL-3.0-or-later")
		self.assertEqual(hooks.required_apps, ["frappe/erpnext"])
		self.assertEqual((APP / "modules.txt").read_text(encoding="utf-8"), "Automatisierungsbote\n")

	def test_the_app_changes_nothing_a_user_sees_beyond_its_own_menu(self):
		"""No document events, no scheduler, no scripts on stock forms, no overrides, no permission hooks."""
		names = {name for name in vars(hooks) if not name.startswith("_")}
		self.assertEqual(
			sorted(
				names
				- {
					"app_name",
					"app_title",
					"app_publisher",
					"app_description",
					"app_email",
					"app_license",
					"required_apps",
					"app_include_icons",
					"fixtures",
					"after_uninstall",
				}
			),
			[],
		)
		self.assertEqual(
			hooks.fixtures,
			[{"dt": "Custom HTML Block", "filters": [["name", "=", "Über Automatisierungsbote"]]}],
		)

	def test_the_app_brings_only_the_approved_doctypes_and_no_custom_field(self):
		"""New DocTypes and custom fields need the maintainer's approval first (AGENTS.md): the settings of the
		accounting pack per company and their stop list are approved."""
		doctypes = {
			json.loads(path.read_text(encoding="utf-8"))["name"]
			for path in (MODULE / "doctype").glob("*/*.json")
		}
		self.assertEqual(doctypes, {"Bank Posting Settings", "Bank Posting Stop Counterparty"})
		for path in APP.rglob("*.json"):
			if path.parent.parent.name == "doctype":
				continue
			with self.subTest(file=str(path.relative_to(APP))):
				content = json.loads(path.read_text(encoding="utf-8"))
				for document in content if isinstance(content, list) else [content]:
					self.assertNotIn(
						document.get("doctype"), {"DocType", "Custom Field", "Property Setter", "Role"}
					)
