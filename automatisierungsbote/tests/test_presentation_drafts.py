"""What a person reads of a decision whose action works on a draft: the draft it waits for, how it was submitted,
the fields in which it differs from the proposal, and what a deleted or cancelled draft counts as."""

import json
from datetime import datetime
from unittest import TestCase

from automatisierungsbote.records.presentation import CORE_REASONS, TEXTS
from automatisierungsbote.tests.test_presentation import fee_preview, shown, stored

DRAFT = {"compared_type": "Purchase Invoice", "compared_document": "PINV-1"}
LINK = {"doctype": "Purchase Invoice", "name": "PINV-1", "label": None}
SUBMITTED = {
	"executed": 1,
	"result_type": "Purchase Invoice",
	"result_document": "PINV-1",
	"reviewed_by": "anna@example.com",
	"reviewed_at": datetime(2026, 12, 3, 9, 0),
}


def happened(**fields) -> list[dict]:
	return shown(stored(fee_preview(), **fields), action="bank.fee")["happened"]


def texts(items) -> list[str]:
	return [item["text"] for item in items]


class WaitingDraftTest(TestCase):
	def test_a_proposal_with_a_draft_links_it(self):
		items = happened(**DRAFT)
		found = [item for item in items if item["link"] == LINK]
		self.assertEqual(
			[item["text"] for item in found], ["A draft was made for a person to correct and submit:"]
		)

	def test_a_proposal_without_a_draft_says_nothing_of_one(self):
		self.assertFalse([text for text in texts(happened()) if "draft" in text.lower()])


class LeftDraftTest(TestCase):
	def test_a_draft_that_stays_after_the_proposal_was_rejected_is_named(self):
		items = happened(
			review="Rejected",
			reviewed_by="anna@example.com",
			reviewed_at=datetime(2026, 12, 3, 9, 0),
			review_reason="Not needed",
			**DRAFT,
		)
		found = [item for item in items if item["link"] == LINK]
		self.assertEqual([item["text"] for item in found], ["The draft stands as a person left it:"])

	def test_a_decision_without_a_named_draft_leaves_none(self):
		items = happened(review="Rejected", reviewed_by="anna@example.com", review_reason="Not needed")
		self.assertFalse([item for item in items if item["link"] == LINK])


class SubmittedDraftTest(TestCase):
	def test_a_draft_submitted_as_proposed_says_so_and_agrees(self):
		items = happened(
			review="Confirmed", shadow_agreement="Agreed", comparison_basis="draft_same", **SUBMITTED
		)
		self.assertIn("Submitted as proposed by anna@example.com on 2026-12-03T09:00:00.", texts(items))
		self.assertIn("The draft was submitted as proposed, so the decision agrees.", texts(items))

	def test_a_draft_submitted_with_changes_names_the_fields(self):
		values = json.dumps(
			{
				"differences": [
					{"field": "Bill No", "proposed": "RE-1", "submitted": "RE-2"},
					{"field": "Remarks", "proposed": "", "submitted": "paid"},
				]
			}
		)
		items = happened(
			review="Changed",
			review_values=values,
			shadow_agreement="Disagreed",
			comparison_basis="draft_differs",
			**SUBMITTED,
		)
		self.assertIn("Submitted with changes by anna@example.com on 2026-12-03T09:00:00.", texts(items))
		self.assertIn("The draft was submitted with changes, so the decision disagrees.", texts(items))
		self.assertIn("Bill No: proposed RE-1, submitted RE-2", texts(items))
		self.assertIn("Remarks: proposed nothing, submitted paid", texts(items))

	def test_a_change_without_named_fields_names_none(self):
		items = happened(review="Changed", shadow_agreement="Disagreed", **SUBMITTED)
		self.assertIn("The draft was submitted with changes, so the decision disagrees.", texts(items))
		self.assertFalse([text for text in texts(items) if "differs from the proposal" in text])

	def test_a_difference_that_does_not_read_is_left_out(self):
		values = json.dumps({"differences": [1, {"field": "Bill No"}, {"field": "A", "proposed": "x"}]})
		items = happened(review="Changed", review_values=values, **SUBMITTED)
		self.assertFalse([text for text in texts(items) if "proposed" in text and "submitted" in text])

	def test_a_draft_submitted_without_a_comparison_is_a_plain_confirmation(self):
		items = happened(review="Confirmed", **SUBMITTED)
		self.assertTrue([text for text in texts(items) if text.startswith("Confirmed by")])


class RejectedDraftTest(TestCase):
	def test_a_deleted_draft_counts_as_a_rejection_and_says_why(self):
		items = happened(
			review="Rejected",
			reviewed_by="engine@example.com",
			reviewed_at=datetime(2026, 12, 3, 9, 0),
			review_reason="The draft Purchase Invoice PINV-1 was deleted.",
			shadow_agreement="Disagreed",
			comparison_basis="draft_deleted",
		)
		self.assertIn(
			"Rejected by engine@example.com on 2026-12-03T09:00:00: The draft Purchase Invoice PINV-1 was deleted.",
			texts(items),
		)
		self.assertIn(
			"The draft was deleted instead of submitted, which counts as a rejection.", texts(items)
		)
		self.assertFalse([text for text in texts(items) if "so the decision disagrees" in text])


class SentencesTest(TestCase):
	def test_every_code_a_draft_gives_has_a_sentence(self):
		for code in ("draft_changed", "draft_submitted", "draft_failed", "draft_deleted", "draft_cancelled"):
			with self.subTest(code=code):
				self.assertIn(code, CORE_REASONS)

	def test_the_texts_of_a_draft_are_listed_for_the_translation(self):
		for text in (
			"A draft was made for a person to correct and submit:",
			"Submitted as proposed by {person} on {moment}.",
			"Submitted with changes by {person} on {moment}.",
			"The draft was submitted as proposed, so the decision agrees.",
			"The draft was submitted with changes, so the decision disagrees.",
			"The submitted draft differs from the proposal in:",
			"The draft stands as a person left it:",
			"{field}: proposed {proposed}, submitted {submitted}",
			"nothing",
		):
			with self.subTest(text=text):
				self.assertIn(text, TEXTS)
