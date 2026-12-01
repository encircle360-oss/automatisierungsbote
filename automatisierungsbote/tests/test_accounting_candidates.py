"""The numbered candidates of a bank row: which invoices, parties, earlier bookings and proposal of the rules a row
may be booked to, why each is listed, in which order, and the facts a model step reads. All data is invented."""

import json
from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import freeze
from automatisierungsbote.core.questions import allowed_values
from automatisierungsbote.packs.accounting import candidates
from automatisierungsbote.packs.accounting.candidates import (
	BLOCKS,
	CANDIDATE_FACTS,
	EarlierRow,
	InvoiceRecord,
	PartyRecord,
	Proposal,
	build,
	candidate_of,
	entries_of,
	facts,
	key,
	proposal_of,
)
from automatisierungsbote.packs.accounting.history import Shape
from automatisierungsbote.packs.accounting.records import BankRow, InvoiceKind

DAY = date(2026, 5, 20)
SUPPLIER = PartyRecord("Supplier", "SUP-0001", "Example Supplies GmbH")
OTHER_SUPPLIER = PartyRecord("Supplier", "SUP-0002", "Sample Parts Ltd")
CUSTOMER = PartyRecord("Customer", "CUS-0001", "Example Trading Customer")
PARTIES = (SUPPLIER, OTHER_SUPPLIER, CUSTOMER)


def payment(**changes) -> BankRow:
	"""A withdrawal of 119.00 EUR on 2026-05-20."""
	values = {
		"key": "BT-0001",
		"account": "Giro - Example Bank",
		"company": "Example Trading GmbH",
		"booking_date": DAY,
		"withdrawal": Decimal("119.00"),
		"deposit": Decimal(0),
		"currency": "EUR",
		"counterparty_name": "Unknown Payer",
		"text": "Payment RE-2026-0042 thank you",
	}
	return BankRow(**(values | changes))


def receipt(**changes) -> BankRow:
	return payment(**({"withdrawal": Decimal(0), "deposit": Decimal("119.00")} | changes))


def purchase(number="RE-2026-0042", gross="119.00", days=10, party=SUPPLIER, **changes) -> InvoiceRecord:
	values = {
		"document": "ACC-PINV-2026-" + number[-5:].replace("-", ""),
		"kind": InvoiceKind.PURCHASE,
		"number": number,
		"party": party.name,
		"party_name": party.title,
		"invoice_date": DAY - timedelta(days=days),
		"due_date": DAY - timedelta(days=days) + timedelta(days=30),
		"gross": Decimal(gross),
		"outstanding": Decimal(gross),
		"currency": "EUR",
	}
	return InvoiceRecord(**(values | changes))


def sale(number="ACC-SINV-2026-00007", gross="119.00", days=10, party=CUSTOMER, **changes) -> InvoiceRecord:
	return purchase(number, gross, days, party, **({"document": number, "kind": InvoiceKind.SALES} | changes))


def earlier(day: int, shape: Shape | None, amount="80.00", settled=(), name=None) -> EarlierRow:
	return EarlierRow(
		name or f"BT-E{day:03d}", DAY - timedelta(days=day), Decimal(amount), shape, tuple(settled)
	)


PAYMENT_TO_SUPPLIER = Shape("party", "Supplier", SUPPLIER.name)
POSTING = Shape("account", account="Office supplies - EXT")


def by_type(found: list) -> list[str]:
	return [entry["type"] for entry in found]


class InvoiceCandidatesTest(TestCase):
	def test_an_invoice_whose_number_is_in_the_text_with_its_amount_is_the_first_candidate(self):
		found = build(
			payment(counterparty_name="Example Supplies"),
			invoices=[purchase(), purchase("RE-2026-0043", "50.00")],
			parties=PARTIES,
		)
		first = found[0]
		self.assertEqual(
			first,
			{
				"n": 1,
				"type": "purchase_invoice",
				"invoice": "RE-2026-0042",
				"document": "ACC-PINV-2026-0042",
				"party": "SUP-0001",
				"party_name": "Example Supplies GmbH",
				"invoice_date": "2026-05-10",
				"due": "2026-06-09",
				"gross": "119.00",
				"currency": "EUR",
				"days_before_payment": 10,
				"reasons": ["number_in_row_text", "amount_equals_row", "party_name_in_row"],
			},
		)
		self.assertEqual([entry["n"] for entry in found], list(range(1, len(found) + 1)))

	def test_the_amount_alone_lists_an_invoice_and_a_second_invoice_of_the_amount_is_listed_too(self):
		found = build(
			payment(text="Monthly fee"),
			invoices=[purchase("A-100001", days=40), purchase("A-100002", days=20)],
		)
		self.assertEqual(
			[(entry["invoice"], entry["reasons"]) for entry in found],
			[("A-100002", ["amount_equals_row"]), ("A-100001", ["amount_equals_row"])],
		)

	def test_the_outstanding_amount_counts_too_and_is_shown_where_it_differs(self):
		part = purchase(gross="200.00", outstanding=Decimal("119.00"))
		(entry,) = build(payment(text="Part payment"), invoices=[part])
		self.assertEqual(
			(entry["gross"], entry["outstanding"], entry["reasons"]),
			("200.00", "119.00", ["amount_equals_row"]),
		)

	def test_an_amount_with_more_places_is_written_exactly(self):
		invoice = purchase(gross="119.005")
		(entry,) = build(payment(withdrawal=Decimal("119.005"), text="x"), invoices=[invoice])
		self.assertEqual(entry["gross"], "119.005")

	def test_an_old_invoice_does_not_count_for_its_amount(self):
		self.assertEqual(build(payment(text="Monthly fee"), invoices=[purchase(days=401)]), [])

	def test_an_invoice_the_rules_named_is_listed_and_scored(self):
		proposal = Proposal(
			"bank.invoice_payment.ext", "proposal", "payment of RE-9", numbers=("re-2026-0042",)
		)
		found = build(payment(text="x", withdrawal=Decimal("5.00")), invoices=[purchase()], proposal=proposal)
		self.assertEqual(found[0]["reasons"], ["named_by_rule_engine"])

	def test_a_party_with_earlier_bookings_lists_its_invoices_with_the_count(self):
		rows = [earlier(30, PAYMENT_TO_SUPPLIER), earlier(60, PAYMENT_TO_SUPPLIER)]
		found = build(
			payment(text="x", withdrawal=Decimal("5.00"), counterparty_name="Someone"),
			invoices=[purchase(days=30)],
			earlier=rows,
		)
		self.assertEqual(found[0]["reasons"], ["party_has_earlier_bookings_with_this_counterparty:2"])

	def test_a_party_that_owns_the_counterparty_account_lists_its_invoices(self):
		found = build(
			payment(text="x", withdrawal=Decimal("5.00"), counterparty_name="Someone"),
			invoices=[purchase(days=30)],
			account_parties=[("Supplier", SUPPLIER.name)],
		)
		self.assertEqual(found[0]["reasons"], ["party_owns_counterparty_account"])

	def test_an_old_invoice_listed_by_its_party_only_is_left_out(self):
		kwargs = {
			"counterparty_name": "Example Supplies",
			"text": "x",
			"withdrawal": Decimal("5.00"),
		}
		recent = build(payment(**kwargs), invoices=[purchase(days=200)])
		old = build(payment(**kwargs), invoices=[purchase(days=201)])
		self.assertEqual(([entry["reasons"] for entry in recent], old), ([["party_name_in_row"]], []))

	def test_an_old_invoice_with_a_reason_of_its_own_is_kept(self):
		kwargs = {
			"counterparty_name": "Example Supplies",
			"text": "RE-2026-0042",
			"withdrawal": Decimal("5.00"),
		}
		found = build(payment(**kwargs), invoices=[purchase(days=250)])
		self.assertEqual(found[0]["reasons"], ["number_in_row_text", "party_name_in_row"])

	def test_the_direction_decides_which_kind_of_invoice_is_listed(self):
		invoices = [purchase(), sale()]
		self.assertEqual(by_type(build(payment(), invoices=invoices)), ["purchase_invoice"])
		self.assertEqual(
			by_type(build(receipt(text="x"), invoices=invoices)),
			["sales_invoice"],
		)

	def test_what_does_not_fit_is_not_listed(self):
		kwargs = {"text": "RE-2026-0042 and ACC-SINV-2026-00007"}
		after = purchase(days=-1)
		undated = purchase(invoice_date=None)
		other_currency = purchase(currency="USD")
		settled = purchase()
		closed = purchase(outstanding=Decimal(0))
		found = build(
			payment(**kwargs),
			invoices=[after, undated, other_currency, closed],
		)
		self.assertEqual(found, [])
		self.assertEqual(build(payment(**kwargs), invoices=[settled], paid={"re20260042"}), [])
		self.assertEqual(len(build(payment(**kwargs), invoices=[settled], paid={"other"})), 1)

	def test_an_opening_invoice_is_settled_by_the_number_in_its_text(self):
		opening = purchase(
			"EB-2026-00001", document="ACC-PINV-2026-00099", text="RE-2025-0007 Opening balance of 2026"
		)
		self.assertEqual(opening.keys, frozenset({"eb202600001", "accpinv202600099", "re20250007"}))
		self.assertEqual(build(payment(), invoices=[opening], paid={"re20250007"}), [])
		(named,) = build(payment(text="Payment RE-2025-0007"), invoices=[opening])
		self.assertEqual(
			(named["invoice"], named["text"], named["reasons"][0]),
			("EB-2026-00001", "RE-2025-0007 Opening balance of 2026", "number_in_row_text"),
		)

	def test_a_word_in_the_text_is_no_number_and_a_short_number_is_not_found_in_a_row(self):
		invoice = purchase("AB-12", document="PINV1", text="Opening balance")
		self.assertEqual(invoice.keys, frozenset({"ab12", "pinv1"}))
		self.assertEqual(
			build(
				payment(text="AB-12", withdrawal=Decimal("5.00"), counterparty_name="Someone"),
				invoices=[invoice],
			),
			[],
		)
		self.assertEqual(purchase("", document="", text="2026").keys, frozenset())

	def test_at_most_twelve_invoices_the_strongest_first(self):
		invoices = [purchase(f"RE-2026-{number:04d}", days=number) for number in range(1, 16)]
		found = build(payment(text="x"), invoices=invoices)
		self.assertEqual(len(found), 12)
		self.assertEqual(
			[entry["days_before_payment"] for entry in found],
			sorted(entry["days_before_payment"] for entry in found),
		)

	def test_equal_invoices_are_ordered_by_their_number(self):
		invoices = [purchase("B-100000", days=5), purchase("A-100000", days=5)]
		found = build(payment(text="x"), invoices=invoices)
		self.assertEqual([entry["invoice"] for entry in found], ["A-100000", "B-100000"])


class NumberKeyTest(TestCase):
	def test_a_key_is_lower_case_letters_and_digits(self):
		self.assertEqual(key("RE-2026/0042 "), "re20260042")
		self.assertEqual(key("Müller Büro"), "muellerbuero")

	def test_the_original_number_of_an_opening_invoice_is_the_first_word_of_its_text(self):
		opening = purchase("EB-1", text="RE-2025-0007 Opening balance of 2026")
		self.assertEqual(opening.original_number, "RE-2025-0007")
		for text in ("", "Opening balance", "2026 opening", "AB-12"):
			with self.subTest(text=text):
				self.assertEqual(purchase(text=text).original_number, "")


class PartyCandidatesTest(TestCase):
	def test_the_name_in_the_text_lists_a_supplier_for_a_withdrawal_only(self):
		row = payment(counterparty_name="Example Supplies", text="Order 55")
		found = build(row, parties=PARTIES)
		self.assertEqual(
			[(entry["type"], entry["party"], entry["reasons"]) for entry in found],
			[("supplier_party", "SUP-0001", ["name_in_row"])],
		)
		self.assertEqual(found[0]["party_name"], "Example Supplies GmbH")

	def test_a_customer_is_listed_for_a_deposit(self):
		found = build(receipt(counterparty_name="Example Trading Customer", text="Order 55"), parties=PARTIES)
		self.assertEqual(by_type(found), ["customer_party"])

	def test_half_of_the_significant_words_are_enough_and_legal_forms_do_not_count(self):
		parts = PartyRecord("Supplier", "SUP-0003", "Alpha Beta Gamma Delta")
		self.assertEqual(
			by_type(build(payment(counterparty_name="alpha beta", text="x"), parties=[parts])),
			["supplier_party"],
		)
		self.assertEqual(build(payment(counterparty_name="alpha", text="x"), parties=[parts]), [])
		legal = PartyRecord("Supplier", "SUP-0004", "Example GmbH")
		self.assertEqual(build(payment(counterparty_name="gmbh", text="x"), parties=[legal]), [])
		short = PartyRecord("Supplier", "SUP-0005", "ABC")
		self.assertEqual(build(payment(counterparty_name="abc", text="x"), parties=[short]), [])

	def test_a_party_with_earlier_bookings_is_listed_whatever_its_type(self):
		rows = [earlier(30, Shape("party", "Customer", CUSTOMER.name)), earlier(40, PAYMENT_TO_SUPPLIER)]
		found = build(payment(counterparty_name="Someone", text="x"), parties=PARTIES, earlier=rows)
		self.assertEqual(
			[(entry["party"], entry["reasons"]) for entry in found if entry["type"].endswith("_party")],
			[
				("CUS-0001", ["earlier_bookings_with_this_counterparty:1"]),
				("SUP-0001", ["earlier_bookings_with_this_counterparty:1"]),
			],
		)

	def test_the_owner_of_the_counterparty_account_is_listed_with_that_reason(self):
		found = build(
			payment(counterparty_name="Someone", text="x"),
			parties=PARTIES,
			account_parties=[("Supplier", "SUP-0002")],
		)
		self.assertEqual(
			[(entry["party"], entry["reasons"]) for entry in found],
			[("SUP-0002", ["party_owns_counterparty_account"])],
		)

	def test_the_owner_of_an_invoice_named_in_the_row_is_listed(self):
		found = build(
			payment(counterparty_name="Someone", text="RE-2026-0042"),
			invoices=[purchase()],
			parties=PARTIES,
		)
		self.assertEqual(by_type(found), ["purchase_invoice", "supplier_party"])
		self.assertEqual(found[1]["reasons"], ["owner_of_invoice_named_in_row"])

	def test_a_party_the_rules_listed_is_listed_and_one_nobody_knows_is_not(self):
		proposal = Proposal("r", "proposal", "booking", parties=("SUP-0002", "SUP-9999"))
		found = build(payment(counterparty_name="Someone", text="x"), parties=PARTIES, proposal=proposal)
		self.assertEqual(
			[(entry["party"], entry["reasons"]) for entry in found if entry["type"] == "supplier_party"],
			[("SUP-0002", ["listed_by_rule_engine"])],
		)

	def test_a_party_with_several_reasons_has_them_in_the_order_of_their_weight(self):
		proposal = Proposal("r", "proposal", "booking", parties=("SUP-0001",))
		found = build(
			payment(text="RE-2026-0042", counterparty_name="Example Supplies"),
			invoices=[purchase()],
			parties=PARTIES,
			earlier=[earlier(30, PAYMENT_TO_SUPPLIER)],
			account_parties=[("Supplier", "SUP-0001")],
			proposal=proposal,
		)
		party = next(entry for entry in found if entry["type"] == "supplier_party")
		self.assertEqual(
			party["reasons"],
			[
				"earlier_bookings_with_this_counterparty:1",
				"party_owns_counterparty_account",
				"name_in_row",
				"owner_of_invoice_named_in_row",
				"listed_by_rule_engine",
			],
		)

	def test_the_parties_are_ordered_by_strength_and_limited_to_six(self):
		parties = [PartyRecord("Supplier", f"SUP-{number:04d}", f"Name {number}") for number in range(1, 9)]
		rows = [
			earlier(day, Shape("party", "Supplier", f"SUP-{number:04d}"))
			for number in range(1, 9)
			for day in range(1, number + 1)
		]
		found = build(payment(counterparty_name="Someone", text="x"), parties=parties, earlier=rows)
		self.assertEqual(
			[entry["party"] for entry in found if entry["type"] == "supplier_party"],
			[f"SUP-{number:04d}" for number in (8, 7, 6, 5, 4, 3)],
		)

	def test_a_party_name_equal_to_its_title_is_shown_once(self):
		party = PartyRecord("Supplier", "Example Supplies", "Example Supplies")
		(entry,) = build(payment(counterparty_name="Example Supplies"), parties=[party])
		self.assertNotIn("party_name", entry)


class EarlierBookingTest(TestCase):
	def test_the_earlier_rows_are_grouped_by_what_they_were_booked_to(self):
		rows = [
			earlier(10, PAYMENT_TO_SUPPLIER, "10.00", ["RE-1"]),
			earlier(20, PAYMENT_TO_SUPPLIER, "20.00"),
			earlier(30, POSTING, "30.00"),
			earlier(5, None),
		]
		found = [entry for entry in build(payment(), earlier=rows) if entry["type"] == "earlier_booking"]
		self.assertEqual(
			found,
			[
				{
					"n": 1,
					"type": "earlier_booking",
					"booking": "payment Supplier SUP-0001",
					"shape": {"kind": "party", "party_type": "Supplier", "party": "SUP-0001"},
					"times": 2,
					"last_date": "2026-05-10",
					"last_amount": "10.00",
					"recent_payments": [
						{"date": "2026-05-10", "amount": "10.00", "settled": ["RE-1"]},
						{"date": "2026-04-30", "amount": "20.00"},
					],
					"reasons": ["same_counterparty_key"],
				},
				{
					"n": 2,
					"type": "earlier_booking",
					"booking": "posting to account Office supplies - EXT",
					"shape": {"kind": "account", "account": "Office supplies - EXT"},
					"times": 1,
					"last_date": "2026-04-20",
					"last_amount": "30.00",
					"recent_payments": [{"date": "2026-04-20", "amount": "30.00"}],
					"reasons": ["same_counterparty_key"],
				},
			],
		)

	def test_the_latest_payments_are_four_and_the_groups_four(self):
		rows = [earlier(day, PAYMENT_TO_SUPPLIER) for day in range(1, 7)]
		(entry,) = build(payment(), earlier=rows)
		self.assertEqual((entry["times"], len(entry["recent_payments"])), (6, 4))
		many = [earlier(day, Shape("account", account=f"Account {day}")) for day in range(1, 7)]
		self.assertEqual(len(build(payment(), earlier=many)), 4)

	def test_a_group_with_equal_counts_has_the_latest_row_first(self):
		rows = [earlier(30, POSTING), earlier(10, PAYMENT_TO_SUPPLIER)]
		found = build(payment(), earlier=rows)
		self.assertEqual(found[0]["booking"], "payment Supplier SUP-0001")

	def test_rows_of_the_day_of_the_row_or_later_are_not_used(self):
		rows = [earlier(0, PAYMENT_TO_SUPPLIER), earlier(-3, PAYMENT_TO_SUPPLIER)]
		self.assertEqual(build(payment(), earlier=rows), [])

	def test_rows_of_one_day_are_ordered_by_their_name(self):
		rows = [earlier(5, POSTING, name="BT-A"), earlier(5, POSTING, name="BT-B", amount="7.00")]
		(entry,) = build(payment(), earlier=rows)
		self.assertEqual(entry["last_amount"], "7.00")


class ProposalTest(TestCase):
	def test_the_proposal_of_the_rules_comes_last_without_the_counts(self):
		proposal = Proposal(
			"bank.party_payment.ext",
			"proposal",
			"payment Supplier SUP-0001 against Purchase Invoice ACC-PINV-1",
			reasons=(
				("invoice_number_found", {"numbers": "re-1", "kind": "purchase"}),
				("history_unanimous", {"count": 3, "date": date(2026, 5, 1), "amount": Decimal("5.50")}),
				("counts_only", {"count": 2}),
				("no_params", {}),
				("odd", {"value": (1, 2)}),
			),
		)
		found = build(payment(), invoices=[purchase()], proposal=proposal)
		self.assertEqual(by_type(found), ["purchase_invoice", "rule_engine_proposal"])
		self.assertEqual(
			found[-1],
			{
				"n": 2,
				"type": "rule_engine_proposal",
				"rule": "bank.party_payment.ext",
				"outcome": "proposal",
				"booking": "payment Supplier SUP-0001 against Purchase Invoice ACC-PINV-1",
				"reasons": [
					{"code": "invoice_number_found", "params": {"kind": "purchase"}},
					{"code": "history_unanimous", "params": {"date": "2026-05-01", "amount": "5.50"}},
					{"code": "counts_only"},
					{"code": "no_params"},
					{"code": "odd", "params": {"value": "(1, 2)"}},
				],
			},
		)

	def test_a_proposal_without_a_rule_or_reasons_is_shown_by_its_booking(self):
		(entry,) = build(payment(), proposal=Proposal(None, None, "posting to account X"))
		self.assertEqual(entry, {"n": 1, "type": "rule_engine_proposal", "booking": "posting to account X"})


class RowsWithoutCandidatesTest(TestCase):
	def test_a_row_that_does_not_say_what_it_is_has_no_candidates(self):
		invoices = [purchase()]
		for row in (
			payment(booking_date=None),
			payment(withdrawal=Decimal(0)),
			payment(currency=None),
			payment(deposit=Decimal(1)),
		):
			with self.subTest(row=row):
				self.assertEqual(build(row, invoices=invoices, parties=PARTIES), [])


class FactsTest(TestCase):
	def listed(self):
		return build(
			payment(counterparty_name="Someone"),
			invoices=[purchase(), purchase("RE-2026-0043", "50.00")],
			parties=PARTIES,
			earlier=[earlier(30, PAYMENT_TO_SUPPLIER)],
			proposal=Proposal("r", "proposal", "booking"),
		)

	def test_the_options_are_the_numbers_and_none(self):
		found = self.listed()
		provided = facts(found)
		self.assertEqual(provided["candidate_options"], ("1", "2", "3", "4", "5", "none"))
		self.assertEqual(provided["candidate_count"], 5)
		self.assertEqual(allowed_values(list(provided["candidate_options"])), provided["candidate_options"])

	def test_a_list_without_entries_offers_none_only(self):
		self.assertEqual(
			facts([]), {"candidate_options": ("none",), "candidate_context": "{}", "candidate_count": 0}
		)

	def test_the_context_is_the_json_of_the_pieces_in_order(self):
		found = self.listed()
		pieces = json.loads(facts(found)["candidate_context"])
		self.assertEqual(list(pieces), list(BLOCKS))
		self.assertEqual(
			{name: [entry["n"] for entry in entries] for name, entries in pieces.items()},
			{"candidates": [1, 2, 3], "earlier_bookings": [4], "rule_proposal": [5]},
		)

	def test_a_piece_without_entries_is_left_out(self):
		pieces = json.loads(facts(build(payment(), invoices=[purchase()]))["candidate_context"])
		self.assertEqual(list(pieces), ["candidates"])
		self.assertEqual(candidates.block("rule_proposal", build(payment(), invoices=[purchase()])), [])

	def test_non_ascii_text_stays_as_it_is(self):
		invoice = purchase(party_name="Müller Büro")
		self.assertIn("Müller Büro", facts(build(payment(), invoices=[invoice]))["candidate_context"])

	def test_the_facts_are_canonical(self):
		freeze(facts(self.listed()))

	def test_the_fact_declarations(self):
		self.assertEqual(
			[(fact.key, fact.type.value) for fact in CANDIDATE_FACTS],
			[
				("candidate_options", "text"),
				("candidate_context", "text"),
				("candidate_count", "number"),
				("document_readings", "text"),
			],
		)


class CandidateOfTest(TestCase):
	def provided(self):
		found = build(
			payment(),
			invoices=[purchase()],
			parties=PARTIES,
			earlier=[earlier(30, POSTING)],
		)
		return facts(found), found

	def test_an_option_gives_back_its_entry(self):
		provided, found = self.provided()
		for entry in found:
			with self.subTest(n=entry["n"]):
				self.assertEqual(candidate_of(provided, str(entry["n"])), entry)

	def test_none_and_an_option_the_list_does_not_have_give_nothing(self):
		provided, _found = self.provided()
		for option in ("none", "99", "", 1, None):
			with self.subTest(option=option):
				self.assertIsNone(candidate_of(provided, option))

	def test_facts_that_cannot_be_read_give_nothing(self):
		for provided in (
			{},
			{"candidate_context": None},
			{"candidate_context": "{not json"},
			{"candidate_context": "[1]"},
			{"candidate_context": '{"candidates":"x"}'},
			{"candidate_context": '{"candidates":[1,{"n":2}]}'},
		):
			with self.subTest(provided=provided):
				self.assertIsNone(candidate_of(provided, "1"))
		self.assertEqual(candidate_of({"candidate_context": '{"candidates":[1,{"n":2}]}'}, "2"), {"n": 2})

	def test_all_entries_come_back_in_the_order_of_their_numbers(self):
		provided, found = self.provided()
		self.assertEqual(entries_of(provided), found)
		self.assertEqual(entries_of({}), [])
		self.assertEqual(entries_of({"candidate_context": '{"candidates":[1,{"n":2}]}'}), [{"n": 2}])

	def test_the_entry_of_a_frozen_fact_is_found_as_well(self):
		provided, found = self.provided()
		self.assertEqual(candidate_of(freeze(provided), "1"), found[0])


class ProposalOfTest(TestCase):
	"""The proposal of the rules as the list takes it, from the preview its action built."""

	def preview(self, voucher, reasons=()):
		return {"action": "bank.invoice_payment", "voucher": voucher, "reasons": list(reasons)}

	def test_the_payment_of_an_invoice(self):
		voucher = {
			"doctype": "Payment Entry",
			"payment_type": "Pay",
			"party_type": "Supplier",
			"party": "SUP-0001",
			"invoice": "ACC-PINV-1",
			"paid_amount": Decimal("119.00"),
		}
		reasons = [{"code": "invoice_number_found", "params": {"numbers": "re-1", "kind": "purchase"}}]
		self.assertEqual(
			proposal_of("bank.history", self.preview(voucher, reasons)),
			Proposal(
				"bank.history",
				"proposal",
				"payment to Supplier SUP-0001, 119.00, against ACC-PINV-1",
				(("invoice_number_found", {"numbers": "re-1", "kind": "purchase"}),),
				("ACC-PINV-1",),
				("SUP-0001",),
			),
		)

	def test_the_receipt_on_a_party_with_several_invoices_and_the_receipt_on_account(self):
		voucher = {
			"doctype": "Payment Entry",
			"payment_type": "Receive",
			"party_type": "Customer",
			"party": "CUS-0001",
			"paid_amount": Decimal("50"),
			"references": [
				{"invoice": "ACC-SINV-1", "allocated_amount": Decimal(30)},
				{"invoice": "ACC-SINV-2", "allocated_amount": Decimal(20)},
				"odd",
			],
		}
		found = proposal_of("bank.history", self.preview(voucher))
		self.assertEqual(
			(found.booking, found.numbers, found.parties),
			(
				"receipt from Customer CUS-0001, 50.00, against ACC-SINV-1, ACC-SINV-2",
				("ACC-SINV-1", "ACC-SINV-2"),
				("CUS-0001",),
			),
		)
		on_account = proposal_of("bank.history", self.preview(voucher | {"references": []}))
		self.assertEqual(
			(on_account.booking, on_account.numbers), ("receipt from Customer CUS-0001, 50.00", ())
		)
		bare = proposal_of("bank.history", self.preview({"doctype": "Payment Entry"}))
		self.assertEqual((bare.booking, bare.numbers, bare.parties), ("payment to", (), ()))

	def test_a_posting_to_accounts(self):
		voucher = {
			"doctype": "Journal Entry",
			"lines": [
				{"account": "Bank fees", "debit": Decimal("7.50"), "credit": Decimal(0), "party": None},
				{"account": "Giro", "debit": Decimal(0), "credit": Decimal("7.50"), "party": "EMP-1"},
				{"account": "Giro", "debit": Decimal(0), "credit": Decimal(0), "party": "EMP-1"},
				"odd",
			],
		}
		found = proposal_of("bank.fee", self.preview(voucher))
		self.assertEqual(
			(found.booking, found.numbers, found.parties), ("posting Bank fees against Giro", (), ("EMP-1",))
		)
		self.assertEqual(
			proposal_of("bank.fee", self.preview({"doctype": "Journal Entry", "lines": 1})).booking, ""
		)
		credit_only = {"doctype": "Journal Entry", "lines": [{"account": "Giro", "credit": Decimal(1)}]}
		self.assertEqual(proposal_of("bank.fee", self.preview(credit_only)).booking, "")

	def test_a_preview_without_a_voucher_or_reasons_gives_a_proposal_without_a_booking(self):
		found = proposal_of("bank.history", {"action": "bank.history", "voucher": None, "reasons": "x"})
		self.assertEqual(found, Proposal("bank.history", "proposal", "", (), (), ()))
		odd = {"reasons": [{"code": "a", "params": "x"}, {"params": {}}, "b"]}
		self.assertEqual(proposal_of("bank.history", odd).reasons, (("a", {}),))
