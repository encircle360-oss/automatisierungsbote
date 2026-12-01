"""Draft actions without Frappe: the declaration of a draft on an action, the field differences a comparer may return,
the state of a draft and what the engine does with it, and what a decision records when its draft was submitted,
deleted or cancelled."""

import json
from datetime import datetime
from unittest import TestCase

from automatisierungsbote.core import drafts
from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.core.registry import Action, Comparer, Draft, InvalidEntry
from automatisierungsbote.core.results import Agreement, Comparison, FieldDifference, InvalidResult, Reason
from automatisierungsbote.records import decisions as records

MOMENT = datetime(2026, 12, 2, 10, 30)
LATER = datetime(2026, 12, 3, 9, 0)


def build(facts, parameters):
	return {}


def execute(preview):
	return {"doctype": "ToDo", "name": "a"}


def undo(reference, reason):
	return None


def prepare(preview, existing):
	return {"doctype": "ToDo", "name": "a"}


def submit(reference):
	return reference


def discard(reference, reason):
	return None


def compare(document, preview):
	return Comparison(Agreement.PENDING, Reason("nothing_done_yet"))


class DraftDeclarationTest(TestCase):
	def test_a_draft_is_prepared_submitted_and_discarded(self):
		draft = Draft(prepare, submit, discard)
		self.assertEqual((draft.prepare, draft.submit, draft.discard), (prepare, submit, discard))

	def test_a_draft_needs_three_callables(self):
		for field in ("prepare", "submit", "discard"):
			with self.subTest(field=field):
				values = {"prepare": prepare, "submit": submit, "discard": discard, field: "no"}
				with self.assertRaises(InvalidEntry):
					Draft(**values)

	def test_an_action_has_no_draft_unless_it_declares_one(self):
		self.assertIsNone(Action("todo.make", build, execute, undo).draft)

	def test_an_action_may_declare_a_draft(self):
		draft = Draft(prepare, submit, discard)
		self.assertIs(Action("todo.make", build, execute, undo, draft=draft).draft, draft)

	def test_the_draft_of_an_action_is_a_draft(self):
		with self.assertRaises(InvalidEntry):
			Action("todo.make", build, execute, undo, draft=prepare)

	def test_an_action_with_a_draft_is_compared(self):
		with self.assertRaises(InvalidEntry):
			Action("todo.make", build, execute, undo, compared=False, draft=Draft(prepare, submit, discard))

	def test_a_comparer_may_compare_a_submitted_draft(self):
		comparer = Comparer("todo.compared", "todo.saved", compare, compare_draft=compare)
		self.assertIs(comparer.compare_draft, compare)
		self.assertIsNone(Comparer("todo.compared", "todo.saved", compare).compare_draft)

	def test_the_comparison_of_a_draft_is_a_function(self):
		with self.assertRaises(InvalidEntry):
			Comparer("todo.compared", "todo.saved", compare, compare_draft="no")


class FieldDifferenceTest(TestCase):
	def test_a_difference_names_a_field_and_both_values(self):
		difference = FieldDifference("bill_no", "RE-1", "RE-2")
		self.assertEqual(
			(difference.field, difference.proposed, difference.submitted), ("bill_no", "RE-1", "RE-2")
		)

	def test_a_value_may_be_empty(self):
		self.assertEqual(FieldDifference("remarks", "", "paid").proposed, "")

	def test_a_difference_is_well_formed(self):
		for values in (("", "a", "b"), ("  ", "a", "b"), ("f", 1, "b"), ("f", "a", None), (None, "a", "b")):
			with self.subTest(values=values), self.assertRaises(InvalidResult):
				FieldDifference(*values)

	def test_a_comparison_has_no_differences_by_default(self):
		self.assertEqual(Comparison(Agreement.AGREED, Reason("same"), ("ToDo", "a")).differences, ())

	def test_a_disagreement_may_name_the_fields_that_differ(self):
		difference = FieldDifference("bill_no", "RE-1", "RE-2")
		comparison = Comparison(
			Agreement.DISAGREED, Reason("fields_differ"), ("ToDo", "a"), differences=(difference,)
		)
		self.assertEqual(comparison.differences, (difference,))

	def test_differences_are_a_tuple_of_differences(self):
		for value in ([FieldDifference("f", "a", "b")], (("f", "a", "b"),), "f"):
			with self.subTest(value=value), self.assertRaises(InvalidResult):
				Comparison(Agreement.DISAGREED, Reason("x"), ("ToDo", "a"), differences=value)

	def test_only_a_disagreement_has_differences(self):
		difference = FieldDifference("f", "a", "b")
		for agreement, compared in ((Agreement.AGREED, ("ToDo", "a")), (Agreement.PENDING, None)):
			with self.subTest(agreement=agreement), self.assertRaises(InvalidResult):
				Comparison(agreement, Reason("x"), compared, differences=(difference,))


class StateTest(TestCase):
	def test_a_draft_that_does_not_exist_is_gone(self):
		self.assertEqual(drafts.state_of(False, None), drafts.DraftState.GONE)

	def test_the_state_follows_the_docstatus(self):
		for docstatus, state in (
			(0, drafts.DraftState.OPEN),
			(1, drafts.DraftState.SUBMITTED),
			(2, drafts.DraftState.CANCELLED),
		):
			with self.subTest(docstatus=docstatus):
				self.assertEqual(drafts.state_of(True, docstatus), state)

	def test_a_document_without_a_docstatus_is_open(self):
		self.assertEqual(drafts.state_of(True, None), drafts.DraftState.OPEN)

	def test_a_person_changed_a_draft_the_engine_did_not_save_last(self):
		self.assertFalse(drafts.changed_by_person("engine@example.com", "engine@example.com"))
		self.assertTrue(drafts.changed_by_person("anna@example.com", "engine@example.com"))

	def test_a_draft_without_a_known_last_editor_counts_as_changed(self):
		self.assertTrue(drafts.changed_by_person(None, "engine@example.com"))
		self.assertTrue(drafts.changed_by_person("", "engine@example.com"))


class PlanTest(TestCase):
	def test_a_case_without_a_draft_gets_one(self):
		self.assertEqual(drafts.plan(None, changed=False), drafts.Plan(drafts.Step.CREATE))

	def test_a_draft_that_is_gone_or_cancelled_is_made_again(self):
		for state in (drafts.DraftState.GONE, drafts.DraftState.CANCELLED):
			with self.subTest(state=state):
				self.assertEqual(drafts.plan(state, changed=True).step, drafts.Step.CREATE)

	def test_an_open_draft_nobody_changed_is_prepared_again_in_place(self):
		self.assertEqual(drafts.plan(drafts.DraftState.OPEN, changed=False), drafts.Plan(drafts.Step.REFRESH))

	def test_an_open_draft_a_person_changed_is_kept_as_it_is(self):
		plan = drafts.plan(drafts.DraftState.OPEN, changed=True)
		self.assertEqual(plan, drafts.Plan(drafts.Step.KEEP, Reason("draft_changed")))

	def test_a_submitted_draft_is_not_touched(self):
		plan = drafts.plan(drafts.DraftState.SUBMITTED, changed=False)
		self.assertEqual(plan, drafts.Plan(drafts.Step.STOP, Reason("draft_submitted")))

	def test_a_plan_without_a_reason_has_none(self):
		self.assertIsNone(drafts.Plan(drafts.Step.CREATE).reason)


class ReleaseTest(TestCase):
	def test_only_an_open_draft_nobody_changed_is_discarded(self):
		self.assertTrue(drafts.discards(drafts.DraftState.OPEN, changed=False))
		self.assertFalse(drafts.discards(drafts.DraftState.OPEN, changed=True))

	def test_nothing_else_is_discarded(self):
		for state in (drafts.DraftState.GONE, drafts.DraftState.SUBMITTED, drafts.DraftState.CANCELLED):
			with self.subTest(state=state):
				self.assertFalse(drafts.discards(state, changed=False))


class RejectionTest(TestCase):
	def test_a_deleted_or_cancelled_draft_counts_as_rejected(self):
		self.assertEqual(drafts.rejection(drafts.DraftState.GONE), "draft_deleted")
		self.assertEqual(drafts.rejection(drafts.DraftState.CANCELLED), "draft_cancelled")

	def test_an_open_or_submitted_draft_is_not_rejected(self):
		self.assertIsNone(drafts.rejection(drafts.DraftState.OPEN))
		self.assertIsNone(drafts.rejection(drafts.DraftState.SUBMITTED))


def row(**changes) -> dict:
	fields = {
		"mode": "Proposal",
		"executed": 0,
		"review": None,
		"shadow_agreement": None,
		"compared_type": "ToDo",
		"compared_document": "a",
	}
	return fields | changes


class DraftOfTest(TestCase):
	def test_an_open_proposal_that_names_a_document_has_that_draft(self):
		self.assertEqual(records.draft_of(row()), ("ToDo", "a"))

	def test_a_decision_without_a_named_document_has_no_draft(self):
		self.assertIsNone(records.draft_of(row(compared_type=None)))
		self.assertIsNone(records.draft_of(row(compared_document="")))

	def test_only_a_proposal_that_is_still_waiting_has_a_draft(self):
		for changes in (
			{"mode": "Shadow"},
			{"mode": "Automatic"},
			{"executed": 1},
			{"review": "Rejected"},
			{"shadow_agreement": "Agreed"},
			{"shadow_agreement": "Disagreed"},
		):
			with self.subTest(changes=changes):
				self.assertIsNone(records.draft_of(row(**changes)))

	def test_a_decision_not_compared_yet_may_say_unknown(self):
		self.assertEqual(records.draft_of(row(shadow_agreement="Unknown")), ("ToDo", "a"))
		self.assertEqual(records.draft_of(row(shadow_agreement="")), ("ToDo", "a"))


class SubmissionTest(TestCase):
	def test_a_draft_submitted_as_proposed_is_confirmed_and_agrees(self):
		comparison = Comparison(Agreement.AGREED, Reason("draft_same"), ("ToDo", "a"))
		self.assertEqual(
			records.draft_submission(comparison, ("ToDo", "a"), by="anna@example.com", at=MOMENT, now=LATER),
			{
				"executed": 1,
				"result_type": "ToDo",
				"result_document": "a",
				"review": "Confirmed",
				"reviewed_by": "anna@example.com",
				"reviewed_at": MOMENT,
				"shadow_agreement": "Agreed",
				"comparison_basis": "draft_same",
				"compared_type": "ToDo",
				"compared_document": "a",
				"compared_at": LATER,
			},
		)

	def test_a_draft_submitted_with_changes_is_changed_and_names_the_fields(self):
		differences = (FieldDifference("bill_no", "RE-1", "RE-2"), FieldDifference("remarks", "", "paid"))
		comparison = Comparison(
			Agreement.DISAGREED, Reason("draft_differs"), ("ToDo", "a"), differences=differences
		)
		values = records.draft_submission(
			comparison, ("ToDo", "a"), by="anna@example.com", at=MOMENT, now=LATER
		)
		self.assertEqual(values["review"], "Changed")
		self.assertEqual(values["shadow_agreement"], "Disagreed")
		self.assertEqual(values["comparison_basis"], "draft_differs")
		self.assertEqual(
			json.loads(values["review_values"]),
			{
				"differences": [
					{"field": "bill_no", "proposed": "RE-1", "submitted": "RE-2"},
					{"field": "remarks", "proposed": "", "submitted": "paid"},
				]
			},
		)
		self.assertEqual(values["review_values"], canonical_json(json.loads(values["review_values"])))

	def test_a_disagreement_without_fields_records_none(self):
		comparison = Comparison(Agreement.DISAGREED, Reason("draft_differs"), ("ToDo", "a"))
		values = records.draft_submission(
			comparison, ("ToDo", "a"), by="anna@example.com", at=MOMENT, now=LATER
		)
		self.assertEqual(values["review"], "Changed")
		self.assertNotIn("review_values", values)

	def test_a_draft_no_comparer_can_judge_is_confirmed_without_a_comparison(self):
		values = records.draft_submission(None, ("ToDo", "a"), by="anna@example.com", at=MOMENT, now=LATER)
		self.assertEqual(
			values,
			{
				"executed": 1,
				"result_type": "ToDo",
				"result_document": "a",
				"review": "Confirmed",
				"reviewed_by": "anna@example.com",
				"reviewed_at": MOMENT,
			},
		)


class DraftRejectionTest(TestCase):
	def test_a_deleted_draft_is_recorded_as_rejected_and_disagreeing(self):
		self.assertEqual(
			records.draft_rejection("draft_deleted", ("ToDo", "a"), by="engine@example.com", at=MOMENT),
			{
				"review": "Rejected",
				"reviewed_by": "engine@example.com",
				"reviewed_at": MOMENT,
				"review_reason": "The draft ToDo a was deleted.",
				"shadow_agreement": "Disagreed",
				"comparison_basis": "draft_deleted",
				"compared_type": None,
				"compared_document": None,
				"compared_at": MOMENT,
			},
		)

	def test_a_cancelled_draft_says_so(self):
		values = records.draft_rejection("draft_cancelled", ("ToDo", "a"), by="engine@example.com", at=MOMENT)
		self.assertEqual(values["review_reason"], "The draft ToDo a was cancelled.")
		self.assertEqual(values["comparison_basis"], "draft_cancelled")

	def test_only_the_two_rejections_are_known(self):
		with self.assertRaises(ValueError):
			records.draft_rejection("draft_changed", ("ToDo", "a"), by="engine@example.com", at=MOMENT)
