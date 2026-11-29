"""The block Über Automatisierungsbote for the desk, in the language of the user (the pure part is about.py)."""

import frappe
from frappe import _

from automatisierungsbote import about


@frappe.whitelist()
def render() -> str:
	return about.render(_, language=frappe.local.lang or "en")
