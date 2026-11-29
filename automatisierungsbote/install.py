"""What removing the app cleans up beyond what Frappe removes with the module."""

import frappe

from automatisierungsbote.about import BLOCK

APP = "automatisierungsbote"
SIDEBAR = "Automatisierungsbote"


def after_uninstall():
	"""Frappe removes the module with its workspace and sidebar, but deletes the sidebar without its on_trash, which
	would drop the rows of the rail that lead to it; the dock and the block have no module at all."""
	from frappe.desk.doctype.dock.dock import remove_sidebar_rows

	remove_sidebar_rows(SIDEBAR)
	for dock in frappe.get_all("Dock", filters={"app": APP}, pluck="name"):
		frappe.delete_doc("Dock", dock, ignore_permissions=True, force=True)
	if frappe.db.exists("Custom HTML Block", BLOCK):
		frappe.delete_doc("Custom HTML Block", BLOCK, ignore_permissions=True, force=True)
