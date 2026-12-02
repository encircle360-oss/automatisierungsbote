"""What the actions of the documents pack would do, as previews: the purchase invoice a document becomes with its
items, its discounts, its sign and its totals as ERPNext works them out, what keeps the invoice from being made, the
document that is attached to an invoice that exists and the document that is filed away. Every name and amount is
invented."""

import json
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.documents import chain, consensus, plans, record, site_values, views
from automatisierungsbote.tests import documents_data as data
from automatisierungsbote.tests import documents_taxes as taxes
from automatisierungsbote.tests.test_documents_chain import BUNDLE, COMPANY, Reads, answered, facts, run
from automatisierungsbote.tests.test_documents_consensus import document

ONE_RATE = {
	"net": "100.00",
	"vat": "19.00",
	"gross": "119.00",
	"by_rate": {"19": "19.00"},
	"rows": [{"account": "1576 - Abziehbare Vorsteuer 19 % - EXT", "add_deduct": "Add", "amount": "19.00"}],
}
"""What ERPNext works out for the default document: 100.00 net at 19 %."""
TWO_RATES = {
	"net": "150.00",
	"vat": "22.50",
	"gross": "172.50",
	"by_rate": {"19": "19.00", "7": "3.50"},
	"rows": [
		{"account": "1576 - Abziehbare Vorsteuer 19 % - EXT", "add_deduct": "Add", "amount": "19.00"},
		{"account": "1571 - Abziehbare Vorsteuer 7 % - EXT", "add_deduct": "Add", "amount": "3.50"},
	],
}
"""What ERPNext works out for `two_rates`."""


def made(value=None, reads=None, answer=None, parameters=None, **changes):
	"""The facts of a decision for a document and what the invoice becomes."""
	stage, _reads = run(reads, value)
	found = {**stage.facts, **chain.conclude(stage.state, answer or answered(), "assignment"), **facts()}
	found |= {"company_currency": "EUR", "books_closed_through": None} | changes
	return found, plans.invoice(found, parameters or {})


def two_accounts():
	return {
		"assignment.tax_case": "domestic",
		"assignment.lines": [
			{"line": "1", "account": "4930", "asset": "no", "reason": "r"},
			{"line": "2", "account": "4930", "asset": "no", "reason": "r"},
		],
	}


def chain_template(case):
	"""The facts of a decision whose tax case is a reverse charge, with the template that fits it."""
	from automatisierungsbote.packs.documents import chain

	template = site_values.identify(taxes.TEMPLATES).templates[case]
	return {
		"tax_case": case,
		"tax_template": template.name,
		"tax_template_rows": chain._rows_json(template),
		"tax_template_missing": None,
	}


def without_tax():
	value = document(totals__total_vat="0.00", totals__total_gross="100.00")
	value["vat_breakdown"] = [
		{"category": "exempt", "rate": "0", "taxable_amount": "100.00", "tax_amount": "0.00"}
	]
	return value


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
		self.assertEqual(preview["tax_template"], "Domestic Input Tax")
		(row,) = preview["tax_rows"]
		self.assertEqual(
			(row["account_head"], row["charge_type"], row["rate"], row["add_deduct_tax"]),
			("1576 - Abziehbare Vorsteuer 19 % - EXT", "On Net Total", "19", "Add"),
		)
		self.assertNotIn("tax_amount", row)
		self.assertIsNone(preview["tax_problem"])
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
		reads = Reads(computed=ONE_RATE)
		preview = made(document(totals__total_vat="19.01", totals__total_gross="119.01"), reads=reads)[1]
		self.assertEqual(preview["totals"]["vat"], "19.01")
		self.assertEqual(preview["expected"]["vat"], "19.00")

	def test_the_totals_are_what_erpnext_works_out_for_the_invoice_the_decision_drafts(self):
		reads = Reads(computed=ONE_RATE)
		found, preview = made(reads=reads)
		self.assertEqual(json.loads(found["tax_computed"]), ONE_RATE)
		self.assertEqual(reads.planned[0]["tax_rows"], preview["tax_rows"])
		self.assertEqual(preview["tax_posted"], ONE_RATE["rows"])
		refused = plans.invoice({**found, "tax_computed": json.dumps({"error": "no such supplier"})}, {})
		self.assertEqual((refused["expected"], refused["computed_error"]), (None, "no such supplier"))
		self.assertIsNone(plans.invoice({**found, "tax_computed": None}, {})["expected"])

	def test_a_blocked_invoice_is_not_worked_out_by_erpnext(self):
		reads = Reads(templates=())
		found, _preview = made(reads=reads)
		self.assertEqual(reads.planned, [])
		self.assertIsNone(found["tax_computed"])

	def test_where_no_template_is_identified_the_tax_is_not_known_and_the_case_names_itself(self):
		_found, preview = made(tax_template=None, tax_template_rows=None, tax_template_missing="domestic")
		self.assertEqual(preview["tax_rows"], [])
		self.assertEqual(preview["tax_problem"], {"code": "tax_template_unknown", "detail": "domestic"})
		self.assertEqual(preview["expected"]["vat"], preview["totals"]["vat"])

	def test_a_rate_the_template_has_no_row_for_is_named(self):
		value = document(rate="16")
		_found, preview = made(value)
		self.assertEqual(preview["tax_problem"], {"code": "tax_rate_unknown", "detail": "16"})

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


def two_rates():
	"""An invoice over 100.00 at 19 % and 50.00 at 7 %."""
	value = document()
	value["lines"] = [line("Paper", net="100.00"), line("Books", net="50.00", rate="7")]
	value["totals"].update(total_net="150.00", total_vat="22.50", total_gross="172.50")
	value["vat_breakdown"] = [
		{"category": "standard", "rate": "19", "taxable_amount": "100.00", "tax_amount": "19.00"},
		{"category": "reduced", "rate": "7", "taxable_amount": "50.00", "tax_amount": "3.50"},
	]
	return value


class TaxRowsTest(TestCase):
	def test_a_document_with_two_rates_reproduces_each_rate_on_the_account_of_that_rate(self):
		_found, preview = made(two_rates(), answer=two_accounts())
		rows = {row["account_head"]: row["tax_amount"] for row in preview["tax_rows"]}
		self.assertEqual(
			rows,
			{
				"1576 - Abziehbare Vorsteuer 19 % - EXT": "19.00",
				"1571 - Abziehbare Vorsteuer 7 % - EXT": "3.50",
			},
		)
		self.assertEqual({row["charge_type"] for row in preview["tax_rows"]}, {"Actual"})
		self.assertTrue(preview["tax_as_printed"])
		self.assertFalse(made()[1]["tax_as_printed"])
		self.assertEqual(preview["expected"], {"net": "150.00", "vat": "22.50", "gross": "172.50"})
		self.assertEqual(preview["blockers"], [])

	def test_items_that_do_not_add_up_to_what_the_document_taxes_at_a_rate_block_the_invoice(self):
		value = two_rates()
		value["lines"][1]["vat_rate"] = "19"
		_found, preview = made(value, answer=two_accounts())
		self.assertIn("vat_breakdown_differs", preview["blockers"])

	def test_a_credit_note_has_its_tax_rows_negative(self):
		value = two_rates()
		value["document"]["type"] = "credit_note"
		_found, preview = made(value, answer=two_accounts())
		self.assertEqual(sorted(row["tax_amount"] for row in preview["tax_rows"]), ["-19.00", "-3.50"])
		self.assertEqual(preview["expected"]["vat"], "-22.50")

	def test_a_document_without_tax_needs_no_row(self):
		value = without_tax()
		_found, preview = made(value, answer=answered("no_tax"), tax_template="none", tax_template_rows=None)
		self.assertEqual((preview["tax_rows"], preview["tax_problem"]), ([], None))
		self.assertEqual(preview["expected"]["vat"], "0.00")

	def test_the_rates_the_document_prints_at_zero_need_no_row(self):
		value = document()
		value["vat_breakdown"].append(
			{"category": "zero", "rate": "0", "taxable_amount": "0.00", "tax_amount": "0.00"}
		)
		_found, preview = made(value)
		self.assertEqual(len(preview["tax_rows"]), 1)


def localised(**more):
	"""The reads of a company set up as ERPNext's German localisation does: templates without rates, and an item tax
	template per rate."""
	return Reads(templates=taxes.LOCALISED, item_templates=taxes.item_templates(taxes.LOCALISED), **more)


class ItemTaxTemplateTest(TestCase):
	def test_a_company_that_carries_its_rates_in_item_tax_templates_gets_the_rows_and_an_item_template_per_rate(
		self,
	):
		_found, preview = made(two_rates(), reads=localised(), answer=two_accounts())
		self.assertEqual(
			[(row["account_head"], row["charge_type"], row["rate"]) for row in preview["tax_rows"]],
			[
				("1576 - Abziehbare Vorsteuer 19 % - EXT", "On Net Total", "0"),
				("1571 - Abziehbare Vorsteuer 7 % - EXT", "On Net Total", "0"),
			],
		)
		self.assertEqual([item["item_tax_template"] for item in preview["items"]], ["19 %", "7 %"])
		self.assertEqual(preview["expected"], {"net": "150.00", "vat": "22.50", "gross": "172.50"})
		self.assertEqual(
			sorted(preview["tax_by_rate"], key=lambda entry: -Decimal(entry["rate"])),
			[
				{"rate": "19", "printed": "19.00", "worked": "19.00"},
				{"rate": "7", "printed": "3.50", "worked": "3.50"},
			],
		)
		self.assertEqual(preview["blockers"], [])

	def test_a_company_that_carries_its_rates_on_the_rows_sets_no_item_template(self):
		_found, preview = made(two_rates(), answer=two_accounts())
		self.assertEqual({item["item_tax_template"] for item in preview["items"]}, {None})

	def test_where_no_item_template_gives_a_rate_no_draft_with_tax_nil_is_made(self):
		only_nineteen = taxes.item_templates(taxes.LOCALISED)[:1] + taxes.item_templates(taxes.LOCALISED)[2:]
		reads = Reads(templates=taxes.LOCALISED, item_templates=only_nineteen)
		_found, preview = made(two_rates(), reads=reads, answer=two_accounts())
		self.assertEqual(preview["tax_problem"], {"code": "item_tax_template_unknown", "detail": "7"})
		self.assertEqual(preview["tax_rows"], [])

	def test_a_company_with_no_item_templates_at_all_holds_the_invoice_with_the_reason(self):
		reads = Reads(templates=taxes.LOCALISED, item_templates=())
		_found, preview = made(two_rates(), reads=reads, answer=two_accounts())
		self.assertEqual(preview["tax_problem"]["code"], "item_tax_template_unknown")

	def test_what_erpnext_works_out_for_each_rate_stands_beside_what_the_document_prints(self):
		computed = {**TWO_RATES, "by_rate": {"19": "19.00", "7": "3.40"}}
		found, preview = made(two_rates(), reads=localised(computed=computed), answer=two_accounts())
		by_rate = {entry["rate"]: entry for entry in preview["tax_by_rate"]}
		self.assertEqual(by_rate["7"], {"rate": "7", "printed": "3.50", "worked": "3.40"})
		structure = json.loads(found["document_record"])["document"]
		tax = plans.taxes(found, {}, structure, preview["items"], 1, False)
		self.assertEqual([entry.get("worked") for entry in tax.by_rate], [None, None])
		missing = plans.worked_out({"tax_by_rate": [{"rate": "5", "printed": "1.00"}]}, TWO_RATES)
		self.assertEqual(missing["tax_by_rate"], [{"rate": "5", "printed": "1.00", "worked": "0.00"}])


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
		self.assertIn("lines_held", plans.invoice({**found, "booked_lines": held}, {})["blockers"])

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


def reverse_charge(country="IE", lines=("100.00",)):
	"""An invoice of a seller in `country` that charges no VAT: every line prints the rate 0 and the category reverse
	charge, as an e-invoice of a reverse charge does."""
	value = document(nets=lines, seller__country=country, seller__vat_id="")
	for each in value["lines"]:
		each.update(vat_rate="0", vat_category="reverse_charge")
	total = sum(Decimal(net) for net in lines)
	value["vat_breakdown"] = [
		{"category": "reverse_charge", "rate": "0", "taxable_amount": f"{total:.2f}", "tax_amount": "0.00"}
	]
	value["totals"].update(total_vat="0.00", total_gross=f"{total:.2f}")
	return value


def earlier_reverse(item="7 %", account="4930 - Office supplies - MH", template="Reverse Charge 13b"):
	from automatisierungsbote.packs.documents.history import HistoryLine

	return tuple(
		HistoryLine(f"PINV-{day}", date(2026, 2, day), account, template, "x", Decimal(10), item)
		for day in (1, 2)
	)


def ruled(case="eu_service_rc", **reads):
	"""The decision of a reverse charge of the case, on a company of the localisation."""
	return made(reverse_charge(), reads=localised(**reads), answer=answered(case))


class ReverseChargeTest(TestCase):
	"""The German rate of a reverse charge lies in the item tax template of each line, never in what the document prints."""

	def test_every_line_gets_the_item_tax_template_of_its_german_rate_and_the_template_keeps_its_rows(self):
		found, preview = ruled(lines=earlier_reverse())
		self.assertEqual(json.loads(found["tax_line_rates"]), [{"line": 1, "rate": "7", "source": "history"}])
		self.assertEqual([item["item_tax_template"] for item in preview["items"]], ["7 %"])
		self.assertEqual([row["rate"] for row in preview["tax_rows"]], ["0", "0", "0", "0"])
		self.assertEqual(preview["rate_sources"], [{"line": "1", "rate": "7", "source": "history"}])

	def test_without_history_the_standard_rate_is_proposed(self):
		found, preview = ruled()
		self.assertEqual(json.loads(found["tax_line_rates"]), [{"line": 1, "rate": None, "source": "none"}])
		self.assertEqual([item["item_tax_template"] for item in preview["items"]], ["19 %"])
		self.assertEqual(preview["rate_sources"], [{"line": "1", "rate": "19", "source": "standard"}])

	def test_an_acquisition_and_the_domestic_reverse_charge_take_their_rates_the_same_way(self):
		found, preview = made(reverse_charge(), reads=localised(), answer=answered("eu_goods"))
		self.assertEqual(preview["tax_template"], "Intra-community Acquisition")
		self.assertEqual([item["item_tax_template"] for item in preview["items"]], ["19 %"])
		value = reverse_charge(country="DE")
		value["seller"]["vat_id"] = "DE123456789"
		found, preview = made(value, reads=localised(), answer=answered("domestic_rc"))
		self.assertEqual((found["tax_case"], preview["tax_template"]), ("domestic_rc", "Reverse Charge 13b"))
		self.assertEqual([item["item_tax_template"] for item in preview["items"]], ["19 %"])

	def test_a_company_with_rates_on_the_rows_keeps_the_rows_of_the_rate_of_its_lines(self):
		found, preview = made(reverse_charge(), answer=answered("eu_service_rc"))
		self.assertEqual(
			[(row["add_deduct_tax"], row["rate"]) for row in preview["tax_rows"]],
			[("Add", "19"), ("Deduct", "19")],
		)
		self.assertEqual({item["item_tax_template"] for item in preview["items"]}, {None})
		mixed = json.dumps(
			[{"line": 1, "rate": "7", "source": "history"}, {"line": 2, "rate": "19", "source": "history"}]
		)
		two, _ = made(
			reverse_charge(lines=("60.00", "40.00")),
			answer=two_accounts() | {"assignment.tax_case": "eu_service_rc"},
		)
		preview = plans.invoice({**two, "tax_line_rates": mixed}, {})
		self.assertEqual(preview["tax_problem"], {"code": "reverse_charge_rates_mixed", "detail": "19, 7"})
		odd = json.dumps([{"line": 1, "rate": "16", "source": "reading"}])
		self.assertEqual(
			plans.invoice({**found, "tax_line_rates": odd}, {})["tax_problem"],
			{"code": "tax_rate_unknown", "detail": "16"},
		)

	def test_a_rate_no_item_tax_template_gives_holds_the_invoice(self):
		found, _preview = ruled()
		odd = json.dumps([{"line": 1, "rate": "16", "source": "reading"}])
		self.assertEqual(
			plans.invoice({**found, "tax_line_rates": odd}, {})["tax_problem"],
			{"code": "item_tax_template_unknown", "detail": "16"},
		)
		self.assertEqual(
			plans.invoice({**found, "tax_line_rates": None}, {})["rate_sources"],
			[{"line": "1", "rate": "19", "source": "standard"}],
		)


class DocumentDiscountTest(TestCase):
	def test_a_discount_of_a_document_of_several_rates_is_held_because_erpnext_spreads_it_over_every_rate(
		self,
	):
		value = two_rates()
		value["totals"].update(
			allowances="10.00", total_net="140.00", total_vat="20.60", total_gross="160.60"
		)
		value["vat_breakdown"][0].update(taxable_amount="90.00", tax_amount="17.10")
		_found, preview = made(value, answer=two_accounts())
		self.assertIn("document_discount_several_rates", preview["blockers"])
		self.assertIn("document_discount_several_rates", views.BLOCKERS)
