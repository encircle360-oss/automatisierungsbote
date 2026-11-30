"""The payment to the party of the counterparty: every stage of the allocation, the parties that share an account,
the window of the invoice dates, cash discounts, several invoices, partial payments and overpayments."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.invoices import InvoiceSettings
from automatisierungsbote.packs.accounting.parties import Allocation, PaymentWindow, allocate_party_payment
from automatisierungsbote.packs.accounting.records import InvoiceKind, KnownParty, OpenInvoice
from automatisierungsbote.packs.accounting.results import Code, Status, reason
from automatisierungsbote.packs.accounting.settings import BankPostingSettings
from automatisierungsbote.packs.accounting.starter import starter_rules
from automatisierungsbote.tests.accounting_data import COMPANY, DAY, OTHER_COMPANY, SUPPLIER_IBAN, row

SUPPLIER = KnownParty("Supplier", "Supplier One")
SUPPLIER_2 = KnownParty("Supplier", "Supplier Two")
CUSTOMER = KnownParty("Customer", "Customer One")
BILL = OpenInvoice(
	"INV 77/2026",
	InvoiceKind.PURCHASE,
	COMPANY,
	"Supplier One",
	Decimal("59.50"),
	"EUR",
	posting_date=DAY - timedelta(days=5),
)
BILL_2 = replace(BILL, number="INV 78/2026", outstanding=Decimal("40.50"))
BILL_OTHER = replace(BILL, number="A-100", party="Supplier Two", outstanding=Decimal("75.00"))
SALE = OpenInvoice(
	"ACC-SINV-2027-00015",
	InvoiceKind.SALES,
	COMPANY,
	"Customer One",
	Decimal("238.00"),
	"EUR",
	posting_date=DAY - timedelta(days=14),
)
INVOICES = (BILL, BILL_2, BILL_OTHER, SALE)
PAYMENT = row(amount=Decimal("-59.50"), counterparty_iban=SUPPLIER_IBAN, text="Invoice INV 77/2026")
WINDOW = PaymentWindow()
NO_PATTERNS = InvoiceSettings()
BY_SUPPLIER = reason(Code.PARTY_FROM_MASTER_DATA, party="Supplier One", party_type="Supplier")


class PartyPaymentTest(TestCase):
	def allocate(
		self,
		payment=PAYMENT,
		parties=(SUPPLIER,),
		invoices=INVOICES,
		settings=NO_PATTERNS,
		window=WINDOW,
		on_account=False,
	):
		return allocate_party_payment(payment, parties, invoices, settings, window, on_account=on_account)

	def outcome(self, result):
		return result.status, result.codes()

	def test_a_named_invoice_paid_exactly_is_certain(self):
		result = self.allocate()
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(result.value, Allocation("Supplier", "Supplier One", ((BILL, Decimal("59.50")),)))
		self.assertEqual(
			result.reasons,
			(BY_SUPPLIER, reason(Code.INVOICES_NAMED, numbers=("INV 77/2026",), amount=Decimal("59.50"))),
		)

	def test_the_whole_number_names_the_invoice_without_a_pattern(self):
		inside = replace(PAYMENT, text="Payment INV 77/20261")
		self.assertEqual(self.outcome(self.allocate(inside))[1][-1], Code.INVOICE_AMOUNT_UNIQUE)
		lower = replace(PAYMENT, text=None, reference="inv 77/2026")
		self.assertEqual(self.allocate(lower).status, Status.CERTAIN)

	def test_a_pattern_of_the_settings_names_the_invoice(self):
		settings = InvoiceSettings(purchase_pattern=r"INV \d+/\d{4}")
		self.assertEqual(self.allocate(settings=settings).status, Status.CERTAIN)
		missing = replace(PAYMENT, text="Invoice INV 99/2026")
		self.assertEqual(
			self.outcome(self.allocate(missing, settings=settings)),
			(Status.NOT_CERTAIN, (Code.PARTY_FROM_MASTER_DATA, Code.NAMED_INVOICE_NOT_OPEN)),
		)
		broken = InvoiceSettings(purchase_pattern="(")
		self.assertEqual(
			self.allocate(settings=broken).reasons[-1],
			reason(Code.SETTING_INVALID, setting="purchase_pattern"),
		)

	def test_the_pattern_of_the_other_kind_does_not_count(self):
		settings = InvoiceSettings(sales_pattern="(")
		self.assertEqual(self.allocate(settings=settings).status, Status.CERTAIN)

	def test_several_named_invoices_paid_together_are_certain(self):
		both = replace(PAYMENT, amount=Decimal("-100.00"), text="INV 77/2026, INV 78/2026")
		result = self.allocate(both)
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(result.value.invoices, ((BILL, Decimal("59.50")), (BILL_2, Decimal("40.50"))))

	def test_several_named_invoices_paid_otherwise_are_not_certain(self):
		less = replace(PAYMENT, amount=Decimal("-90.00"), text="INV 77/2026, INV 78/2026")
		more = replace(less, amount=Decimal("-120.00"))
		self.assertEqual(self.outcome(self.allocate(less))[1][-1], Code.PARTIAL_PAYMENT)
		self.assertEqual(self.outcome(self.allocate(more))[1][-1], Code.OVERPAYMENT)

	def test_one_named_invoice_paid_in_part_is_certain_without_a_cash_discount(self):
		part = replace(PAYMENT, amount=Decimal("-20.00"))
		result = self.allocate(part)
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(result.value.invoices, ((BILL, Decimal("20.00")),))
		self.assertEqual(
			result.reasons[-1],
			reason(Code.PARTIAL_PAYMENT_NAMED, amount=Decimal("20.00"), outstanding=Decimal("59.50")),
		)

	def test_a_part_payment_that_may_take_a_cash_discount_is_not_certain(self):
		part = replace(PAYMENT, amount=Decimal("-58.31"))
		for until, expected in ((DAY, Status.NOT_CERTAIN), (DAY - timedelta(days=1), Status.CERTAIN)):
			with self.subTest(until=until):
				result = self.allocate(part, invoices=(replace(BILL, discount_until=until),))
				self.assertEqual(result.status, expected)
				if expected is Status.NOT_CERTAIN:
					self.assertEqual(
						result.reasons[-1],
						reason(Code.CASH_DISCOUNT_POSSIBLE, number="INV 77/2026", date=DAY),
					)

	def test_more_than_the_named_invoice_is_not_certain(self):
		more = replace(PAYMENT, amount=Decimal("-60.00"))
		self.assertEqual(self.outcome(self.allocate(more))[1][-1], Code.OVERPAYMENT)

	def test_exactly_one_open_invoice_of_the_amount_is_certain_without_a_number(self):
		debit = replace(PAYMENT, text="SEPA direct debit MREF+M-1")
		result = self.allocate(debit)
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(result.value.invoices, ((BILL, Decimal("59.50")),))
		self.assertEqual(
			result.reasons[-1], reason(Code.INVOICE_AMOUNT_UNIQUE, number="INV 77/2026", amount="59.50")
		)

	def test_a_customer_receipt_by_the_own_direct_debit_pays_the_one_invoice_of_its_amount(self):
		receipt = row(amount=Decimal("238.00"), text=None, mandate_reference="CUST-0001")
		result = self.allocate(receipt, parties=(CUSTOMER,))
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(result.value, Allocation("Customer", "Customer One", ((SALE, Decimal("238.00")),)))

	def test_several_open_invoices_of_the_amount_are_never_picked_without_a_period(self):
		older = replace(BILL, number="INV 70/2026", posting_date=date(2026, 11, 12))
		twin = replace(BILL, number="INV 79/2026", posting_date=date(2026, 12, 12))
		result = self.allocate(replace(PAYMENT, text=None), invoices=(older, twin))
		self.assertEqual(
			(result.status, result.reasons[-1], result.value),
			(
				Status.NOT_CERTAIN,
				reason(
					Code.SEVERAL_INVOICES_FIT, count=2, amount="59.50", numbers=("INV 70/2026", "INV 79/2026")
				),
				None,
			),
		)
		self.assertEqual(result.candidates, (older, twin))

	def test_several_open_invoices_of_the_amount_are_told_apart_by_the_period(self):
		monthly = tuple(
			replace(
				SALE,
				number=f"ACC-SINV-2027-000{day.month:02d}",
				outstanding=Decimal("49.00"),
				posting_date=day,
			)
			for day in (date(2026, 12, 1), date(2027, 1, 1))
		)
		december, january = monthly
		standing = row(amount=Decimal("49.00"), text=None)
		cases = {
			"the month of the row's date, proposed only": (
				standing,
				january,
				Code.INVOICE_OF_BOOKING_MONTH,
				True,
			),
			"a phrase of the current month": (
				replace(standing, text="Fee for the current month"),
				january,
				Code.INVOICE_OF_NAMED_PERIOD,
				False,
			),
			"a month by number and year": (
				replace(standing, text="Beitrag 12/2026"),
				december,
				Code.INVOICE_OF_NAMED_PERIOD,
				False,
			),
			"a month by name and year": (
				replace(standing, reference="Dezember 2026"),
				december,
				Code.INVOICE_OF_NAMED_PERIOD,
				False,
			),
			"an abbreviated name": (
				replace(standing, text="Dec. 2026 membership"),
				december,
				Code.INVOICE_OF_NAMED_PERIOD,
				False,
			),
		}
		for name, (payment, expected, code, by_date) in cases.items():
			with self.subTest(name):
				result = self.allocate(payment, parties=(CUSTOMER,), invoices=monthly)
				self.assertEqual(result.status, Status.CERTAIN)
				self.assertEqual(result.value.invoices, ((expected, Decimal("49.00")),))
				self.assertEqual((result.value.by_date, result.value.proposal_only), (by_date, by_date))
				self.assertEqual(result.reasons[-1].code, code)
				self.assertEqual(result.reasons[-1].param("period"), f"{expected.posting_date:%Y-%m}")

	def test_a_period_that_names_no_single_invoice_decides_nothing(self):
		monthly = tuple(
			replace(SALE, number=f"ACC-SINV-2027-000{index}", outstanding=Decimal("49.00"), posting_date=day)
			for index, day in enumerate((date(2026, 12, 1), date(2026, 12, 15), date(2027, 1, 1)))
		)
		standing = row(amount=Decimal("49.00"), text=None)
		cases = {
			"two invoices in the month named": replace(standing, text="12/2026"),
			"two months named": replace(standing, text="12/2026 and 01/2027"),
			"a month without an invoice": replace(standing, text="Oktober 2026"),
			"a quarter is no month": replace(standing, text="Q4/2026"),
		}
		for name, payment in cases.items():
			with self.subTest(name):
				result = self.allocate(payment, parties=(CUSTOMER,), invoices=monthly)
				self.assertEqual(self.outcome(result)[1][-1], Code.SEVERAL_INVOICES_FIT)
		without_date = (
			replace(monthly[2], posting_date=None),
			replace(monthly[2], number="X-1", posting_date=None),
		)
		result = self.allocate(
			standing, parties=(CUSTOMER,), invoices=without_date, window=PaymentWindow(31, None)
		)
		self.assertEqual(self.outcome(result)[1][-1], Code.PAYMENT_ON_ACCOUNT)

	def test_the_phrases_of_the_current_month_are_the_rule_s(self):
		monthly = tuple(
			replace(
				SALE,
				number=f"ACC-SINV-2027-000{day.month:02d}",
				outstanding=Decimal("49.00"),
				posting_date=day,
			)
			for day in (date(2026, 12, 1), date(2027, 1, 1))
		)
		payment = row(amount=Decimal("49.00"), text="Beitrag lfd. Monat")
		default = allocate_party_payment(payment, (CUSTOMER,), monthly, NO_PATTERNS, WINDOW, on_account=False)
		self.assertEqual(default.reasons[-1].code, Code.INVOICE_OF_NAMED_PERIOD)
		other = allocate_party_payment(
			payment,
			(CUSTOMER,),
			monthly,
			NO_PATTERNS,
			WINDOW,
			on_account=False,
			period_phrases=("monthly fee",),
		)
		self.assertEqual(other.reasons[-1].code, Code.INVOICE_OF_BOOKING_MONTH)

	def test_the_starter_phrases_read_the_current_calendar_month_of_a_collection(self):
		phrases = next(
			rule.parameters["period_phrases"]
			for rule in starter_rules(BankPostingSettings(company=SALE.company), "ext")[0]
			if rule.case == "customer_payment"
		)
		monthly = tuple(
			replace(
				SALE,
				number=f"ACC-SINV-2027-000{day.month:02d}",
				outstanding=Decimal("49.00"),
				posting_date=day,
			)
			for day in (date(2026, 12, 1), date(2027, 1, 1))
		)
		for text in (
			"Muster Beispiel / Paket inkl. Wartung den aktuellen Kalendermonat gemaess Vertrag vom 01.03.2025 / DA-01",
			"Muster Beispiel Leistungszeitraum laufender Kalendermonat",
			"Muster Beispiel fuer den laufenden Monat",
		):
			with self.subTest(text=text):
				result = allocate_party_payment(
					row(amount=Decimal("49.00"), text=text),
					(CUSTOMER,),
					monthly,
					NO_PATTERNS,
					WINDOW,
					on_account=False,
					period_phrases=phrases,
				)
				self.assertEqual(result.reasons[-1].code, Code.INVOICE_OF_NAMED_PERIOD)

	def allocate_monthly(self, text, months, **phrases):
		monthly = tuple(
			replace(
				SALE,
				number=f"ACC-SINV-{day.year}-000{day.month:02d}",
				outstanding=Decimal("49.00"),
				posting_date=day,
			)
			for day in months
		)
		return allocate_party_payment(
			row(amount=Decimal("49.00"), text=text),
			(CUSTOMER,),
			monthly,
			NO_PATTERNS,
			WINDOW,
			on_account=False,
			**phrases,
		)

	def test_a_phrase_of_the_last_month_selects_the_invoice_of_the_month_before_the_payment(self):
		result = self.allocate_monthly(
			"Muster Beispiel fuer den vergangenen Kalendermonat",
			(date(2026, 12, 1), date(2027, 1, 1)),
			last_month_phrases=("vergangenen Kalendermonat",),
		)
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(
			result.reasons[-1],
			reason(Code.INVOICE_OF_NAMED_PERIOD, number="ACC-SINV-2026-00012", period="2026-12"),
		)
		self.assertFalse(result.value.proposal_only)

	def test_a_phrase_whose_month_has_no_invoice_never_falls_back_to_the_month_of_the_row(self):
		months = (date(2026, 11, 1), date(2027, 1, 1))
		last = self.allocate_monthly(
			"Muster Beispiel den letzten Kalendermonat", months, last_month_phrases=("letzten Kalendermonat",)
		)
		self.assertEqual((last.status, last.value), (Status.NOT_CERTAIN, None))
		self.assertEqual(
			last.reasons[-2:],
			(
				reason(Code.NAMED_PERIOD_WITHOUT_INVOICE, period="2026-12"),
				reason(
					Code.SEVERAL_INVOICES_FIT,
					count=2,
					amount="49.00",
					numbers=("ACC-SINV-2026-00011", "ACC-SINV-2027-00001"),
				),
			),
		)
		self.assertEqual(len(last.candidates), 2)
		current = self.allocate_monthly("Beitrag lfd. Monat", (date(2026, 11, 1), date(2026, 12, 1)))
		self.assertEqual(current.reasons[-2], reason(Code.NAMED_PERIOD_WITHOUT_INVOICE, period="2027-01"))
		without = self.allocate_monthly("Muster Beispiel den letzten Kalendermonat", months)
		self.assertEqual(without.reasons[-1].code, Code.INVOICE_OF_BOOKING_MONTH)
		self.assertTrue(without.value.proposal_only)

	def test_a_period_written_with_numbers_wins_over_a_phrase_of_the_last_month(self):
		result = self.allocate_monthly(
			"Beitrag 11/2026 Vormonat",
			(date(2026, 11, 1), date(2026, 12, 1)),
			last_month_phrases=("Vormonat",),
		)
		self.assertEqual(result.reasons[-1].param("period"), "2026-11")

	def test_the_one_invoice_of_the_amount_is_paid_whatever_month_a_phrase_names(self):
		result = self.allocate_monthly(
			"Muster Vormonat", (date(2027, 1, 1),), last_month_phrases=("Vormonat",)
		)
		self.assertEqual(result.reasons[-1].code, Code.INVOICE_AMOUNT_UNIQUE)

	def test_without_a_fitting_invoice_the_payment_waits_or_goes_on_account(self):
		unknown = replace(PAYMENT, amount=Decimal("-12.34"), text=None)
		waiting = self.allocate(unknown)
		self.assertEqual(
			(waiting.status, waiting.reasons[1:]),
			(
				Status.NOT_CERTAIN,
				(
					reason(Code.NO_OPEN_INVOICE, count=1),
					reason(Code.PAYMENT_ON_ACCOUNT, party="Supplier One", amount="12.34"),
				),
			),
		)
		allowed = self.allocate(unknown, on_account=True)
		self.assertEqual(
			(allowed.status, allowed.value), (Status.CERTAIN, Allocation("Supplier", "Supplier One"))
		)

	def test_a_refund_from_a_supplier_goes_on_account(self):
		refund = replace(PAYMENT, amount=Decimal("59.50"), text=None)
		self.assertEqual(self.outcome(self.allocate(refund))[1][-1], Code.PAYMENT_ON_ACCOUNT)
		named = replace(refund, text="Refund INV 77/2026")
		self.assertEqual(self.outcome(self.allocate(named))[1][-1], Code.DIRECTION_DOES_NOT_FIT)

	def test_a_possible_cash_discount_keeps_the_payment_from_going_on_account(self):
		offered = replace(BILL, discount_until=DAY + timedelta(days=3))
		less = replace(PAYMENT, amount=Decimal("-58.31"), text=None)
		result = self.allocate(less, invoices=(offered,), on_account=True)
		self.assertEqual(
			(result.status, result.reasons[-1]),
			(
				Status.NOT_CERTAIN,
				reason(Code.CASH_DISCOUNT_POSSIBLE, number="INV 77/2026", date=DAY + timedelta(days=3)),
			),
		)
		more = replace(PAYMENT, amount=Decimal("-60.00"), text=None)
		self.assertEqual(
			self.outcome(self.allocate(more, invoices=(offered,)))[1][-1], Code.PAYMENT_ON_ACCOUNT
		)

	def test_a_shared_account_is_decided_by_the_one_invoice_of_the_amount(self):
		debit = replace(PAYMENT, amount=Decimal("-75.00"), text=None)
		result = self.allocate(debit, parties=(SUPPLIER, SUPPLIER_2))
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(
			result.value, Allocation("Supplier", "Supplier Two", ((BILL_OTHER, Decimal("75.00")),), True)
		)
		self.assertEqual(result.reasons[0], reason(Code.SHARED_IDENTIFIER, count=2, party_type="Supplier"))

	def test_a_shared_account_is_never_paid_on_account(self):
		debit = replace(PAYMENT, amount=Decimal("-12.34"), text=None)
		result = self.allocate(debit, parties=(SUPPLIER, SUPPLIER_2), on_account=True)
		self.assertEqual(
			self.outcome(result), (Status.NOT_CERTAIN, (Code.SHARED_IDENTIFIER, Code.NO_OPEN_INVOICE))
		)

	def test_a_shared_account_naming_invoices_of_two_parties_is_not_certain(self):
		both = replace(PAYMENT, amount=Decimal("-134.50"), text="INV 77/2026 A-100")
		result = self.allocate(both, parties=(SUPPLIER, SUPPLIER_2))
		self.assertEqual(
			result.reasons[-1], reason(Code.SEVERAL_INVOICES_NAMED, numbers=("A-100", "INV 77/2026"))
		)
		one = replace(PAYMENT, amount=Decimal("-75.00"), text="A-100")
		self.assertEqual(self.allocate(one, parties=(SUPPLIER, SUPPLIER_2)).value.party, "Supplier Two")

	def test_an_invoice_of_another_party_is_not_paid(self):
		other = replace(PAYMENT, amount=Decimal("-75.00"), text="A-100")
		self.assertEqual(
			self.allocate(other).reasons[-1],
			reason(Code.INVOICE_OF_OTHER_PARTY, number="A-100", party="Supplier Two"),
		)

	def test_the_window_of_the_invoice_dates(self):
		debit = replace(PAYMENT, text=None)
		cases = {
			"dated on the payment": (DAY, Status.CERTAIN),
			"31 days after": (DAY + timedelta(days=31), Status.CERTAIN),
			"32 days after": (DAY + timedelta(days=32), Status.NOT_CERTAIN),
			"without a date": (None, Status.NOT_CERTAIN),
			"a year before": (DAY - timedelta(days=365), Status.CERTAIN),
		}
		for name, (posted, expected) in cases.items():
			with self.subTest(name):
				invoice = replace(BILL, posting_date=posted)
				self.assertEqual(self.allocate(debit, invoices=(invoice,)).status, expected)
		narrow = PaymentWindow(invoice_after_payment=0, payment_after_invoice=10)
		for days, expected in ((-10, Status.CERTAIN), (-11, Status.NOT_CERTAIN), (1, Status.NOT_CERTAIN)):
			with self.subTest(days=days):
				invoice = replace(BILL, posting_date=DAY + timedelta(days=days))
				self.assertEqual(self.allocate(debit, invoices=(invoice,), window=narrow).status, expected)

	def test_a_named_invoice_outside_the_window_is_not_certain(self):
		late = replace(BILL, posting_date=date(2027, 3, 1))
		self.assertEqual(
			self.allocate(invoices=(late,)).reasons[-1],
			reason(Code.INVOICE_OUTSIDE_WINDOW, number="INV 77/2026", date=date(2027, 3, 1)),
		)

	def test_an_invoice_held_from_payment_is_not_paid(self):
		held = replace(BILL, on_hold=True)
		self.assertEqual(
			self.allocate(invoices=(held,)).reasons[-1],
			reason(Code.INVOICE_ON_HOLD, number="INV 77/2026"),
		)
		self.assertEqual(
			self.outcome(self.allocate(replace(PAYMENT, text=None), invoices=(held,)))[1][-1],
			Code.PAYMENT_ON_ACCOUNT,
		)

	def test_another_currency_is_not_paid(self):
		dollars = replace(BILL, currency="USD")
		self.assertEqual(
			self.allocate(invoices=(dollars,)).reasons[-1],
			reason(Code.CURRENCY_MISMATCH, row="EUR", invoice="USD"),
		)
		self.assertEqual(
			self.outcome(self.allocate(replace(PAYMENT, text=None), invoices=(dollars,)))[1][-1],
			Code.PAYMENT_ON_ACCOUNT,
		)

	def test_an_invoice_without_an_outstanding_amount_cannot_be_read(self):
		paid = replace(BILL, outstanding=Decimal(0))
		self.assertEqual(
			self.allocate(invoices=(paid,)).reasons[-1], reason(Code.FIELD_INVALID, field="outstanding")
		)

	def test_invoices_of_another_company_do_not_count(self):
		foreign = replace(BILL, company=OTHER_COMPANY)
		self.assertEqual(self.outcome(self.allocate(invoices=(foreign,)))[1][-1], Code.PAYMENT_ON_ACCOUNT)

	def test_what_the_row_lacks_is_named(self):
		cases = {
			"amount": (replace(PAYMENT, amount=None), "amount"),
			"currency": (replace(PAYMENT, currency=None), "currency"),
			"date": (replace(PAYMENT, booking_date=None), "booking_date"),
		}
		for name, (payment, field) in cases.items():
			with self.subTest(name):
				result = self.allocate(payment)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertEqual(result.reasons[-1].param("field"), field)

	def test_a_row_without_parties_of_invoices_is_no_case(self):
		employee = KnownParty("Employee", "EMP-0001")
		cases = {
			"no party": ((), reason(Code.NO_PARTY_OF_COUNTERPARTY)),
			"an employee": ((employee,), reason(Code.PARTY_TYPE_NOT_PAID, party_type=("Employee",))),
			"a customer and a supplier": (
				(CUSTOMER, SUPPLIER),
				reason(Code.PARTY_TYPE_NOT_PAID, party_type=("Customer", "Supplier")),
			),
		}
		for name, (parties, expected) in cases.items():
			with self.subTest(name):
				result = self.allocate(parties=parties)
				self.assertEqual((result.status, result.reasons), (Status.NOT_APPLICABLE, (expected,)))

	def test_a_window_contains_its_bounds(self):
		window = PaymentWindow(invoice_after_payment=2, payment_after_invoice=3)
		self.assertTrue(window.contains(DAY + timedelta(days=2), DAY))
		self.assertTrue(window.contains(DAY - timedelta(days=3), DAY))
		self.assertFalse(window.contains("2027-01-11", DAY))
