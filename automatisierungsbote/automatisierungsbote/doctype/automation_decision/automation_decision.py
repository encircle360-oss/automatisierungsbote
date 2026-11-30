"""Entscheidung: the log of one evaluation of one document, as the core decided it, and what a person did with it.

Only the app writes a decision (automatisierungsbote.decisions, inside automatisierungsbote.guard.writing): every
other insert or save is refused here, whoever makes it and however, through the desk, REST,
frappe.client.set_value or Data Import, the Administrator included. A decision is not deleted while the document it
is about or the document it created exists; Frappe in turn refuses to delete those while the decision links them.
There is one decision per document and evaluation, held by a unique index of the database. Its canonical form and
digest are written with it and never changed, so that automatisierungsbote.decisions.verify can check it."""

import frappe
from frappe import _
from frappe.model.document import Document

from automatisierungsbote import messages
from automatisierungsbote.guard import is_writing

UNIQUE = "unique_subject_generation"
# The decision as the core made it: written by the insert and never again, not even by the app.
WRITTEN_ONCE = ("canonical_json", "digest")


class AutomationDecision(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from automatisierungsbote.automatisierungsbote.doctype.automation_decision_check.automation_decision_check import (
			AutomationDecisionCheck,
		)

		canonical_json: DF.Code | None
		checks: DF.Table[AutomationDecisionCheck]
		company: DF.Link | None
		compared_at: DF.Datetime | None
		compared_document: DF.Data | None
		compared_type: DF.Link | None
		comparison_basis: DF.Data | None
		digest: DF.Data | None
		duration_ms: DF.Int
		executed: DF.Check
		facts: DF.Code | None
		facts_sent: DF.Code | None
		generation: DF.Int
		mode: DF.Literal["Off", "Shadow", "Proposal", "Automatic"]
		model: DF.Data | None
		model_answer: DF.Literal["", "Valid", "No Answer"]
		origin: DF.Literal["Rule", "Person"]
		outcome: DF.Literal["Certain", "Proposal", "Candidate", "None"]
		preview: DF.Code | None
		prompt_template: DF.Data | None
		raw_answer: DF.Code | None
		reasons: DF.Code | None
		result_document: DF.DynamicLink | None
		result_type: DF.Link | None
		review: DF.Literal["", "Confirmed", "Changed", "Rejected"]
		review_reason: DF.SmallText | None
		review_values: DF.Code | None
		reviewed_at: DF.Datetime | None
		reviewed_by: DF.Link | None
		rule: DF.Link | None
		rule_hash: DF.Data | None
		rule_key: DF.Data | None
		rule_version: DF.Int
		shadow_agreement: DF.Literal["Unknown", "Agreed", "Disagreed"]
		subject: DF.DynamicLink | None
		subject_type: DF.Link | None
		template_version: DF.Int
		undo_reason: DF.SmallText | None
		undone_at: DF.Datetime | None
		undone_by: DF.Link | None
	# end: auto-generated types

	def before_insert(self) -> None:
		self.refuse_unless_the_app_writes()

	def validate(self) -> None:
		self.refuse_unless_the_app_writes()
		before = None if self.is_new() else self.get_doc_before_save()
		if before is not None and any(before.get(name) != self.get(name) for name in WRITTEN_ONCE):
			frappe.throw(_(messages.WRITTEN_ONCE))

	def refuse_unless_the_app_writes(self) -> None:
		if not is_writing():
			frappe.throw(_(messages.ONLY_THE_APP))

	def on_trash(self) -> None:
		for doctype, name in ((self.subject_type, self.subject), (self.result_type, self.result_document)):
			if doctype and name and frappe.db.exists("DocType", doctype) and frappe.db.exists(doctype, name):
				frappe.throw(_(messages.KEEP_DECISION))


def on_doctype_update() -> None:
	frappe.db.add_unique(
		"Automation Decision", ["subject_type", "subject", "generation"], constraint_name=UNIQUE
	)
