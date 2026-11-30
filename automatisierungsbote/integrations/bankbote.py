"""The provider of interface 1 for the reconciliation workbench of Bankbote: `PROVIDER`, which the hook
`bankbote_reconciliation_providers` names. Bankbote resolves the name when it is installed and calls the provider in
the request of the person logged in; without Bankbote nobody calls it. Nothing here imports Bankbote, and nothing of
this app outside integrations/ imports this module.

Every function runs as the person asking, in the caller's database transaction: it never commits and never rolls
back more than its own savepoints, so that the caller's booking and what the provider records stand or fall together.
Every result is a JSON-serialisable dict with `ok`; a refusal carries a stable reason code and a sentence in the
language of the person (`contract.refusal`), except in `record_manual` and `record_undo`, which raise
`Refused` with the same code and sentence so that the caller rolls back its own booking or undo. The contract is described in docs/en/bankbote-interface.md."""

import traceback
from collections.abc import Iterator
from contextlib import contextmanager, suppress

import frappe
from frappe import _
from frappe.utils import strip_html

from automatisierungsbote import __version__, access, decisions, messages, site_registry
from automatisierungsbote.core.lifecycle import RuleState
from automatisierungsbote.integrations import contract
from automatisierungsbote.records.decisions import (
	confirm_problem,
	document_reference,
	reject_problem,
	subject_problem,
)
from automatisierungsbote.records.decisions import (
	preview_digest as digest_of,
)
from automatisierungsbote.records.values import STATES
from automatisierungsbote.transactions import rollback_to

BANK_TRANSACTION = "Bank Transaction"
PAYMENTS = "Bank Transaction Payments"
DECISION = "Automation Decision"
RULE = "Automation Rule"
RULE_DRAFT = "automatisierungsbote_rule_draft"
PROPOSAL_ROW = "automatisierungsbote_proposal_row"
NOT_SHOWN_TITLE = "Automatisierungsbote proposal for Bankbote not shown: {0}"
"""The title of the Error Log of a proposal that cannot be shown, with the name of its decision."""


class Refused(frappe.ValidationError):
	"""What `record_manual` or `record_undo` cannot record: `reason` is the reason code, the message its
	sentence."""

	def __init__(self, reason: str, message: str) -> None:
		super().__init__(message)
		self.reason = reason


def _message(reason: str, *values: object) -> str:
	return _(messages.PROVIDER_REFUSALS[reason]).format(*values)


def _refused(reason: str, *values: object) -> dict[str, object]:
	return contract.refusal(reason, _message(reason, *values))


def _refusal(reason: str, *values: object) -> Refused:
	return Refused(reason, _message(reason, *values))


def _plain(error: Exception) -> str:
	return strip_html(str(error)).strip()


@contextmanager
def _quiet() -> Iterator[None]:
	"""Drops the messages a refused call left for the desk: the refusal says it to the caller instead."""
	log = frappe.local.message_log
	count = len(log)
	try:
		yield
	except Exception:
		del log[count:]
		raise


def _cause(error: Exception) -> str:
	"""The class of an error and where it was raised, without its message, which may carry values of the case."""
	frames = traceback.extract_tb(error.__traceback__)
	return "\n".join(
		[type(error).__name__, *(f"{frame.filename}:{frame.lineno} in {frame.name}" for frame in frames)]
	)


def _named(value: object) -> bool:
	return isinstance(value, str) and bool(value.strip())


def _may(ptype: str, doctype: str, name: str) -> bool:
	return bool(frappe.has_permission(doctype, ptype, doc=name))


def _readable_decision(decision: str, *, lock: bool = False):
	"""The decision, when it exists and the person may read it; with `lock`, locked for the rest of the request."""
	if not frappe.db.get_value(DECISION, decision, "name", for_update=lock) or not _may(
		"read", DECISION, decision
	):
		return None
	return frappe.get_doc(DECISION, decision)


def _rule_released(doc) -> bool:
	if not doc.rule:
		return False
	state, content_hash = frappe.db.get_value(RULE, doc.rule, ["state", "content_hash"]) or (None, None)
	return state == STATES[RuleState.RELEASED] and content_hash == doc.rule_hash


def _rule_of(doc) -> dict[str, object]:
	"""The rule version a decision rests on, read from its document; what the decision stored of it where the document
	is gone; and nothing for a decision on which several rules match, which names no single rule."""
	if not doc.rule:
		return contract.rule_view(None)
	found = frappe.db.get_value(RULE, doc.rule, ["rule_key", "version", "title"], as_dict=True)
	if not found:
		return contract.rule_view({"name": doc.rule, "key": doc.rule_key, "version": doc.rule_version})
	return contract.rule_view(
		{"name": doc.rule, "key": found.rule_key, "version": found.version, "title": found.title}
	)


def _writable_row(bank_transaction: object) -> str:
	"""The Bank Transaction, locked for the rest of the request, when it exists and the person may read and write it;
	raises Refused otherwise."""
	if not _named(bank_transaction):
		raise _refusal("invalid_input") from None
	row: str = bank_transaction  # type: ignore[assignment]
	if not frappe.db.get_value(BANK_TRANSACTION, row, "name", for_update=True) or not _may(
		"read", BANK_TRANSACTION, row
	):
		raise _refusal("row_not_found") from None
	if not _may("write", BANK_TRANSACTION, row):
		raise _refusal("row_not_writable") from None
	return row


def _voucher(result: object) -> tuple[str, str]:
	"""The document type and name of the voucher a call names; raises Refused for anything else."""
	try:
		return document_reference(result)
	except ValueError:
		raise _refusal("result_invalid") from None


def _permission(reason: str | None) -> dict[str, object]:
	return contract.permission(reason, _message(reason) if reason else None)


class Provider:
	"""Interface 1: describe, proposals, confirm, reject, record_manual, record_undo and rule_draft."""

	interface = contract.INTERFACE

	def describe(self) -> dict[str, object]:
		"""The app, its version, the interface it speaks and the functions it offers."""
		return contract.description(__version__)

	def proposals(self, bank_transactions: object) -> dict[str, object]:
		"""For each named Bank Transaction the person may read, the proposal of a rule that waits for a person, in its
		readable form, or None; a row the person may not read, or that does not exist, is left out. At most
		ROW_LIMIT names. A proposal that cannot be shown is answered as such, and its cause goes to the Error Log;
		apart from that it reads only."""
		names, problem = contract.row_names(bank_transactions)
		if problem:
			return _refused(problem, contract.ROW_LIMIT)
		readable = [
			name
			for name in names
			if frappe.db.exists(BANK_TRANSACTION, name) and _may("read", BANK_TRANSACTION, name)
		]
		found = decisions.open_proposals_of(BANK_TRANSACTION, readable)
		visible = (
			set(
				frappe.get_list(
					DECISION, filters={"name": ["in", list(found.values())]}, pluck="name", limit=0
				)
			)
			if found
			else set()
		)
		reviewing = access.reviewing()
		return {
			"ok": True,
			"rows": {
				name: self._shown(found[name], name, reviewing) if found.get(name) in visible else None
				for name in readable
			},
		}

	def _shown(self, decision: str, row: str, reviewing: bool) -> dict[str, object]:
		"""The proposal of one row; one that cannot be shown is logged with its cause and answered as such, so that
		the other rows of the call keep theirs. Only a failure that ended the whole transaction is raised."""
		log = frappe.local.message_log
		count = len(log)
		frappe.db.savepoint(PROPOSAL_ROW)
		try:
			return self._proposal(decision, reviewing)
		except Exception as error:
			del log[count:]
			if not rollback_to(PROPOSAL_ROW):
				raise
			with suppress(Exception):
				frappe.log_error(
					title=NOT_SHOWN_TITLE.format(decision),
					message=_cause(error),
					reference_doctype=DECISION,
					reference_name=decision,
				)
			return contract.not_shown(decision, row, _message(contract.NOT_SHOWN, decision))

	def _proposal(self, decision: str, reviewing: bool) -> dict[str, object]:
		doc = frappe.get_doc(DECISION, decision)
		fields = doc.as_dict()
		confirm = contract.confirm_reason(
			reviewing=reviewing, problem=confirm_problem(fields), released=_rule_released(doc)
		)
		return {
			"decision": doc.name,
			"bank_transaction": doc.subject,
			"generation": doc.generation,
			"rule": _rule_of(doc),
			"preview_digest": digest_of(fields),
			"shown": True,
			**contract.proposal_view(decisions.presentation(decision)),
			"actions": {
				"confirm": _permission(confirm),
				"reject": _permission(None if reviewing else "role_missing"),
			},
		}

	def confirm(self, decision: object, preview_digest: object) -> dict[str, object]:
		"""Posts the voucher of an open proposal through the app's own confirmation, as the acting user of the
		company, exactly as it was shown: refused unless the digest of the stored preview is `preview_digest`.
		Needs the role Automatisierungsbote Reviewer or Automatisierungsbote Manager."""
		if not _named(decision) or not isinstance(preview_digest, str):
			return _refused("invalid_input")
		if not access.reviewing():
			return _refused("role_missing")
		doc = _readable_decision(decision, lock=True)  # type: ignore[arg-type]
		if doc is None:
			return _refused("decision_not_found")
		fields = doc.as_dict()
		problem = confirm_problem(fields) or subject_problem(
			fields, decisions.decisions_of(doc.subject_type, doc.subject, lock=True)
		)
		if problem:
			return _refused(problem)
		if digest_of(fields) != preview_digest:
			return _refused("preview_changed")
		if not _rule_released(doc):
			return _refused("rule_not_released")
		try:
			with _quiet():
				decisions.confirm(doc.name)
		except frappe.ValidationError as error:
			return _refused("confirmation_failed", _plain(error))
		doc.reload()
		return {
			"ok": True,
			"decision": doc.name,
			"voucher": {"doctype": doc.result_type, "name": doc.result_document},
		}

	def reject(self, decision: object, reason: object) -> dict[str, object]:
		"""Rejects an open proposal with the person's reason through the app's own rejection; nothing is posted.
		Needs the role Automatisierungsbote Reviewer or Automatisierungsbote Manager."""
		if not _named(decision):
			return _refused("invalid_input")
		if not access.reviewing():
			return _refused("role_missing")
		doc = _readable_decision(decision, lock=True)  # type: ignore[arg-type]
		if doc is None:
			return _refused("decision_not_found")
		problem = reject_problem(doc.as_dict())
		if problem:
			return _refused(problem)
		if not _named(reason):
			return _refused("reason_missing")
		decisions.reject(doc.name, reason)  # type: ignore[arg-type]
		return {"ok": True, "decision": doc.name}

	def record_manual(self, bank_transaction: object, result: object, shown: object) -> dict[str, object]:
		"""Records that the person posted or assigned the voucher `result` for the row by hand, with what the person
		was shown, as a decision by hand; an open proposal of the row is closed by it in the same step. The voucher
		must be submitted, readable by the person and reconciled with the row, and the person must be allowed to
		write the row. The same voucher again returns the decision that records it. Raises Refused for whatever it
		cannot record, so that the caller rolls back its booking."""
		row = _writable_row(bank_transaction)
		doctype, name = _voucher(result)
		if (
			not frappe.db.exists("DocType", doctype)
			or not frappe.db.exists(doctype, name)
			or frappe.db.get_value(doctype, name, "docstatus") != 1
			or not _may("read", doctype, name)
		):
			raise _refusal("voucher_not_found") from None
		reconciled = {
			"parenttype": BANK_TRANSACTION,
			"parent": row,
			"payment_document": doctype,
			"payment_entry": name,
		}
		if not frappe.db.exists(PAYMENTS, reconciled):
			raise _refusal("voucher_not_on_row") from None
		try:
			decision, created = decisions.record_by_hand(BANK_TRANSACTION, row, (doctype, name), shown)
		except decisions.DecisionExists:
			raise _refusal("recorded_meanwhile") from None
		except ValueError as error:
			raise _refusal("shown_invalid", str(error)) from None
		return {"ok": True, "decision": decision, "created": created}

	def record_undo(self, bank_transaction: object, result: object, reason: object) -> dict[str, object]:
		"""Records that the person undid, where it was posted, the voucher `result` that a decision by hand records for
		the row, with the person's reason: the voucher must be cancelled, deleted or no longer reconciled with the row,
		and the person must be allowed to read and write the row. The decision keeps its canonical form and is marked
		undone by the person, now, with the reason; the row is then open for the engine again. A second call for the
		same voucher returns the decision as it is. Raises Refused for whatever it cannot record, so that the caller
		rolls back its undo."""
		row = _writable_row(bank_transaction)
		doctype, name = _voucher(result)
		if not _named(reason):
			raise _refusal("reason_missing") from None
		if not frappe.db.exists("DocType", doctype):
			raise _refusal("voucher_not_found") from None
		exists = bool(frappe.db.exists(doctype, name))
		if exists and not _may("read", doctype, name):
			raise _refusal("voucher_not_found") from None
		reconciled = {
			"parenttype": BANK_TRANSACTION,
			"parent": row,
			"payment_document": doctype,
			"payment_entry": name,
		}
		if (
			exists
			and frappe.db.get_value(doctype, name, "docstatus") != 2
			and frappe.db.exists(PAYMENTS, reconciled)
		):
			raise _refusal("voucher_still_on_row") from None
		try:
			decision, recorded = decisions.undo_by_hand(BANK_TRANSACTION, row, (doctype, name), reason)  # type: ignore[arg-type]
		except decisions.NotRecordedByHand:
			raise _refusal("not_recorded_by_hand") from None
		return {"ok": True, "decision": decision, "recorded": recorded}

	def rule_draft(self, decision: object) -> dict[str, object]:
		"""Saves a draft of a rule of the decision's company made from a decision on which no rule matched, or whose
		row a person posted, such as a decision by hand, through the app's own drafting: in the mode Shadow, with
		conditions on the facts that identify the row and the action the posted voucher suggests. Returns its name
		and the notes for the person. Needs the role Automatisierungsbote Reviewer or Automatisierungsbote Manager and
		the right to create rules of the company; only a manager releases the draft."""
		if not _named(decision):
			return _refused("invalid_input")
		if not access.reviewing():
			return _refused("role_missing")
		doc = _readable_decision(decision)  # type: ignore[arg-type]
		if doc is None:
			return _refused("decision_not_found")
		probe = frappe.new_doc(RULE)
		probe.company = doc.company
		if not frappe.has_permission(RULE, "create", doc=probe):
			return _refused("rule_not_permitted")
		if not decisions.rule_from_decision(doc):
			return _refused("rule_draft_refused")
		if not site_registry.registry().triggers_of(doc.subject_type):
			return _refused("no_trigger")
		draft = decisions.rule_draft(doc.name)
		if not draft["fields"]["action"]:
			return _refused("no_action")
		rule = frappe.get_doc(
			{
				"doctype": RULE,
				**draft["fields"],
				"title": _(messages.RULE_DRAFT_TITLE).format(doc.name),
				"conditions": draft["conditions"],
			}
		)
		frappe.db.savepoint(RULE_DRAFT)
		try:
			with _quiet():
				rule.insert()
		except frappe.ValidationError as error:
			frappe.db.rollback(save_point=RULE_DRAFT)
			return _refused("draft_invalid", _plain(error))
		return {"ok": True, "rule": rule.name, "notes": list(draft["notes"])}


PROVIDER = Provider()
"""The provider the hook names."""
