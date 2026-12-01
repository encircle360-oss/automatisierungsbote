"""What a person did with a document compared with what a rule proposed: the fields in which a corrected invoice
differs, and whether a file was attached or filed away as proposed."""

from unittest import TestCase

from automatisierungsbote.core.results import Agreement
from automatisierungsbote.packs.documents import comparison, plans
from automatisierungsbote.tests.test_documents_plans import made

_FACTS, PREVIEW = made()


def submitted(preview, **changes):
	"""The invoice a person submitted exactly as proposed, with what they changed."""
	header = {
		"supplier": preview["supplier"],
		"bill_no": preview["bill_no"],
		"bill_date": preview["bill_date"],
		"posting_date": preview["posting_date"],
		"due_date": preview["due_date"],
		"currency": preview["currency"],
		"is_return": preview["is_return"],
		"discount_amount": 0,
		"remarks": preview["remarks"] + "\nA note in the language of the user",
		"taxes_and_charges": preview["tax_template"],
		"net_total": float(preview["expected"]["net"]),
		"total_taxes_and_charges": float(preview["expected"]["vat"]),
		"grand_total": float(preview["expected"]["gross"]),
	}
	items = [
		{
			"item_name": item["item_name"],
			"qty": float(item["qty"]),
			"uom": item["uom"],
			"price_list_rate": float(item["price_list_rate"] or 0),
			"discount_amount": float(item["discount_amount"] or 0),
			"rate": float(item["rate"]),
			"expense_account": item["expense_account"],
			"item_tax_template": item.get("item_tax_template"),
			"amount": float(item["amount"]),
		}
		for item in preview["items"]
	]
	rows = [
		{
			"account_head": row["account_head"],
			"add_deduct_tax": row["add_deduct_tax"],
			"tax_amount": float(row["tax_amount"]) if row.get("tax_amount") else 0,
			"rate": float(row["rate"]) if row.get("rate") else 0,
		}
		for row in preview["tax_rows"]
	]
	return comparison.values_of(
		{**header, **changes.pop("header", {})}, changes.pop("items", items), changes.pop("tax_rows", rows)
	)


SAME = submitted(PREVIEW)


def fields(values, preview=PREVIEW):
	return {
		item.field: (item.proposed, item.submitted)
		for item in comparison.invoice_differences(preview, values)
	}


class InvoiceTest(TestCase):
	def test_an_invoice_submitted_as_proposed_agrees_whatever_the_note_of_the_site_says(self):
		found = comparison.compare_invoice(PREVIEW, "PINV-1", SAME)
		self.assertEqual(
			(found.agreement, found.compared_with, found.differences),
			(Agreement.AGREED, ("Purchase Invoice", "PINV-1"), ()),
		)
		self.assertEqual(found.reason.code, "same_invoice")

	def test_a_corrected_invoice_disagrees_and_names_every_field_that_differs_with_both_values(self):
		values = submitted(
			PREVIEW,
			header={
				"supplier": "SUP-0002",
				"bill_no": "RE-9",
				"posting_date": "2026-03-05",
				"taxes_and_charges": None,
				"grand_total": 120.0,
				"is_return": 1,
				"discount_amount": 5,
				"remarks": "something else",
			},
			items=[
				{
					**SAME["items"][0],
					"expense_account": "4980 - Hosting - MH",
					"amount": 99.0,
					"qty": 2.0,
					"rate": 49.5,
					"discount_amount": 1.0,
				}
			],
		)
		found = comparison.compare_invoice(PREVIEW, "PINV-1", values)
		self.assertEqual((found.agreement, found.reason.code), (Agreement.DISAGREED, "invoice_differs"))
		changed = fields(values)
		self.assertEqual(changed["Supplier"], ("SUP-0001", "SUP-0002"))
		for label in (
			"Supplier invoice number",
			"Posting date",
			"Tax template",
			"Grand total",
			"Return",
			"Discount of the document",
			"Item 1: account",
			"Item 1: amount",
			"Item 1: quantity",
			"Item 1: price",
			"Item 1: discount",
		):
			self.assertIn(label, changed, label)
		self.assertEqual(changed["Item 1: account"], ("4930 - Office supplies - MH", "4980 - Hosting - MH"))
		self.assertEqual(changed["Discount of the document"], ("", "5"))

	def test_remarks_that_lost_the_payment_terms_differ(self):
		with_terms = {**PREVIEW, "remarks": "30 days net"}
		self.assertEqual(fields({**SAME, "remarks": "30 days net and more"}, with_terms), {})
		self.assertEqual(
			fields({**SAME, "remarks": "gone"}, with_terms), {"Remarks": ("30 days net", "gone")}
		)
		self.assertEqual(fields({**SAME, "remarks": None}, PREVIEW), {})

	def test_every_field_of_every_item_is_compared(self):
		item = SAME["items"][0]
		for key, label, value in (
			("item_name", "name", "Other"),
			("uom", "unit", "Box"),
			("price_list_rate", "list price", 120.0),
			("discount_amount", "discount", 2.0),
			("qty", "quantity", 3.0),
			("rate", "price", 50.0),
			("amount", "amount", 1.0),
			("item_tax_template", "tax template", "7 %"),
		):
			with self.subTest(label=label):
				values = {**SAME, "items": [{**item, key: value}]}
				self.assertIn(f"Item 1: {label}", fields(values))

	def test_a_discount_that_is_not_given_is_the_discount_nought_and_an_amount_that_is_no_number_differs(
		self,
	):
		self.assertEqual(
			fields({**SAME, "items": [{**SAME["items"][0], "discount_amount": None}]}),
			{},
		)
		self.assertIn(
			"Item 1: discount", fields({**SAME, "items": [{**SAME["items"][0], "discount_amount": "x"}]})
		)

	def test_the_tax_rows_are_compared_by_account_effect_and_amount(self):
		row = SAME["tax_rows"][0]
		self.assertEqual(fields({**SAME, "tax_rows": []}), {"Tax rows": ("1", "0")})
		fixed = {
			**PREVIEW,
			"tax_rows": [{**PREVIEW["tax_rows"][0], "charge_type": "Actual", "tax_amount": "19.00"}],
		}
		changed = fields(
			{
				**SAME,
				"tax_rows": [{**row, "account_head": "x", "add_deduct_tax": "Deduct", "tax_amount": 1.0}],
			},
			fixed,
		)
		self.assertEqual(sorted(changed), ["Tax row 1: account", "Tax row 1: amount", "Tax row 1: effect"])

	def test_a_row_at_a_rate_is_compared_by_its_rate(self):
		proposed = {
			**PREVIEW,
			"tax_rows": [
				{"account_head": "a", "add_deduct_tax": "Add", "rate": "19", "charge_type": "On Net Total"}
			],
		}
		same_rate = {**SAME, "tax_rows": [{"account_head": "a", "add_deduct_tax": "Add", "rate": 19.0}]}
		self.assertEqual(
			{k: v for k, v in fields(same_rate, proposed).items() if k.startswith("Tax row")}, {}
		)
		other = {**SAME, "tax_rows": [{"account_head": "a", "add_deduct_tax": "Add", "rate": 7.0}]}
		self.assertIn("Tax row 1: rate", fields(other, proposed))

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
