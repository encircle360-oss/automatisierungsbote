"""What a person did with a document compared with what a rule proposed: the fields in which a corrected invoice
differs, and whether a file was attached or filed away as proposed."""

from unittest import TestCase

from automatisierungsbote.core.results import Agreement
from automatisierungsbote.packs.documents import comparison, plans
from automatisierungsbote.tests.test_documents_plans import made

_FACTS, PREVIEW = made()
SAME = comparison.values_of(
	{
		"supplier": "SUP-0001",
		"bill_no": "RE-2026-0042",
		"bill_date": "2026-03-02",
		"posting_date": "2026-03-02",
		"due_date": "2026-03-02",
		"currency": "EUR",
		"taxes_and_charges": "Domestic Input Tax",
		"net_total": 100,
		"total_taxes_and_charges": 19.0,
		"grand_total": "119.00",
	},
	[{"expense_account": "4930 - Office supplies - MH", "amount": 100.0}],
)


def fields(values):
	return {
		item.field: (item.proposed, item.submitted)
		for item in comparison.invoice_differences(PREVIEW, values)
	}


class InvoiceTest(TestCase):
	def test_an_invoice_submitted_as_proposed_agrees(self):
		found = comparison.compare_invoice(PREVIEW, "PINV-1", SAME)
		self.assertEqual(
			(found.agreement, found.compared_with, found.differences),
			(Agreement.AGREED, ("Purchase Invoice", "PINV-1"), ()),
		)
		self.assertEqual(found.reason.code, "same_invoice")

	def test_a_corrected_invoice_disagrees_and_names_every_field_that_differs_with_both_values(self):
		values = {
			**SAME,
			"supplier": "SUP-0002",
			"bill_no": "RE-9",
			"posting_date": "2026-03-05",
			"tax_template": None,
			"gross": "120.00",
			"items": [{"expense_account": "4980 - Hosting - MH", "amount": "99.00"}],
		}
		found = comparison.compare_invoice(PREVIEW, "PINV-1", values)
		self.assertEqual((found.agreement, found.reason.code), (Agreement.DISAGREED, "invoice_differs"))
		self.assertEqual(
			fields(values),
			{
				"Supplier": ("SUP-0001", "SUP-0002"),
				"Supplier invoice number": ("RE-2026-0042", "RE-9"),
				"Posting date": ("2026-03-02", "2026-03-05"),
				"Tax template": ("Domestic Input Tax", ""),
				"Grand total": ("119.00", "120.00"),
				"Item 1: account": ("4930 - Office supplies - MH", "4980 - Hosting - MH"),
				"Item 1: amount": ("100.00", "99.00"),
			},
		)

	def test_a_different_number_of_items_is_one_difference_and_the_common_items_are_compared(self):
		values = {**SAME, "items": [*SAME["items"], {"expense_account": "x", "amount": "1.00"}]}
		self.assertEqual(fields(values), {"Items": ("1", "2")})

	def test_amounts_are_compared_as_numbers_and_the_rest_as_text(self):
		self.assertTrue(comparison.same("100.00", 100))
		self.assertTrue(comparison.same(None, ""))
		self.assertFalse(comparison.same("a", "b"))
		self.assertEqual(comparison.as_text(None), "")

	def test_a_preview_without_totals_or_items_has_nothing_to_compare_them_with(self):
		bare = {"action": plans.DRAFT_INVOICE}
		found = [
			item.field for item in comparison.invoice_differences(bare, SAME) if item.field.startswith("Item")
		]
		self.assertEqual(found, ["Items"])


class FileTest(TestCase):
	def attach(self, **more):
		return {"action": plans.ATTACH_TO_INVOICE, "kind": "duplicate", "target": "PINV-1", **more}

	def test_a_draft_is_compared_with_the_invoice_the_file_is_attached_to_and_waits_until_there_is_one(self):
		wait = comparison.compare_file(PREVIEW, "F1", None, "Home/Incoming Documents", None)
		self.assertEqual((wait.agreement, wait.reason.code), (Agreement.PENDING, "no_invoice_yet"))
		other = comparison.compare_file(PREVIEW, "F1", ("Sales Invoice", "X"), None, None)
		self.assertEqual(other.agreement, Agreement.PENDING)
		agreed = comparison.compare_file(PREVIEW, "F1", ("Purchase Invoice", "PINV-1"), None, SAME)
		self.assertEqual(agreed.agreement, Agreement.AGREED)

	def test_an_attachment_agrees_when_the_file_is_attached_to_the_proposed_invoice(self):
		same = comparison.compare_file(self.attach(), "F1", ("Purchase Invoice", "PINV-1"), None, None)
		self.assertEqual((same.agreement, same.reason.code), (Agreement.AGREED, "attached_as_proposed"))
		other = comparison.compare_file(self.attach(), "F1", ("Purchase Invoice", "PINV-2"), None, None)
		self.assertEqual((other.agreement, other.reason.code), (Agreement.DISAGREED, "attached_elsewhere"))
		wait = comparison.compare_file(self.attach(), "F1", None, None, None)
		self.assertEqual(wait.agreement, Agreement.PENDING)
		sales = comparison.compare_file(self.attach(), "F1", ("Sales Invoice", "S"), None, None)
		self.assertEqual(sales.agreement, Agreement.PENDING)

	def test_a_proposal_at_an_invoice_that_is_resolved_later_agrees_with_any_invoice_the_file_is_attached_to(
		self,
	):
		preview = self.attach(target=None, kind="tax_change_proposal")
		self.assertEqual(
			comparison.compare_file(preview, "F1", ("Purchase Invoice", "X"), None, None).agreement,
			Agreement.AGREED,
		)
		self.assertEqual(
			comparison.compare_file(
				self.attach(target=None), "F1", ("Purchase Invoice", "X"), None, None
			).agreement,
			Agreement.DISAGREED,
		)

	def test_a_file_filed_away_agrees_once_it_left_the_intake_and_booked_nothing(self):
		preview = {"action": plans.FILE_AWAY}
		still = comparison.compare_file(preview, "F1", None, "Home/Incoming Documents/Upload x", None)
		self.assertEqual((still.agreement, still.reason.code), (Agreement.PENDING, "still_in_intake"))
		self.assertEqual(
			comparison.compare_file(preview, "F1", None, "Home/Incoming Documents", None).agreement,
			Agreement.PENDING,
		)
		self.assertEqual(comparison.compare_file(preview, "F1", None, None, None).agreement, Agreement.AGREED)
		gone = comparison.compare_file(preview, "F1", None, "Home/Attachments", None)
		self.assertEqual(
			(gone.agreement, gone.compared_with, gone.reason.code),
			(Agreement.AGREED, ("File", "F1"), "filed_away"),
		)
		booked = comparison.compare_file(preview, "F1", ("Purchase Invoice", "PINV-1"), "Home", None)
		self.assertEqual((booked.agreement, booked.reason.code), (Agreement.DISAGREED, "booked_instead"))


class TextsTest(TestCase):
	def test_every_reason_has_a_sentence(self):
		for code in comparison.SENTENCES:
			self.assertEqual(comparison.explain(code).text, comparison.SENTENCES[code])
		self.assertIsNone(comparison.explain("nothing"))
		self.assertIn("Net total", comparison.TEXTS)
