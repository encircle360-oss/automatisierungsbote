"""The payment of exactly one open invoice: named in the row, paid exactly, in its currency and direction, by an
IBAN of its party; and everything that is near it but not certain."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.invoices import (
	InvoiceSettings,
	check_chosen_invoice,
	match_invoice_payment,
)
from automatisierungsbote.packs.accounting.records import InvoiceKind, OpenInvoice
from automatisierungsbote.packs.accounting.results import Code, Status, reason
from automatisierungsbote.tests.accounting_data import (
	BROKEN_IBAN,
	COMPANY,
	CUSTOMER_IBAN,
	OTHER_COMPANY,
	STRANGER_IBAN,
	SUPPLIER_IBAN,
	row,
)

SETTINGS = InvoiceSettings(sales_pattern=r"RE-\d{4}-\d{4}")
SALES = OpenInvoice(
	"RE-2026-0015", InvoiceKind.SALES, COMPANY, "Customer One", Decimal("238.00"), "EUR", (CUSTOMER_IBAN,)
)
SALES_2 = replace(SALES, number="RE-2026-0016", outstanding=Decimal("119.00"))
PURCHASE = OpenInvoice(
	"INV 77/2026", InvoiceKind.PURCHASE, COMPANY, "Supplier One", Decimal("59.50"), "EUR", (SUPPLIER_IBAN,)
)
INVOICES = (SALES, SALES_2, PURCHASE)
PAYMENT = row(
	amount=Decimal("238.00"), counterparty_iban=CUSTOMER_IBAN, text="Invoice RE-2026-0015 thank you"
)
PURCHASE_PAYMENT = row(amount=Decimal("-59.50"), counterparty_iban=SUPPLIER_IBAN, text="Invoice INV 77/2026")


class InvoicePaymentTest(TestCase):
	def match(self, payment, invoices=INVOICES, settings=SETTINGS):
		return match_invoice_payment(payment, invoices, settings)

	def test_exactly_one_named_invoice_paid_exactly_is_certain(self):
		result = self.match(PAYMENT)
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(result.value, SALES)
		self.assertEqual(
			result.reasons,
			(
				reason(Code.INVOICE_NUMBER_FOUND, numbers="re-2026-0015", kind="sales"),
				reason(Code.AMOUNT_EQUALS_OUTSTANDING, amount="238.00"),
				reason(Code.COUNTERPARTY_IBAN_OF_PARTY, party="Customer One"),
			),
		)

	def test_a_purchase_invoice_without_a_pattern_is_named_by_its_whole_number(self):
		result = self.match(PURCHASE_PAYMENT)
		self.assertEqual((result.status, result.value), (Status.CERTAIN, PURCHASE))

	def test_a_number_glued_to_a_prefix_by_a_hyphen_is_named(self):
		glued = OpenInvoice(
			"RE2600123",
			InvoiceKind.SALES,
			COMPANY,
			"Customer One",
			Decimal("238.00"),
			"EUR",
			(CUSTOMER_IBAN,),
		)
		for settings in (InvoiceSettings(), InvoiceSettings(sales_pattern=r"RE\d{7}")):
			for text, expected in (
				("ABC-RE2600123", glued),
				("ABC-RE2600123 thank you", glued),
				("Payment XY-RE2600123", glued),
				("ABCRE2600123", None),
				("ABC-RE26001234", None),
			):
				with self.subTest(pattern=settings.sales_pattern, text=text):
					result = self.match(replace(PAYMENT, text=text), invoices=(glued,), settings=settings)
					self.assertEqual(result.value, expected, result.codes())

	def test_spellings_and_places_of_the_number_and_iban(self):
		cases = {
			"IBAN with blanks and lower case": replace(
				PAYMENT, counterparty_iban="de33 1234 5678 0000 0000 04"
			),
			"number in lower case": replace(PAYMENT, text="invoice re-2026-0015"),
			"number in the reference": replace(PAYMENT, text=None, reference="RE-2026-0015"),
			"number in the end-to-end reference": replace(
				PAYMENT, text="", end_to_end_reference="RE-2026-0015"
			),
			"number after a separator": replace(PAYMENT, text="SVWZ+RE-2026-0015/EREF+NOTPROVIDED"),
			"amount as deposit": replace(PAYMENT, amount=None, deposit=Decimal("238.0")),
		}
		for name, payment in cases.items():
			with self.subTest(name):
				self.assertEqual(self.match(payment).value, SALES)

	def test_the_iban_is_not_checked_when_it_or_the_party_iban_is_unknown(self):
		result = self.match(replace(PAYMENT, counterparty_iban=None))
		self.assertTrue(result.certain)
		self.assertEqual(
			result.reasons[-1], reason(Code.COUNTERPARTY_IBAN_NOT_CHECKED, field="counterparty_iban")
		)
		without = (replace(SALES, party_ibans=()), SALES_2)
		result = self.match(PAYMENT, invoices=without)
		self.assertTrue(result.certain)
		self.assertEqual(result.reasons[-1], reason(Code.COUNTERPARTY_IBAN_NOT_CHECKED, field="party_ibans"))
		self.assertTrue(self.match(PAYMENT, invoices=(replace(SALES, party_ibans=None),)).certain)

	def test_an_iban_unknown_to_the_party_is_certain_and_says_so(self):
		"""Whether the payer is known decides whether a person confirms, not whether the payment is this invoice's:
		the check of the party (`bank.counterparty_of_party`) keeps it from being posted without a person."""
		result = self.match(replace(PAYMENT, counterparty_iban=STRANGER_IBAN))
		self.assertEqual((result.status, result.value), (Status.CERTAIN, SALES))
		self.assertEqual(
			result.reasons[-1], reason(Code.COUNTERPARTY_IBAN_NOT_OF_PARTY, party="Customer One")
		)

	def test_a_named_invoice_that_does_not_fit_is_not_certain(self):
		cases = {
			"amount off by 0.01 up": (replace(PAYMENT, amount=Decimal("238.01")), INVOICES, Code.OVERPAYMENT),
			"amount off by 0.01 down": (
				replace(PAYMENT, amount=Decimal("237.99")),
				INVOICES,
				Code.PARTIAL_PAYMENT,
			),
			"wrong direction": (
				replace(PAYMENT, amount=Decimal("-238.00")),
				INVOICES,
				Code.DIRECTION_DOES_NOT_FIT,
			),
			"wrong currency": (replace(PAYMENT, currency="USD"), INVOICES, Code.CURRENCY_MISMATCH),
			"IBAN broken": (replace(PAYMENT, counterparty_iban=BROKEN_IBAN), INVOICES, Code.FIELD_INVALID),
			"outstanding zero": (PAYMENT, (replace(SALES, outstanding=Decimal(0)),), Code.FIELD_INVALID),
			"outstanding negative": (
				PAYMENT,
				(replace(SALES, outstanding=Decimal(-238)),),
				Code.FIELD_INVALID,
			),
			"outstanding a float": (PAYMENT, (replace(SALES, outstanding=238.0),), Code.FIELD_INVALID),
			"purchase paid by a deposit": (
				replace(PURCHASE_PAYMENT, amount=Decimal("59.50")),
				INVOICES,
				Code.DIRECTION_DOES_NOT_FIT,
			),
		}
		for name, (payment, invoices, code) in cases.items():
			with self.subTest(name):
				result = self.match(payment, invoices=invoices)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertIn(code, result.codes())
				self.assertIsNone(result.value)
				self.assertEqual(len(result.candidates), 1)

	def test_every_failing_check_is_named(self):
		result = self.match(
			replace(PAYMENT, amount=Decimal("-100.00"), currency="USD", counterparty_iban=STRANGER_IBAN)
		)
		self.assertEqual(
			result.codes(),
			(
				Code.INVOICE_NUMBER_FOUND,
				Code.COUNTERPARTY_IBAN_NOT_OF_PARTY,
				Code.DIRECTION_DOES_NOT_FIT,
				Code.CURRENCY_MISMATCH,
				Code.PARTIAL_PAYMENT,
			),
		)

	def test_several_invoices_named_are_not_certain(self):
		cases = {
			"two open invoices": (replace(PAYMENT, text="RE-2026-0015 RE-2026-0016"), INVOICES, 2),
			"an open and a paid invoice": (replace(PAYMENT, text="RE-2026-0015, RE-2026-0001"), INVOICES, 1),
			"one number, two invoices": (
				replace(PURCHASE_PAYMENT, text="INV 77/2026"),
				(PURCHASE, replace(PURCHASE, party="Supplier Two")),
				2,
			),
		}
		for name, (payment, invoices, count) in cases.items():
			with self.subTest(name):
				result = self.match(payment, invoices=invoices)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertEqual(result.codes(), (Code.SEVERAL_INVOICES_NAMED,))
				self.assertEqual(len(result.candidates), count)

	def test_amount_and_party_without_the_number_make_a_candidate_only(self):
		result = self.match(replace(PAYMENT, text="Thank you"))
		self.assertEqual(result.status, Status.NOT_CERTAIN)
		self.assertEqual(result.codes(), (Code.INVOICE_NUMBER_NOT_FOUND,))
		self.assertEqual(result.candidates, (SALES,))
		inside = self.match(replace(PURCHASE_PAYMENT, text="Invoice INV 77/20261"))
		self.assertEqual((inside.codes(), inside.candidates), ((Code.INVOICE_NUMBER_NOT_FOUND,), (PURCHASE,)))

	def test_a_number_that_is_not_open_is_not_certain(self):
		result = self.match(replace(PAYMENT, text="RE-2026-0001"))
		self.assertEqual(result.reasons, (reason(Code.NAMED_INVOICE_NOT_OPEN, number="re-2026-0001"),))
		self.assertEqual(result.candidates, (SALES,))
		elsewhere = (replace(SALES, company=OTHER_COMPANY),)
		self.assertEqual(self.match(PAYMENT, invoices=elsewhere).codes(), (Code.NAMED_INVOICE_NOT_OPEN,))

	def test_a_row_that_names_and_fits_nothing_is_not_applicable(self):
		cases = {
			"no number, no fitting amount": replace(PAYMENT, text="Thank you", amount=Decimal("5.00")),
			"no number, IBAN unknown": replace(PAYMENT, text="Thank you", counterparty_iban=None),
		}
		for name, payment in cases.items():
			with self.subTest(name):
				result = self.match(payment)
				self.assertEqual(
					(result.status, result.codes()), (Status.NOT_APPLICABLE, (Code.NO_INVOICE_NAMED,))
				)

	def test_invoices_that_cannot_be_named(self):
		odd = (replace(SALES, number=None), replace(SALES, kind="credit"), replace(SALES, number=" "))
		self.assertEqual(
			self.match(replace(PAYMENT, text="RE-2026-0015"), invoices=odd).codes(),
			(Code.NAMED_INVOICE_NOT_OPEN,),
		)

	def test_rows_and_settings_that_cannot_be_read(self):
		cases = {
			"amount unknown": (
				replace(PAYMENT, amount=None),
				SETTINGS,
				reason(Code.FIELD_UNKNOWN, field="amount"),
			),
			"currency unknown": (
				replace(PAYMENT, currency=None),
				SETTINGS,
				reason(Code.FIELD_UNKNOWN, field="currency"),
			),
			"no text at all": (
				replace(PAYMENT, text=None, reference=" "),
				SETTINGS,
				reason(Code.FIELD_UNKNOWN, field="text,reference,end_to_end_reference"),
			),
			"sales pattern invalid": (
				PAYMENT,
				InvoiceSettings(sales_pattern="RE-("),
				reason(Code.SETTING_INVALID, setting="sales_pattern"),
			),
			"purchase pattern invalid": (
				PAYMENT,
				InvoiceSettings(purchase_pattern=""),
				reason(Code.SETTING_INVALID, setting="purchase_pattern"),
			),
		}
		for name, (payment, settings, expected) in cases.items():
			with self.subTest(name):
				result = self.match(payment, settings=settings)
				self.assertEqual((result.status, result.reasons), (Status.NOT_CERTAIN, (expected,)))

	def test_without_any_pattern_the_whole_number_names_the_invoice(self):
		self.assertEqual(self.match(PAYMENT, settings=InvoiceSettings()).value, SALES)
		self.assertEqual(
			self.match(replace(PAYMENT, text="RE-2026-00150"), settings=InvoiceSettings()).codes(),
			(Code.INVOICE_NUMBER_NOT_FOUND,),
		)


class ChosenInvoiceTest(TestCase):
	"""An invoice a model chose is paid under the checks of a named invoice, without the claim that the row names it."""

	def test_an_invoice_paid_exactly_is_certain_without_the_claim_that_the_text_names_it(self):
		result = check_chosen_invoice(PURCHASE_PAYMENT, PURCHASE)
		self.assertEqual((result.status, result.value), (Status.CERTAIN, PURCHASE))
		self.assertEqual(
			result.reasons,
			(
				reason(Code.AMOUNT_EQUALS_OUTSTANDING, amount="59.50"),
				reason(Code.COUNTERPARTY_IBAN_OF_PARTY, party="Supplier One"),
			),
		)

	def test_what_is_wrong_with_the_payment_is_named(self):
		cases = (
			(replace(PURCHASE_PAYMENT, amount=Decimal("-10.00")), Code.PARTIAL_PAYMENT),
			(replace(PURCHASE_PAYMENT, amount=Decimal("-70.00")), Code.OVERPAYMENT),
			(replace(PURCHASE_PAYMENT, amount=Decimal("59.50")), Code.DIRECTION_DOES_NOT_FIT),
			(replace(PURCHASE_PAYMENT, currency="USD"), Code.CURRENCY_MISMATCH),
		)
		for payment, code in cases:
			with self.subTest(code=code):
				result = check_chosen_invoice(payment, PURCHASE)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertIn(code, result.codes())
				self.assertNotIn(Code.INVOICE_NUMBER_FOUND, result.codes())
				self.assertEqual(result.candidates, (PURCHASE,))

	def test_a_row_without_an_amount_or_a_currency_is_not_certain(self):
		for payment, code in (
			(replace(PURCHASE_PAYMENT, amount=None, withdrawal=None, deposit=None), Code.FIELD_UNKNOWN),
			(replace(PURCHASE_PAYMENT, currency=None), Code.FIELD_UNKNOWN),
		):
			with self.subTest(payment=payment):
				result = check_chosen_invoice(payment, PURCHASE)
				self.assertEqual((result.status, result.codes()), (Status.NOT_CERTAIN, (code,)))
