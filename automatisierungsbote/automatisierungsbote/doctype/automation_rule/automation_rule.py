"""Regel: one version of a rule, named by its key and version, such as `bank.fees-v2`.

A draft is written in the form and checked whenever it is saved. Submitting it releases it, after the checks of the
core. A released version keeps its content: Frappe refuses a change of any field after the submit except the state
and the mode, and those two change only inside the guard that the actions of automatisierungsbote.rules open, which
compares the content before and after once more. Each such change stores its reason in the field Reason for the
Last Change, so that the Version log of the rule carries every reason with who gave it and when. A released version is never cancelled or deleted; it is retired."""

import frappe
from frappe import _
from frappe.model.document import Document

from automatisierungsbote import messages, rules
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.rules import rule_hash
from automatisierungsbote.guard import is_writing
from automatisierungsbote.records.values import MODES, STATES, StoredValueError, from_stored


class AutomationRule(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from automatisierungsbote.automatisierungsbote.doctype.automation_rule_condition.automation_rule_condition import (
			AutomationRuleCondition,
		)

		action: DF.Autocomplete
		amended_from: DF.Link | None
		answer_as: DF.Data | None
		change_reason: DF.SmallText | None
		checks: DF.SmallText | None
		company: DF.Link
		conditions: DF.Table[AutomationRuleCondition]
		content_hash: DF.Data | None
		mode: DF.Literal["Off", "Shadow", "Proposal", "Automatic"]
		parameters: DF.Code | None
		prompt_template: DF.Autocomplete | None
		rule_key: DF.Data
		rule_trigger: DF.Autocomplete
		state: DF.Literal["Draft", "Released", "Suspended", "Retired"]
		template_version: DF.Int
		title: DF.Data
		version: DF.Int
	# end: auto-generated types

	def before_insert(self) -> None:
		self.state = STATES[RuleState.DRAFT]
		self.change_reason = None
		if not is_writing():
			if frappe.db.exists("Automation Rule", {"rule_key": self.rule_key}):
				frappe.throw(_(messages.KEY_TAKEN).format(frappe.bold(self.rule_key)))
			self.version = 1
		try:
			mode = from_stored(MODES, self.mode or MODES[Mode.SHADOW])
		except StoredValueError:
			mode = Mode.AUTOMATIC
		if mode == Mode.AUTOMATIC:
			frappe.throw(_(messages.NEW_NOT_AUTOMATIC))

	def autoname(self) -> None:
		self.name = rules.expected_name(self)

	def validate(self) -> None:
		if self.name != rules.expected_name(self):
			frappe.throw(_(messages.NAME_MISMATCH).format(rules.expected_name(self)))
		before = None if self.is_new() else self.get_doc_before_save()
		if before is not None and not is_writing():
			if before.state != STATES[RuleState.DRAFT]:
				frappe.throw(_(messages.NOT_A_DRAFT))
			if (before.state, before.mode, before.change_reason) != (
				self.state,
				self.mode,
				self.change_reason,
			):
				frappe.throw(_(messages.USE_THE_ACTIONS))
		if not is_writing():
			self.content_hash = rule_hash(rules.core_rule(self))

	def before_submit(self) -> None:
		rules.release(self)

	def on_submit(self) -> None:
		rules.retire_previous(self)

	def before_update_after_submit(self) -> None:
		before = self.get_doc_before_save()
		if not is_writing():
			frappe.throw(_(messages.USE_THE_ACTIONS))
		if before is None or rules.content_snapshot(before) != rules.content_snapshot(self):
			frappe.throw(_(messages.CONTENT_CHANGED))

	def before_print(self, settings=None) -> None:
		"""The content of the print format Rule Sheet, which only lays it out."""
		from automatisierungsbote import reports

		self.rule_sheet = reports.sheet_of(self)

	def before_cancel(self) -> None:
		frappe.throw(_(messages.CANNOT_CANCEL))

	def on_trash(self) -> None:
		if self.docstatus != 0 or self.state != STATES[RuleState.DRAFT]:
			frappe.throw(_(messages.CANNOT_DELETE))
