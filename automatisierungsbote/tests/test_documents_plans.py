"""What the actions of the documents pack would do, as previews: the purchase invoice a document becomes with its
items, its discounts, its sign and its totals as ERPNext works them out, what keeps the invoice from being made, the
document that is attached to an invoice that exists and the document that is filed away. Every name and amount is
invented."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.documents import chain, consensus, plans, record
from automatisierungsbote.tests import documents_data as data
from automatisierungsbote.tests.test_documents_chain import BUNDLE, COMPANY, answered, facts, run
from automatisierungsbote.tests.test_documents_consensus import document


def made(value=None, reads=None, answer=None, parameters=None, **changes):
	"""The facts of a decision for a document and what the invoice becomes."""
	stage, _reads = run(reads, value)
	found = {**stage.facts, **chain.conclude(stage.state, answer or answered(), "assignment"), **facts()}
	found |= {"company_currency": "EUR", "books_closed_through": None} | changes
	return found, plans.invoice(found, parameters or {})


def line(name, **more):
	value = data.line(
		name, **{key: more.pop(key) for key in ("net", "quantity", "unit_price", "rate") if key in more}
	)
	value.update(more)
	return value


class InvoiceTest(TestCase):
	def test_a_settled_invoice_becomes_a_draft_with_its_items_dates_and_totals(self):
		_found, preview = made(parameters={})
		self.assertEqual(preview["blockers"], [])
		self.assertEqual(
			{
				key: preview[key]
				for key in ("supplier", "bill_no", "bill_date", "posting_date", "currency", "is_return")
			},
			{
				"supplier": "SUP-0001",
				"bill_no": "RE-2026-0042",
				"bill_date": "2026-03-02",
				"posting_date": "2026-03-02",
				"currency": "EUR",
				"is_return": 0,
			},
		)
		(item,) = preview["items"]
		self.assertEqual(
			(item["qty"], item["rate"], item["amount"], item["uom"], item["expense_account"]),
			("1", "100.00", "100.00", "Nos", "4930 - Office supplies - MH"),
		)
		self.assertEqual((preview["tax_template"], preview["tax_rate"]), ("Input Tax 19", "19"))
		self.assertEqual(preview["totals"], preview["expected"])
		self.assertEqual(preview["files"], [{"file": "FILE-1", "name": "invoice.pdf", "role": "document"}])
		self.assertEqual(record.load(preview["record"])["document"]["document"]["number"], "RE-2026-0042")

	def test_the_posting_date_is_the_day_of_the_document_or_the_day_it_arrived_by_the_rule_of_the_company(
		self,
	):
		self.assertEqual(made(parameters={"post_on_receipt": False})[1]["posting_date"], "2026-03-02")
		self.assertEqual(made(parameters={"post_on_receipt": True})[1]["posting_date"], "2026-12-01")
		self.assertIsNone(
			made(parameters={"post_on_receipt": True}, document_received=None)[1]["posting_date"]
		)

	def test_the_due_date_is_the_one_the_document_gives_and_the_terms_are_kept_in_the_remarks(self):
		value = document(payment__due_date="2026-04-01", payment__terms_text="30 days net")
		preview = made(value)[1]
		self.assertEqual((preview["due_date"], preview["remarks"]), ("2026-04-01", "30 days net"))
		self.assertEqual(made()[1]["due_date"], "2026-03-02")

	def test_what_a_line_prints_apart_is_kept_apart(self):
		value = document()
		value["lines"] = [
			line("Paper", net="45.00", quantity="5", unit_price="10.00", allowance_amount="5.00")
		]
		value["totals"].update(total_net="45.00", total_vat="8.55", total_gross="53.55")
		value["vat_breakdown"][0].update(taxable_amount="45.00", tax_amount="8.55")
		(item,) = made(value)[1]["items"]
		self.assertEqual(
			(item["qty"], item["price_list_rate"], item["discount_amount"], item["rate"], item["amount"]),
			("5", "10.00", "1.00", "9.00", "45.00"),
		)

	def test_a_line_that_is_not_exact_at_two_decimals_is_one_piece_at_its_net_amount(self):
		value = document()
		value["lines"] = [line("Cable", net="10.00", quantity="3", unit_price="3.33")]
		value["lines"][0]["allowance_amount"] = ""
		value["lines"][0]["charge_amount"] = "0.01"
		value["totals"].update(total_net="10.00", total_vat="1.90", total_gross="11.90")
		value["vat_breakdown"][0].update(taxable_amount="10.00", tax_amount="1.90")
		(item,) = made(value)[1]["items"]
		self.assertEqual((item["qty"], item["rate"], item["amount"]), ("1", "10.00", "10.00"))
		self.assertIn("quantity and price as printed", item["description"])

	def test_a_line_with_a_quantity_and_no_price_is_priced_by_its_net_amount_and_says_what_it_printed(self):
		value = document()
		value["lines"] = [line("Service", net="30.00", quantity="3", unit_price="", description="July")]
		value["lines"][0]["allowance_amount"] = "0.00"
		value["lines"][0]["charge_amount"] = "0.00"
		value["totals"].update(total_net="30.00", total_vat="5.70", total_gross="35.70")
		value["vat_breakdown"][0].update(taxable_amount="30.00", tax_amount="5.70")
		(item,) = made(value)[1]["items"]
		self.assertEqual(
			(item["qty"], item["rate"], item["price_list_rate"], item["description"]),
			("3", "10.00", None, "July"),
		)

	def test_a_charge_is_named_in_the_description_and_the_net_amount_stands(self):
		value = document()
		value["lines"] = [line("Parcel", net="12.00", quantity="1", unit_price="10.00")]
		value["lines"][0]["charge_amount"] = "2.00"
		value["totals"].update(total_net="12.00", total_vat="2.28", total_gross="14.28")
		value["vat_breakdown"][0].update(taxable_amount="12.00", tax_amount="2.28")
		(item,) = made(value)[1]["items"]
		self.assertEqual((item["rate"], item["amount"]), ("12.00", "12.00"))
		self.assertIn("charge 2.00", item["description"])

	def test_a_credit_note_is_a_return_by_its_type_whatever_sign_it_prints(self):
		value = document(document__type="credit_note")
		_found, preview = made(value)
		self.assertEqual(preview["is_return"], 1)
		(item,) = preview["items"]
		self.assertEqual((item["qty"], item["rate"], item["amount"]), ("-1", "100.00", "-100.00"))
		self.assertEqual(preview["totals"], {"net": "-100.00", "vat": "-19.00", "gross": "-119.00"})
		self.assertEqual(preview["expected"], preview["totals"])
		self.assertIsNone(preview["discount_amount"])

	def test_a_discount_of_the_document_is_the_discount_of_the_invoice(self):
		value = document()
		value["totals"].update(allowances="10.00", total_net="90.00", total_vat="17.10", total_gross="107.10")
		value["vat_breakdown"][0].update(taxable_amount="90.00", tax_amount="17.10")
		preview = made(value)[1]
		self.assertEqual(preview["discount_amount"], "10.00")
		self.assertEqual(preview["expected"], {"net": "90.00", "vat": "17.10", "gross": "107.10"})
		self.assertEqual(preview["totals"], preview["expected"])

	def test_totals_that_do_not_reproduce_are_there_for_the_check_to_name(self):
		preview = made(document(totals__total_vat="19.01", totals__total_gross="119.01"))[1]
		self.assertEqual(preview["totals"]["vat"], "19.01")
		self.assertEqual(preview["expected"]["vat"], "19.00")

	def test_the_tax_of_a_template_the_site_does_not_know_is_worked_out_as_none(self):
		preview = made(tax_template_rate=None, tax_template=None, tax_case=None)[1]
		self.assertEqual((preview["tax_rate"], preview["expected"]["vat"]), (None, "0.00"))

	def test_the_marker_of_no_template_is_no_template(self):
		self.assertIsNone(made(tax_template="none", tax_case="no_tax")[1]["tax_template"])

	def test_a_document_settled_without_lines_has_a_line_per_tax_rate_and_a_note(self):
		one = document()
		one["lines"] = []
		_found, preview = made(one, answer=answered())
		self.assertEqual(preview["lines_from"], "tax_rates")
		self.assertEqual(preview["note"], plans.NOT_TAKEN_OVER)
		(item,) = preview["items"]
		self.assertEqual(item["item_name"], "Total at VAT rate 19 %")
		self.assertEqual(made()[1]["note"], None)

	def test_the_parameters_of_the_rule_reach_the_preview(self):
		preview = made(parameters={"uom": "Unit", "proposal_only": True})[1]
		self.assertEqual((preview["items"][0]["uom"], preview["proposal_only"]), ("Unit", True))
		self.assertFalse(made()[1]["proposal_only"])


class BlockersTest(TestCase):
	def test_no_record_no_lines_and_held_lines_keep_the_invoice_from_being_made(self):
		self.assertEqual(plans.invoice({}, {})["blockers"], ["record_missing"])
		self.assertEqual(plans.invoice({"document_record": "not json"}, {})["blockers"], ["record_missing"])
		self.assertEqual(
			plans.invoice({"document_record": json.dumps({"document": None})}, {})["blockers"],
			["record_missing"],
		)
		found, _ = made()
		self.assertEqual(plans.invoice({**found, "booked_lines": None}, {})["blockers"], ["no_lines"])
		self.assertEqual(plans.invoice({**found, "booked_lines": "[1]"}, {})["blockers"], ["no_lines"])
		held = json.dumps(
			[{"number": 1, "name": "x", "net": "1.00", "account": None, "held": "line_no_account"}]
		)
		self.assertEqual(plans.invoice({**found, "booked_lines": held}, {})["blockers"], ["lines_held"])

	def test_a_charge_of_the_document_and_a_discount_of_a_return_are_not_taken_over(self):
		charged = document()
		charged["totals"].update(charges="5.00")
		self.assertEqual(made(charged)[1]["blockers"], ["document_charge"])
		returned = document(document__type="credit_note")
		returned["totals"].update(allowances="5.00")
		self.assertEqual(made(returned)[1]["blockers"], ["return_discount"])

	def test_a_charge_of_a_document_settled_without_lines_is_in_its_rate_lines(self):
		value = document()
		value["lines"] = []
		value["totals"].update(charges="5.00")
		self.assertEqual(made(value)[1]["blockers"], [])


class OtherActionsTest(TestCase):
	def test_a_duplicate_is_attached_to_the_invoice_that_exists(self):
		found, _ = made(document_route="attach", duplicate_of="PINV-0001")
		preview = plans.attachment(found, {})
		self.assertEqual(
			(preview["kind"], preview["target"], preview["supplier"]), ("duplicate", "PINV-0001", "SUP-0001")
		)
		self.assertEqual(preview["files"][0]["file"], "FILE-1")
		self.assertTrue(preview["record"])

	def test_a_credit_note_of_the_tax_alone_proposes_at_the_invoice_it_names_and_changes_nothing(self):
		preview = plans.attachment(
			{
				"document_route": "propose_tax_change",
				"refunded_invoice": "RE-1",
				"supplier": "SUP-0001",
				"bundle_files": BUNDLE,
			},
			{},
		)
		self.assertEqual(
			(preview["kind"], preview["target"], preview["refunded_invoice"]),
			("tax_change_proposal", None, "RE-1"),
		)
		self.assertIsNone(preview["record"])

	def test_what_is_no_invoice_is_filed_away_with_its_type(self):
		preview = plans.filing(
			{"document_type": "reminder", "bundle_files": BUNDLE, "document_company": COMPANY}, {}
		)
		self.assertEqual((preview["document_type"], preview["files"][0]["name"]), ("reminder", "invoice.pdf"))
		self.assertEqual(plans.filing({}, {})["document_type"], "other")

	def test_the_bundle_files_are_the_list_of_the_intake(self):
		self.assertEqual(plans.filing({"bundle_files": "{}"}, {})["files"], [])
		self.assertEqual(plans.filing({"bundle_files": "[1]"}, {})["files"], [])

	def test_the_helpers(self):
		self.assertIsNone(plans.money(None))
		self.assertEqual(plans.money(Decimal("1.50")), "1.50")
		self.assertIsNone(plans._decimal("x"))
		self.assertIsNone(plans._decimal("NaN"))
		self.assertEqual(plans._decimal("2"), Decimal(2))
		self.assertEqual(date(2026, 1, 1).isoformat(), "2026-01-01")
		self.assertTrue(consensus.State.SETTLED)
