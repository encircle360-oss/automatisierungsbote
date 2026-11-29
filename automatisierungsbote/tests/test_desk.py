"""What the desk shows of the app on a site: the workspace with its block Über Automatisierungsbote, the sidebar and
the entry on the rail of ERPNext, in English and in German."""

import json
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.desk.desktop import get_desktop_page
from frappe.desk.doctype.dock.dock import resolve_app_dock
from frappe.desk.doctype.sidebar.sidebar import resolve_sidebar
from frappe.tests import IntegrationTestCase
from frappe.utils.change_log import get_versions

from automatisierungsbote import about, about_block

MODULE = "Automatisierungsbote"
READER = "automatisierungsbote-reader@example.com"


def make_user(email: str, roles: list[str]) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": "Reader",
				"send_welcome_email": 0,
				"roles": [{"role": role} for role in roles],
			}
		).insert(ignore_permissions=True)
	return email


@contextmanager
def in_german():
	before = frappe.local.lang
	frappe.local.lang = "de"
	try:
		yield
	finally:
		frappe.local.lang = before


class WorkspaceTest(IntegrationTestCase):
	def test_the_workspace_is_installed_with_the_block(self):
		workspace = frappe.get_doc("Workspace", MODULE)
		self.assertEqual((workspace.module, workspace.public), (MODULE, 1))
		self.assertEqual(
			sorted(row.role for row in workspace.roles),
			["Accounts Manager", "Accounts User", "System Manager"],
		)
		page = get_desktop_page(json.dumps({"name": MODULE, "title": MODULE, "public": 1}))
		self.assertIn(about.BLOCK, [block.label for block in page["custom_blocks"]["items"]])

	def test_the_sidebar_of_the_module_is_installed_and_shown(self):
		sidebar = frappe.get_doc("Sidebar", MODULE)
		self.assertEqual((sidebar.module, sidebar.app, sidebar.standard), (MODULE, "automatisierungsbote", 1))
		resolved = resolve_sidebar(MODULE, frappe.session.user)
		self.assertFalse(resolved.computed)
		self.assertEqual(resolved.header_icon, "automatisierungsbote-soft")
		self.assertEqual(
			[(item["link_type"], item["link_to"], item["label"]) for item in resolved.items],
			[("Workspace", MODULE, _(MODULE)), ("DocType", "Bank Posting Settings", _("Bank Postings"))],
		)

	def test_the_rail_of_erpnext_leads_to_the_sidebar(self):
		rail = resolve_app_dock("erpnext")
		self.assertIn(("Sidebar", MODULE), [(item.get("link_type"), item.get("link_to")) for item in rail])

	def test_the_app_brings_only_the_approved_doctypes(self):
		self.assertEqual(
			sorted(frappe.get_all("DocType", filters={"module": MODULE}, pluck="name")),
			["Bank Posting Settings", "Bank Posting Stop Counterparty"],
		)
		self.assertEqual(frappe.get_all("Custom Field", filters={"module": MODULE}, pluck="name"), [])
		roles = set(frappe.get_all("Role", filters={"name": ["like", "Automatisierungsbote%"]}, pluck="name"))
		self.assertLessEqual(roles, {"Automatisierungsbote Manager", "Automatisierungsbote"})


class AboutBlockTest(IntegrationTestCase):
	def test_the_endpoint_shows_the_installed_version_and_the_links(self):
		markup = about_block.render()
		self.assertIn(f"Automatisierungsbote {get_versions()['automatisierungsbote']['version']}", markup)
		for _label, url in about.links("en"):
			with self.subTest(url=url):
				self.assertIn(f'href="{url}"', markup)
		self.assertIn('href="https://encircle360.com/?ref=automatisierungsbote"', markup)

	def test_the_endpoint_speaks_the_language_of_the_user(self):
		with in_german():
			markup = about_block.render()
		self.assertIn("Automatisierungsbote ist freie Software (AGPL-3.0) der encircle360 GmbH", markup)
		self.assertIn("Ohne Gewähr. Im Aufbau", markup)
		for _label, url in about.links("de"):
			with self.subTest(url=url):
				self.assertIn(f'href="{url}"', markup)

	def test_every_text_of_the_block_reads_in_german_on_the_site(self):
		with in_german():
			translated = {text: _(text) for text in about.TEXTS}
		self.assertEqual([text for text, german in translated.items() if german == text], [])
		self.assertEqual(translated[about.TITLE], about.BLOCK)

	def test_the_block_is_installed_and_open_to_every_user_of_the_desk(self):
		block = frappe.get_doc("Custom HTML Block", about.BLOCK)
		self.assertEqual((block.private, block.roles), (0, []))
		self.assertIn("automatisierungsbote.about_block.render", block.script)
		make_user(READER, ["Accounts User"])
		self.assertTrue(frappe.has_permission("Custom HTML Block", "read", about.BLOCK, user=READER))
