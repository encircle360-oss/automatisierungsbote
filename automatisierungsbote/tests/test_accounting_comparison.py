"""The shadow comparison of the accounting pack: what a person did with a row, against the preview of its shadow
decision. A row nobody has reconciled is pending; a row reconciled by exactly the voucher of the preview in substance
agrees; a row reconciled otherwise disagrees, with the reason and the voucher it was compared with."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import MappingProxyType
from unittest import TestCase

from automatisierungsbote.core.results import Agreement
from automatisierungsbote.packs.accounting.comparison import (
	InvoiceReference,
	Settlement,
	Voucher,
	VoucherLine,
	compare_settlement,
	same_booking,
)
from automatisierungsbote.packs.accounting.results import Code

DAY = date(2027, 1, 11)
ROW = "ACC-BTN-2027-00001"


def fee_preview(**changes) -> dict:
	"""The preview of a bank fee of 7.50: fee expense debit, bank credit."""
	voucher = {
		"doctype": "Journal Entry",
		"voucher_type": "Bank Entry",
		"posting_date": DAY,
		"user_remark": "Automatisierungsbote bank.fee v1",
		"cheque_no": ROW,
		"amount": Decimal("7.50"),
		"lines": [
			{
				"account": "Bank fees",
				"debit": Decimal("7.50"),
				"credit": Decimal(0),
				"party_type": None,
				"party": None,
			},
			{
				"account": "Giro",
				"debit": Decimal(0),
				"credit": Decimal("7.50"),
				"party_type": None,
				"party": None,
			},
		],
	}
	return {"action": "bank.fee", "status": "certain", "voucher": voucher | changes}


def fee_entry(name: str = "ACC-JV-2027-00001", **changes) -> Voucher:
	"""The Journal Entry a person posted for the fee, as the site reads it."""
	base = Voucher(
		"Journal Entry",
		name,
		DAY,
		lines=(
			VoucherLine("Giro", Decimal(0), Decimal("7.5"), cost_center="Main"),
			VoucherLine("Bank fees", Decimal("7.5"), Decimal(0), cost_center="Main"),
		),
	)
	return replace(base, **changes)


def wages_preview() -> dict:
	"""Net wages of 2,000.00 to an employee: the liability with its party debit, bank credit."""
	return fee_preview(
		lines=[
			{
				"account": "Net wages",
				"debit": Decimal(2000),
				"credit": Decimal(0),
				"party_type": "Employee",
				"party": "EMP-0001",
			},
			{
				"account": "Giro",
				"debit": Decimal(0),
				"credit": Decimal(2000),
				"party_type": None,
				"party": None,
			},
		],
		amount=Decimal(2000),
	)


def wages_entry(party: str | None = "EMP-0001", party_type: str | None = "Employee") -> Voucher:
	return fee_entry(
		lines=(
			VoucherLine("Net wages", Decimal(2000), Decimal(0), party_type, party),
			VoucherLine("Giro", Decimal(0), Decimal(2000)),
		)
	)


def payment_preview(**changes) -> dict:
	"""The payment of the sales invoice ACC-SINV-2027-00007 of 119.00 in full."""
	voucher = {
		"doctype": "Payment Entry",
		"payment_type": "Receive",
		"posting_date": DAY,
		"reference_no": ROW,
		"remarks": "Automatisierungsbote bank.invoice v1",
		"bank_ledger_account": "Giro",
		"party_type": "Customer",
		"party": "Example Customer",
		"invoice_doctype": "Sales Invoice",
		"invoice": "ACC-SINV-2027-00007",
		"amount": Decimal(119),
		"paid_amount": Decimal(119),
		"outstanding": Decimal(119),
		"allocated_amount": Decimal(119),
	}
	return {"action": "bank.invoice_payment", "status": "certain", "voucher": voucher | changes}


def payment_entry(**changes) -> Voucher:
	base = Voucher(
		"Payment Entry",
		"ACC-PAY-2027-00001",
		DAY,
		payment_type="Receive",
		party_type="Customer",
		party="Example Customer",
		paid_amount=Decimal("119.0"),
		bank_ledger_account="Giro",
		references=(InvoiceReference("Sales Invoice", "ACC-SINV-2027-00007", Decimal("119.0")),),
	)
	return replace(base, **changes)


def settled(*vouchers: Voucher, unallocated: object = Decimal(0), cancelled: bool = False) -> Settlement:
	return Settlement(ROW, cancelled, unallocated, vouchers)  # type: ignore[arg-type]


def verdict(preview, settlement) -> tuple:
	comparison = compare_settlement(preview, settlement)
	return comparison.agreement, comparison.reason.code, comparison.compared_with


class PendingTest(TestCase):
	def test_a_row_without_a_voucher_is_pending(self):
		self.assertEqual(
			verdict(fee_preview(), settled(unallocated=Decimal("7.5"))),
			(Agreement.PENDING, Code.ROW_NOT_RECONCILED, None),
		)

	def test_a_row_with_something_left_to_allocate_is_pending(self):
		for unallocated in (Decimal("2.5"), None):
			with self.subTest(unallocated=unallocated):
				self.assertEqual(
					verdict(fee_preview(), settled(fee_entry(), unallocated=unallocated)),
					(Agreement.PENDING, Code.ROW_PARTLY_RECONCILED, None),
				)

	def test_a_row_whose_voucher_was_cancelled_is_pending_again(self):
		"""ERPNext takes a cancelled voucher off the row, so the row has no voucher left."""
		self.assertEqual(
			verdict(fee_preview(), settled(unallocated=Decimal("7.5"))),
			(Agreement.PENDING, Code.ROW_NOT_RECONCILED, None),
		)


class AgreementTest(TestCase):
	def test_the_voucher_of_the_preview_agrees(self):
		self.assertEqual(
			verdict(fee_preview(), settled(fee_entry())),
			(Agreement.AGREED, Code.VOUCHER_AGREES, ("Journal Entry", "ACC-JV-2027-00001")),
		)

	def test_texts_the_voucher_type_an_extra_zero_line_and_an_unnamed_cost_center_do_not_count(self):
		entry = fee_entry(
			lines=(
				VoucherLine("Bank fees", Decimal("7.50"), Decimal(0), cost_center="Other"),
				VoucherLine("Giro", Decimal(0), Decimal("7.50")),
				VoucherLine("Rounding", Decimal(0), Decimal(0)),
			)
		)
		preview = fee_preview(voucher_type="Journal Entry", user_remark="", cheque_no="other")
		self.assertEqual(verdict(preview, settled(entry))[1], Code.VOUCHER_AGREES)

	def test_wage_tax_paid_against_a_liability_account_of_type_tax(self):
		"""The comparison reads the general ledger, not the account types: the liability payment the preview proposes
		agrees with the same posting by hand, and a posting to another tax account disagrees."""
		line = {"debit": Decimal(500), "credit": Decimal(0), "party_type": None, "party": None}
		preview = fee_preview(
			amount=Decimal(500),
			lines=[
				line | {"account": "Wage and church tax", "account_type": "Tax"},
				line
				| {"account": "Giro", "account_type": "Bank", "debit": Decimal(0), "credit": Decimal(500)},
			],
		) | {"action": "bank.liability_payment", "liability_accounts": ["Wage and church tax"]}
		entry = fee_entry(
			lines=(
				VoucherLine("Wage and church tax", Decimal(500), Decimal(0)),
				VoucherLine("Giro", Decimal(0), Decimal(500)),
			)
		)
		self.assertEqual(verdict(preview, settled(entry))[1], Code.VOUCHER_AGREES)
		other = replace(
			entry, lines=(VoucherLine("Value added tax", Decimal(500), Decimal(0)), entry.lines[1])
		)
		self.assertEqual(verdict(preview, settled(other))[1], Code.OTHER_ACCOUNTS)

	def test_a_party_counts_where_the_preview_names_one(self):
		self.assertEqual(verdict(wages_preview(), settled(wages_entry()))[1], Code.VOUCHER_AGREES)
		self.assertEqual(
			verdict(
				fee_preview(),
				settled(
					fee_entry(
						lines=(
							VoucherLine("Bank fees", Decimal("7.5"), Decimal(0), "Supplier", "Example Bank"),
							VoucherLine("Giro", Decimal(0), Decimal("7.5")),
						)
					)
				),
			)[1],
			Code.VOUCHER_AGREES,
		)

	def test_a_cost_center_counts_where_the_preview_names_one(self):
		preview = fee_preview(
			lines=[
				{
					"account": "Bank fees",
					"debit": Decimal("7.5"),
					"credit": Decimal(0),
					"cost_center": "Main",
				},
				{"account": "Giro", "debit": Decimal(0), "credit": Decimal("7.5")},
			]
		)
		self.assertEqual(verdict(preview, settled(fee_entry()))[1], Code.VOUCHER_AGREES)
		other = fee_entry(
			lines=(
				VoucherLine("Bank fees", Decimal("7.5"), Decimal(0), cost_center="Other"),
				VoucherLine("Giro", Decimal(0), Decimal("7.5"), cost_center="Main"),
			)
		)
		self.assertEqual(verdict(preview, settled(other))[1], Code.OTHER_COST_CENTER)

	def test_the_payment_of_the_invoice_agrees(self):
		self.assertEqual(
			verdict(payment_preview(), settled(payment_entry())),
			(Agreement.AGREED, Code.VOUCHER_AGREES, ("Payment Entry", "ACC-PAY-2027-00001")),
		)

	def test_a_reference_that_allocates_nothing_does_not_count(self):
		references = (
			InvoiceReference("Sales Invoice", "ACC-SINV-2027-00007", Decimal(119)),
			InvoiceReference("Sales Invoice", "ACC-SINV-2027-00008", Decimal(0)),
		)
		self.assertEqual(
			verdict(payment_preview(), settled(payment_entry(references=references)))[1], Code.VOUCHER_AGREES
		)

	def test_a_frozen_preview_as_the_engine_restores_it(self):
		preview = fee_preview()
		frozen = MappingProxyType(
			preview
			| {
				"voucher": MappingProxyType(
					preview["voucher"]
					| {"lines": tuple(MappingProxyType(line) for line in preview["voucher"]["lines"])}
				)
			}
		)
		self.assertEqual(verdict(frozen, settled(fee_entry()))[1], Code.VOUCHER_AGREES)


class DisagreementTest(TestCase):
	def test_a_cancelled_row_disagrees_with_the_row_itself(self):
		self.assertEqual(
			verdict(fee_preview(), settled(cancelled=True)),
			(Agreement.DISAGREED, Code.ROW_CANCELLED, ("Bank Transaction", ROW)),
		)

	def test_several_vouchers_disagree_with_the_first_by_name(self):
		first = fee_entry("ACC-JV-2027-00002", lines=(VoucherLine("Bank fees", Decimal(5), Decimal(0)),))
		second = fee_entry("ACC-JV-2027-00003", lines=(VoucherLine("Bank fees", Decimal("2.5"), Decimal(0)),))
		comparison = compare_settlement(fee_preview(), settled(second, first))
		self.assertEqual(
			(comparison.agreement, comparison.reason.code, comparison.compared_with),
			(Agreement.DISAGREED, Code.SEVERAL_VOUCHERS, ("Journal Entry", "ACC-JV-2027-00002")),
		)
		self.assertEqual(comparison.reason.detail, "2")

	def test_a_preview_without_a_voucher_disagrees_once_a_person_has_posted_one(self):
		for preview in ({"status": "not certain", "voucher": None}, None, {"voucher": "a voucher"}):
			with self.subTest(preview=preview):
				self.assertEqual(
					verdict(preview, settled(fee_entry())),
					(Agreement.DISAGREED, Code.NO_VOUCHER_PROPOSED, ("Journal Entry", "ACC-JV-2027-00001")),
				)

	def test_another_kind_of_voucher(self):
		cases = {
			"a payment for a journal entry": (fee_preview(), payment_entry()),
			"a journal entry for a payment": (payment_preview(), fee_entry()),
			"a payment of the other direction": (payment_preview(), payment_entry(payment_type="Pay")),
			"another document": (fee_preview(), Voucher("Expense Claim", "HR-EXP-2027-00001", DAY)),
		}
		for label, (preview, voucher) in cases.items():
			with self.subTest(label):
				self.assertEqual(verdict(preview, settled(voucher))[1], Code.OTHER_VOUCHER_KIND)

	def test_other_accounts(self):
		entry = fee_entry(
			lines=(
				VoucherLine("Office costs", Decimal("7.5"), Decimal(0)),
				VoucherLine("Giro", Decimal(0), Decimal("7.5")),
			)
		)
		comparison = compare_settlement(fee_preview(), settled(entry))
		self.assertEqual(comparison.reason.code, Code.OTHER_ACCOUNTS)
		self.assertEqual(comparison.compared_with, ("Journal Entry", "ACC-JV-2027-00001"))

	def test_other_amounts_or_sides_or_split_lines(self):
		cases = {
			"amount": (
				VoucherLine("Bank fees", Decimal("7.51"), Decimal(0)),
				VoucherLine("Giro", Decimal(0), Decimal("7.51")),
			),
			"sides": (
				VoucherLine("Bank fees", Decimal(0), Decimal("7.5")),
				VoucherLine("Giro", Decimal("7.5"), Decimal(0)),
			),
			"split": (
				VoucherLine("Bank fees", Decimal(5), Decimal(0)),
				VoucherLine("Bank fees", Decimal("2.5"), Decimal(0)),
				VoucherLine("Giro", Decimal(0), Decimal("7.5")),
			),
		}
		for label, lines in cases.items():
			with self.subTest(label):
				self.assertEqual(
					verdict(fee_preview(), settled(fee_entry(lines=lines)))[1], Code.OTHER_AMOUNTS
				)

	def test_another_party_or_none_where_the_preview_names_one(self):
		for party, party_type in (("EMP-0002", "Employee"), (None, None), ("EMP-0001", "Supplier")):
			with self.subTest(party=party, party_type=party_type):
				self.assertEqual(
					verdict(wages_preview(), settled(wages_entry(party, party_type)))[1], Code.OTHER_PARTY
				)

	def test_another_posting_date(self):
		for voucher in (fee_entry(posting_date=date(2027, 1, 12)), payment_entry(posting_date=None)):
			preview = fee_preview() if voucher.doctype == "Journal Entry" else payment_preview()
			with self.subTest(voucher=voucher.doctype):
				self.assertEqual(verdict(preview, settled(voucher))[1], Code.OTHER_DATE)

	def test_a_payment_of_another_invoice_amount_party_or_bank(self):
		cases = {
			Code.OTHER_INVOICE: [
				payment_entry(
					references=(InvoiceReference("Sales Invoice", "ACC-SINV-2027-00008", Decimal(119)),)
				),
				payment_entry(
					references=(InvoiceReference("Purchase Invoice", "ACC-SINV-2027-00007", Decimal(119)),)
				),
				payment_entry(
					references=(
						InvoiceReference("Sales Invoice", "ACC-SINV-2027-00007", Decimal(100)),
						InvoiceReference("Sales Invoice", "ACC-SINV-2027-00008", Decimal(19)),
					)
				),
				payment_entry(references=()),
			],
			Code.OTHER_ALLOCATION: [
				payment_entry(
					references=(InvoiceReference("Sales Invoice", "ACC-SINV-2027-00007", Decimal(100)),)
				),
			],
			Code.OTHER_AMOUNTS: [payment_entry(paid_amount=Decimal(120))],
			Code.OTHER_PARTY: [
				payment_entry(party="Other Customer"),
				payment_entry(party_type="Supplier"),
			],
			Code.OTHER_ACCOUNTS: [
				payment_entry(bank_ledger_account="Savings"),
				payment_entry(deductions=(VoucherLine("Discounts", Decimal(1), Decimal(0)),)),
			],
		}
		for code, vouchers in cases.items():
			for voucher in vouchers:
				with self.subTest(code=code, voucher=voucher):
					self.assertEqual(verdict(payment_preview(), settled(voucher))[1], code)

	def test_a_deduction_of_nothing_does_not_count(self):
		voucher = payment_entry(deductions=(VoucherLine("Discounts", Decimal(0), Decimal(0)),))
		self.assertEqual(verdict(payment_preview(), settled(voucher))[1], Code.VOUCHER_AGREES)

	def test_a_preview_whose_voucher_cannot_be_read_disagrees(self):
		cases = {
			"doctype": fee_preview(doctype="Sales Invoice"),
			"lines": fee_preview(lines="two lines"),
			"line": fee_preview(lines=["a line"]),
			"account": fee_preview(lines=[{"account": 7, "debit": Decimal(1), "credit": Decimal(0)}]),
			"amount": fee_preview(lines=[{"account": "Giro", "debit": 7.5, "credit": Decimal(0)}]),
			"negative": fee_preview(lines=[{"account": "Giro", "debit": Decimal(-1), "credit": Decimal(0)}]),
			"party": fee_preview(
				lines=[{"account": "Giro", "debit": Decimal(1), "credit": Decimal(0), "party": 3}]
			),
		}
		for label, preview in cases.items():
			with self.subTest(label):
				self.assertEqual(
					verdict(preview, settled(fee_entry())),
					(Agreement.DISAGREED, Code.FIELD_INVALID, ("Journal Entry", "ACC-JV-2027-00001")),
				)


def party_preview(*references, unallocated="0") -> dict:
	"""A payment from the customer of the counterparty's account, allocated to the invoices given as (name, amount)."""
	voucher = payment_preview()["voucher"]
	for key in ("invoice_doctype", "invoice", "outstanding", "allocated_amount"):
		del voucher[key]
	voucher |= {
		"references": [
			{"invoice_doctype": "Sales Invoice", "invoice": name, "allocated_amount": Decimal(amount)}
			for name, amount in references
		],
		"unallocated_amount": Decimal(unallocated),
	}
	return {"action": "bank.party_payment", "status": "certain", "voucher": voucher}


class PaymentToThePartyTest(TestCase):
	"""A payment to the party of the counterparty compares the set of invoices with their allocations, and a payment
	on account is a case of its own."""

	def test_several_invoices_agree_in_any_order(self):
		preview = party_preview(("ACC-SINV-2027-00008", "19"), ("ACC-SINV-2027-00007", "100"))
		voucher = payment_entry(
			references=(
				InvoiceReference("Sales Invoice", "ACC-SINV-2027-00007", Decimal(100)),
				InvoiceReference("Sales Invoice", "ACC-SINV-2027-00008", Decimal(19)),
				InvoiceReference("Sales Invoice", "ACC-SINV-2027-00009", Decimal(0)),
			)
		)
		self.assertEqual(verdict(preview, settled(voucher))[1], Code.VOUCHER_AGREES)

	def test_another_set_of_invoices_or_allocations_disagrees(self):
		preview = party_preview(("ACC-SINV-2027-00007", "100"), ("ACC-SINV-2027-00008", "19"))
		cases = {
			Code.OTHER_INVOICE: payment_entry(),
			Code.OTHER_ALLOCATION: payment_entry(
				references=(
					InvoiceReference("Sales Invoice", "ACC-SINV-2027-00007", Decimal(90)),
					InvoiceReference("Sales Invoice", "ACC-SINV-2027-00008", Decimal(29)),
				)
			),
		}
		for code, voucher in cases.items():
			with self.subTest(code=code):
				self.assertEqual(verdict(preview, settled(voucher))[1], code)

	def test_a_payment_on_account_agrees_only_with_one_on_account(self):
		preview = party_preview(unallocated="119")
		self.assertEqual(verdict(preview, settled(payment_entry(references=())))[1], Code.VOUCHER_AGREES)
		self.assertEqual(verdict(preview, settled(payment_entry()))[1], Code.OTHER_INVOICE)

	def test_references_that_cannot_be_read_disagree(self):
		voucher = party_preview()["voucher"]
		for references in (
			"two",
			["one"],
			[{"invoice_doctype": "Sales Invoice", "invoice": 7, "allocated_amount": Decimal(1)}],
			[{"invoice_doctype": "Sales Invoice", "invoice": "A", "allocated_amount": 1.5}],
		):
			with self.subTest(references=references):
				preview = {"voucher": voucher | {"references": references}}
				self.assertEqual(verdict(preview, settled(payment_entry()))[1:2], (Code.FIELD_INVALID,))


def choice_preview(voucher=None, candidate=None) -> dict:
	"""The preview of the booking of the candidate a model chose."""
	return {
		"action": "bank.candidate_choice",
		"status": "certain",
		"voucher": voucher,
		"candidate": candidate,
	}


class SameBookingTest(TestCase):
	"""A cross-check confirms the proposal of the rules when its preview books what the proposal books."""

	def test_the_same_payment_of_the_same_invoice_is_the_same_booking(self):
		self.assertTrue(same_booking(payment_preview(), payment_preview()))
		self.assertTrue(same_booking(payment_preview(), choice_preview(payment_preview()["voucher"])))

	def test_a_payment_to_the_party_allocated_to_the_invoice_is_the_same_booking_as_the_payment_of_it(self):
		to_party = party_preview(("ACC-SINV-2027-00007", "119"))
		self.assertTrue(same_booking(payment_preview(), to_party))
		self.assertTrue(same_booking(to_party, payment_preview()))
		self.assertFalse(same_booking(party_preview(), payment_preview()))
		self.assertFalse(same_booking(to_party, party_preview(("ACC-SINV-2027-00008", "119"))))

	def test_another_invoice_amount_party_account_or_date_books_something_else(self):
		for changes in (
			{"invoice": "ACC-SINV-2027-00008"},
			{"allocated_amount": Decimal(100)},
			{"paid_amount": Decimal(100)},
			{"party": "Other Customer"},
			{"bank_ledger_account": "Kasse"},
			{"posting_date": date(2027, 1, 12)},
			{"payment_type": "Pay"},
		):
			with self.subTest(changes=changes):
				self.assertFalse(same_booking(payment_preview(), payment_preview(**changes)))

	def test_a_journal_entry_books_the_same_by_its_lines(self):
		self.assertTrue(same_booking(fee_preview(), fee_preview()))
		self.assertFalse(
			same_booking(fee_preview(), fee_preview(lines=fee_preview()["voucher"]["lines"][:1]))
		)
		self.assertFalse(same_booking(fee_preview(), fee_preview(lines="none")))
		self.assertFalse(same_booking(fee_preview(), payment_preview()))

	def test_the_tax_payment_counts_by_the_sum_of_its_accounts(self):
		split = fee_preview(
			lines=[
				{"account": "Bank fees", "debit": Decimal("4.00"), "credit": Decimal(0)},
				{"account": "Bank fees", "debit": Decimal("3.50"), "credit": Decimal(0)},
				{"account": "Giro", "debit": Decimal(0), "credit": Decimal("7.50")},
			]
		)
		proposed = split | {"action": "bank.tax_payment"}
		self.assertTrue(same_booking(proposed, fee_preview()))
		self.assertFalse(same_booking(split, fee_preview()))

	def test_a_preview_that_names_the_proposal_as_its_candidate_stands_for_it(self):
		naming = choice_preview(None, {"n": "3", "type": "rule_engine_proposal"})
		self.assertTrue(same_booking(payment_preview(), naming))
		self.assertFalse(
			same_booking(payment_preview(), choice_preview(None, {"n": "1", "type": "purchase_invoice"}))
		)
		self.assertFalse(same_booking(payment_preview(), choice_preview(None, None)))
		self.assertFalse(same_booking(payment_preview(), choice_preview(None, "3")))

	def test_a_proposal_without_a_voucher_is_confirmed_by_nothing(self):
		naming = choice_preview(None, {"n": "3", "type": "rule_engine_proposal"})
		self.assertFalse(same_booking({"voucher": None}, naming))
		self.assertFalse(same_booking({"action": "bank.fee"}, fee_preview()))

	def test_previews_and_vouchers_that_cannot_be_read_book_nothing_the_same(self):
		self.assertFalse(same_booking(None, payment_preview()))
		self.assertFalse(same_booking(payment_preview(), "preview"))
		self.assertFalse(same_booking(payment_preview(), {"voucher": "payment"}))
		self.assertFalse(same_booking(payment_preview(), {"voucher": {"doctype": "Sales Invoice"}}))
		self.assertFalse(same_booking(payment_preview(), payment_preview(paid_amount="119")))
		self.assertFalse(same_booking(payment_preview(), payment_preview(references="x")))
