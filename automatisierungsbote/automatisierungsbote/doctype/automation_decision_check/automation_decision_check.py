"""Prüfung: the result of one check of a decision, written with the decision and never changed."""

from frappe.model.document import Document


class AutomationDecisionCheck(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		check_name: DF.Data | None
		detail: DF.SmallText | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		passed: DF.Check
		reason_code: DF.Data | None
	# end: auto-generated types
