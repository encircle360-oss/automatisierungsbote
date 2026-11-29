"""Steps of the CI job around the Frappe tests: the parts of the app on the site after a migrate, and the site
after the app is removed.

bench execute runs only methods of installed apps, so the steps run from the directory sites of the bench as
`../env/bin/python -m automatisierungsbote.tests.ci <site> <step>`. A step fails with an AssertionError."""

import sys

import frappe

MODULE = "Automatisierungsbote"
BLOCK = "Über Automatisierungsbote"
DOCTYPES = ("Bank Posting Settings", "Bank Posting Stop Counterparty")


def check_the_site_with_the_app():
	"""After install and migrate: each part of the app exists once."""
	assert "automatisierungsbote" in frappe.get_installed_apps()
	assert frappe.db.exists("Module Def", MODULE)
	assert frappe.db.count("Workspace", {"module": MODULE}) == 1
	assert frappe.db.count("Sidebar", {"module": MODULE}) == 1
	assert frappe.db.count("Dock", {"app": "automatisierungsbote"}) == 1
	assert frappe.db.count("Custom HTML Block", {"name": BLOCK}) == 1
	for doctype in DOCTYPES:
		assert frappe.db.get_value("DocType", doctype, "module") == MODULE


def check_the_site_without_the_app():
	"""After bench uninstall-app automatisierungsbote: the module and what hangs on it are gone, the rest works."""
	assert "automatisierungsbote" not in frappe.get_installed_apps()
	assert not frappe.db.exists("Module Def", MODULE)
	assert not frappe.db.exists("Workspace", MODULE)
	assert not frappe.db.exists("Sidebar", MODULE)
	assert not frappe.db.exists("Custom HTML Block", BLOCK)
	assert not frappe.db.exists("Dock Item", {"link_type": "Sidebar", "link_to": MODULE})
	assert not frappe.db.exists("Dock", {"app": "automatisierungsbote"})
	for doctype in DOCTYPES:
		assert not frappe.db.exists("DocType", doctype)

	from frappe.desk.doctype.dock.dock import resolve_app_dock

	rail = resolve_app_dock("erpnext")
	assert ("Sidebar", MODULE) not in [(item.get("link_type"), item.get("link_to")) for item in rail]


def main(site: str, step: str):
	frappe.init(site)
	frappe.connect()
	try:
		{
			"check_the_site_with_the_app": check_the_site_with_the_app,
			"check_the_site_without_the_app": check_the_site_without_the_app,
		}[step]()
	finally:
		frappe.destroy()


if __name__ == "__main__":
	main(*sys.argv[1:])
