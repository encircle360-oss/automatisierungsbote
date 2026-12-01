"""Draft actions as pure decisions: the state of a draft, whether a person changed it, and what the engine does with
the draft an earlier evaluation of a case made.

An action that works on a draft (`registry.Draft`) makes a document nobody has submitted yet. The engine has to know
three things about such a document without a field of its own: whether it still exists, in which docstatus it is,
and whether a person changed it. The last one is read from who saved the draft last: the engine saves it as the
acting user of the company, so a draft that someone else saved last has been worked on by a person, and the engine
leaves it as it is. When the editor is not known, the draft counts as changed, because a draft that may hold a
person's corrections is never overwritten."""

from dataclasses import dataclass
from enum import StrEnum

from automatisierungsbote.core.results import Reason

DRAFT_CHANGED = "draft_changed"
DRAFT_SUBMITTED = "draft_submitted"
DRAFT_DELETED = "draft_deleted"
DRAFT_CANCELLED = "draft_cancelled"


class DraftState(StrEnum):
	"""Where a draft the engine made stands."""

	GONE = "gone"
	OPEN = "open"
	SUBMITTED = "submitted"
	CANCELLED = "cancelled"


class Step(StrEnum):
	"""What the engine does with the draft of a case it evaluates again."""

	CREATE = "create"
	REFRESH = "refresh"
	KEEP = "keep"
	STOP = "stop"


@dataclass(frozen=True)
class Plan:
	"""A step and, for a step that leaves the draft as it is, the reason the decision gives."""

	step: Step
	reason: Reason | None = None


def state_of(exists: bool, docstatus: object) -> DraftState:
	"""The state of a draft from whether the document exists and its docstatus."""
	if not exists:
		return DraftState.GONE
	if docstatus == 1:
		return DraftState.SUBMITTED
	if docstatus == 2:
		return DraftState.CANCELLED
	return DraftState.OPEN


def changed_by_person(modified_by: object, acting_user: str) -> bool:
	"""Whether somebody other than the acting user saved the draft last, or nobody can say who did."""
	return not modified_by or modified_by != acting_user


def plan(state: DraftState | None, *, changed: bool) -> Plan:
	"""What to do with the draft an earlier evaluation of the case made, `state` being None when there is none.

	A case without a draft, and one whose draft was deleted or cancelled, gets a new one. An open draft nobody changed
	is prepared again in place, so that the case never has two drafts. An open draft a person changed stays exactly as
	it is, and nothing is submitted; a draft that was submitted is left alone."""
	if state == DraftState.OPEN:
		return Plan(Step.KEEP, Reason(DRAFT_CHANGED)) if changed else Plan(Step.REFRESH)
	if state == DraftState.SUBMITTED:
		return Plan(Step.STOP, Reason(DRAFT_SUBMITTED))
	return Plan(Step.CREATE)


def discards(state: DraftState, *, changed: bool) -> bool:
	"""Whether a draft is removed when its decision is settled another way: only an open draft nobody changed, which
	holds nothing a person did."""
	return state == DraftState.OPEN and not changed


def rejection(state: DraftState) -> str | None:
	"""The code under which a decision records that its draft was deleted or cancelled, which counts as the person's
	rejection; None for a draft that stands."""
	if state == DraftState.GONE:
		return DRAFT_DELETED
	if state == DraftState.CANCELLED:
		return DRAFT_CANCELLED
	return None
