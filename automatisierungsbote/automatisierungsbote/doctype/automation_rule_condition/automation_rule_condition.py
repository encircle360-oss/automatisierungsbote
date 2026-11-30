"""Bedingung: one row of the conditions of a rule. The rule checks its rows (automatisierungsbote.records.conditions)."""

from frappe.model.document import Document


class AutomationRuleCondition(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		condition_group: DF.Int
		fact: DF.Autocomplete
		operator: DF.Literal[
			"equals",
			"is not",
			"is one of",
			"is not one of",
			"starts with",
			"ends with",
			"contains",
			"matches pattern",
			"between",
			"greater than",
			"less than",
			"is set",
			"is not set",
		]
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		second_value: DF.Data | None
		value: DF.SmallText | None
	# end: auto-generated types
