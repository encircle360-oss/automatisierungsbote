"""Payments against posted liabilities: wage tax, church tax, social security, VAT prepayment and net wages, each
paid to its payee exactly as open, in the period the reference quotes."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.liabilities import (
	LiabilityPayee,
	LiabilityPayment,
	match_liability_payment,
)
from automatisierungsbote.packs.accounting.records import OpenLiability
from automatisierungsbote.packs.accounting.results import (
	Code,
	Posting,
	PostingLine,
	Role,
	Side,
	Status,
	reason,
)
from automatisierungsbote.tests.accounting_data import (
	BROKEN_IBAN,
	COMPANY,
	DAY,
	EMPLOYEE_IBAN,
	OTHER_COMPANY,
	STRANGER_IBAN,
	TAX_OFFICE_IBAN,
	row,
)

CREDITOR_ID = "DE98ZZZ09999999999"
PAYEES = (
	LiabilityPayee(("wage_tax", "church_tax"), ibans=(TAX_OFFICE_IBAN,)),
	LiabilityPayee(("vat_prepayment",), ibans=(TAX_OFFICE_IBAN,)),
	LiabilityPayee(("social_security",), creditor_ids=(CREDITOR_ID,)),
	LiabilityPayee(("net_wages",), ibans=(EMPLOYEE_IBAN,), party="Employee One"),
)
WAGE_TAX = OpenLiability("wage_tax", COMPANY, Decimal("412.50"), "2026-11")
CHURCH_TAX = OpenLiability("church_tax", COMPANY, Decimal("33.00"), "2026-11")
VAT = OpenLiability("vat_prepayment", COMPANY, Decimal("1190.00"), "2026-11")
SOCIAL = OpenLiability("social_security", COMPANY, Decimal("980.40"), "2026-11")
NET_WAGES = OpenLiability("net_wages", COMPANY, Decimal("2500.00"), "2026-11", party="Employee One")
OTHER_NET_WAGES = replace(NET_WAGES, party="Employee Two")
LIABILITIES = (WAGE_TAX, CHURCH_TAX, VAT, SOCIAL, NET_WAGES, OTHER_NET_WAGES)
WAGE_TAX_PAYMENT = row(
	amount=Decimal("-412.50"), counterparty_iban=TAX_OFFICE_IBAN, text="StNr 000/000/00000 LSt 11/2026"
)


def payment(amount: str, **fields):
	return replace(WAGE_TAX_PAYMENT, amount=Decimal(amount), **fields)


class LiabilityPaymentTest(TestCase):
	def match(self, paid, liabilities=LIABILITIES, payees=PAYEES):
		return match_liability_payment(paid, liabilities, payees)

	def test_one_liability_paid_exactly_is_certain(self):
		result = self.match(WAGE_TAX_PAYMENT)
		self.assertEqual(result.status, Status.CERTAIN)
		lines = (
			PostingLine(Role.LIABILITY, Side.DEBIT, Decimal("412.50"), qualifier="wage_tax"),
			PostingLine(Role.BANK, Side.CREDIT, Decimal("412.50"), qualifier="giro"),
		)
		self.assertEqual(result.value, LiabilityPayment((WAGE_TAX,), Posting(DAY, "EUR", lines)))
		self.assertEqual(
			result.reasons,
			(
				reason(Code.LIABILITY_MATCHED, roles="wage_tax", period="2026-11", amount="412.50"),
				reason(Code.PERIOD_MATCHES_REFERENCE, period="2026-11"),
			),
		)

	def test_the_set_of_one_payee_and_period_is_one_explanation(self):
		result = self.match(payment("-445.50"))
		self.assertTrue(result.certain)
		self.assertEqual(result.value.liabilities, (WAGE_TAX, CHURCH_TAX))
		self.assertEqual(
			result.value.posting.lines,
			(
				PostingLine(Role.LIABILITY, Side.DEBIT, Decimal("412.50"), qualifier="wage_tax"),
				PostingLine(Role.LIABILITY, Side.DEBIT, Decimal("33.00"), qualifier="church_tax"),
				PostingLine(Role.BANK, Side.CREDIT, Decimal("445.50"), qualifier="giro"),
			),
		)

	def test_each_kind_of_liability(self):
		quarter = replace(VAT, period="2026-Q4")
		cases = {
			"VAT prepayment": (payment("-1190.00", text="USt 2026-11"), LIABILITIES, (VAT,)),
			"VAT prepayment of a quarter": (payment("-1190.00", text="USt Q4/2026"), (quarter,), (quarter,)),
			"social security by creditor id": (
				payment(
					"-980.40", counterparty_iban=None, creditor_id="de98 zzz 09999999999", text="Beitrag"
				),
				LIABILITIES,
				(SOCIAL,),
			),
			"net wages of one employee": (
				payment("-2500.00", counterparty_iban=EMPLOYEE_IBAN, text="Lohn 11/2026"),
				LIABILITIES,
				(NET_WAGES,),
			),
		}
		for name, (paid, liabilities, expected) in cases.items():
			with self.subTest(name):
				result = self.match(paid, liabilities=liabilities)
				self.assertEqual(result.status, Status.CERTAIN)
				self.assertEqual(result.value.liabilities, expected)

	def test_a_reference_without_a_period_is_said_so(self):
		result = self.match(payment("-412.50", text="Lohnsteuer"))
		self.assertTrue(result.certain)
		self.assertEqual(result.reasons[-1], reason(Code.PERIOD_NOT_IN_REFERENCE))

	def test_two_open_months(self):
		october = replace(WAGE_TAX, period="2026-10")
		liabilities = (*LIABILITIES, october)
		several = self.match(payment("-412.50", text="Lohnsteuer"), liabilities=liabilities)
		self.assertEqual(several.status, Status.NOT_CERTAIN)
		self.assertEqual(several.reasons, (reason(Code.SEVERAL_LIABILITIES_MATCH, count=2),))
		self.assertEqual(len(several.candidates), 2)
		self.assertEqual(self.match(WAGE_TAX_PAYMENT, liabilities=liabilities).value.liabilities, (WAGE_TAX,))
		both = self.match(payment("-825.00", text="Lohnsteuer"), liabilities=liabilities)
		self.assertEqual(both.codes(), (Code.NO_LIABILITY_MATCHES_AMOUNT,))

	def test_near_misses_are_not_certain(self):
		cases = {
			"amount off by 0.01": (payment("-412.51"), Code.NO_LIABILITY_MATCHES_AMOUNT),
			"other period quoted": (payment("-412.50", text="LSt 12/2026"), Code.PERIOD_MISMATCH),
			"liability of another company": (
				replace(WAGE_TAX_PAYMENT, company=OTHER_COMPANY),
				Code.NO_LIABILITY_MATCHES_AMOUNT,
			),
		}
		for name, (paid, code) in cases.items():
			with self.subTest(name):
				result = self.match(paid)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertEqual(result.codes(), (code,))
				self.assertIsNone(result.value)
		mismatch = self.match(payment("-412.50", text="LSt 12/2026"))
		self.assertEqual(mismatch.reasons[0].param("quoted"), "2026-12")
		self.assertEqual(len(mismatch.candidates), 1)

	def test_liabilities_that_cannot_be_read_explain_nothing(self):
		odd = (
			replace(WAGE_TAX, amount=412.5),
			replace(WAGE_TAX, period="November"),
			replace(WAGE_TAX, amount=None),
		)
		self.assertEqual(
			self.match(WAGE_TAX_PAYMENT, liabilities=odd).codes(), (Code.NO_LIABILITY_MATCHES_AMOUNT,)
		)

	def test_rows_that_are_no_liability_payment(self):
		cases = {
			"a refund": (payment("412.50"), Code.DIRECTION_DOES_NOT_FIT),
			"a stranger": (
				payment("-412.50", counterparty_iban=STRANGER_IBAN),
				Code.COUNTERPARTY_NOT_A_PAYEE,
			),
			"another employee": (
				payment("-2500.00", counterparty_iban=STRANGER_IBAN, text="Lohn"),
				Code.COUNTERPARTY_NOT_A_PAYEE,
			),
		}
		for name, (paid, code) in cases.items():
			with self.subTest(name):
				result = self.match(paid)
				self.assertEqual((result.status, result.codes()), (Status.NOT_APPLICABLE, (code,)))

	def test_rows_that_cannot_be_read(self):
		cases = {
			"no IBAN and no creditor id": (
				payment("-412.50", counterparty_iban=None),
				reason(Code.FIELD_UNKNOWN, field="counterparty_iban,creditor_id"),
			),
			"broken IBAN": (
				payment("-412.50", counterparty_iban=BROKEN_IBAN),
				reason(Code.FIELD_INVALID, field="counterparty_iban"),
			),
			"amount unknown": (
				replace(WAGE_TAX_PAYMENT, amount=None),
				reason(Code.FIELD_UNKNOWN, field="amount"),
			),
			"currency unknown": (
				replace(WAGE_TAX_PAYMENT, currency=None),
				reason(Code.FIELD_UNKNOWN, field="currency"),
			),
			"booking date unknown": (
				replace(WAGE_TAX_PAYMENT, booking_date=None),
				reason(Code.FIELD_UNKNOWN, field="booking_date"),
			),
		}
		for name, (paid, expected) in cases.items():
			with self.subTest(name):
				result = self.match(paid)
				self.assertEqual((result.status, result.reasons), (Status.NOT_CERTAIN, (expected,)))
