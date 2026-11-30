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
		oldest = self.match(payment("-412.50", text="Lohnsteuer"), liabilities=liabilities)
		self.assertEqual(oldest.status, Status.CERTAIN)
		self.assertEqual(oldest.value.liabilities, (october,))
		self.assertEqual(
			oldest.reasons[1:],
			(
				reason(Code.OLDEST_OF_EQUAL_LIABILITIES, count=2, period="2026-10"),
				reason(Code.PERIOD_NOT_IN_REFERENCE),
			),
		)
		self.assertEqual(self.match(WAGE_TAX_PAYMENT, liabilities=liabilities).value.liabilities, (WAGE_TAX,))
		both = self.match(payment("-825.00", text="Lohnsteuer"), liabilities=liabilities)
		self.assertEqual(both.codes(), (Code.NO_LIABILITY_MATCHES_AMOUNT,))

	def test_equal_months_are_paid_oldest_first_only_when_their_vouchers_are_the_same(self):
		"""Paying identical liabilities of one payee in date order posts the same voucher whichever is named, and the
		general ledger counts a payment against the oldest open period anyway; liabilities that differ in party or
		make up a set of another composition are still left to a person."""
		other_party = (replace(NET_WAGES, period="2026-10", party="Employee Three"), NET_WAGES)
		payee = LiabilityPayee(("net_wages",), ibans=(EMPLOYEE_IBAN,))
		several = match_liability_payment(
			payment("-2500.00", counterparty_iban=EMPLOYEE_IBAN, text="Gehalt"), other_party, (payee,)
		)
		self.assertEqual(several.reasons, (reason(Code.SEVERAL_LIABILITIES_MATCH, count=2),))
		alone = replace(WAGE_TAX, amount=Decimal("445.50"), period="2026-10")
		composed = self.match(
			payment("-445.50", text="Lohnsteuer"), liabilities=(WAGE_TAX, CHURCH_TAX, alone)
		)
		self.assertEqual(composed.reasons, (reason(Code.SEVERAL_LIABILITIES_MATCH, count=2),))
		twice = self.match(payment("-412.50", text="Lohnsteuer"), liabilities=(WAGE_TAX, WAGE_TAX))
		self.assertEqual(twice.codes(), (Code.SEVERAL_LIABILITIES_MATCH,))
		quoted = self.match(
			payment("-412.50", text="Lohnsteuer 11/2026"),
			liabilities=(*LIABILITIES, replace(WAGE_TAX, period="2026-10")),
		)
		self.assertEqual(quoted.value.liabilities, (WAGE_TAX,))

	def test_a_period_written_as_payers_write_it(self):
		october = replace(SOCIAL, period="2026-10")
		liabilities = (*LIABILITIES, october)
		contribution = self.match(
			payment("-980.40", creditor_id=CREDITOR_ID, text="EUR 980,40. BEITRAG 1026 - 1026"),
			liabilities=liabilities,
		)
		self.assertEqual(contribution.value.liabilities, (october,))
		self.assertEqual(contribution.reasons[-1], reason(Code.PERIOD_MATCHES_REFERENCE, period="2026-10"))
		named = self.match(
			payment("-2500.00", counterparty_iban=EMPLOYEE_IBAN, text="Lohn/Gehalt Oktober 2026"),
			liabilities=(*LIABILITIES, replace(NET_WAGES, period="2026-10")),
		)
		self.assertEqual(named.value.liabilities[0].period, "2026-10")

	def test_a_phrase_of_the_month_tells_equal_months_apart(self):
		december = replace(NET_WAGES, period="2026-12")
		january = replace(NET_WAGES, period="2027-01")
		liabilities = (december, january)
		for text, chosen in (
			("Gehalt - Muster den letzten Kalendermonat", december),
			("Gehalt - Muster den aktuellen Monat", january),
			("Gehalt laufender Monat", january),
			("Gehalt Muster fuer den vergangenen Kalendermonat", december),
		):
			with self.subTest(text=text):
				result = self.match(
					payment("-2500.00", counterparty_iban=EMPLOYEE_IBAN, text=text), liabilities=liabilities
				)
				self.assertTrue(result.certain)
				self.assertEqual(result.value.liabilities, (chosen,))
				self.assertEqual(
					result.reasons[-1], reason(Code.PERIOD_MATCHES_REFERENCE, period=chosen.period)
				)

	def test_a_phrase_of_the_month_only_tells_apart_never_refuses(self):
		only = self.match(
			payment("-2500.00", counterparty_iban=EMPLOYEE_IBAN, text="Gehalt den letzten Kalendermonat"),
			liabilities=(replace(NET_WAGES, period="2027-01"),),
		)
		self.assertTrue(only.certain)
		self.assertEqual(only.reasons[-1], reason(Code.PERIOD_NOT_IN_REFERENCE))
		neither = self.match(
			payment("-2500.00", counterparty_iban=EMPLOYEE_IBAN, text="Gehalt den letzten Kalendermonat"),
			liabilities=(replace(NET_WAGES, period="2026-10"), NET_WAGES),
		)
		self.assertEqual(neither.value.liabilities[0].period, "2026-10")
		self.assertEqual(neither.reasons[1].code, Code.OLDEST_OF_EQUAL_LIABILITIES)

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


WAGES_PAYOUT = row(amount=Decimal("-2480.00"), counterparty_iban=EMPLOYEE_IBAN, text="Gehalt 11/2026")


def payout(amount: str, **fields):
	return replace(WAGES_PAYOUT, amount=Decimal(amount), **fields)


class NearestLiabilityTest(TestCase):
	"""With `propose_nearest`, a payment that matches no open liability exactly is proposed against the nearest one of
	its payee, with the difference, and never posted without a person."""

	def match(self, paid, liabilities=LIABILITIES, payees=PAYEES):
		return match_liability_payment(paid, liabilities, payees, propose_nearest=True)

	def test_a_payout_that_differs_from_the_posted_liability_is_proposed_against_it(self):
		result = self.match(WAGES_PAYOUT)
		self.assertEqual(result.status, Status.CERTAIN)
		lines = (
			PostingLine(
				Role.LIABILITY, Side.DEBIT, Decimal("2480.00"), qualifier="net_wages", party="Employee One"
			),
			PostingLine(Role.BANK, Side.CREDIT, Decimal("2480.00"), qualifier="giro"),
		)
		self.assertEqual(
			result.value, LiabilityPayment((NET_WAGES,), Posting(DAY, "EUR", lines, proposal_only=True))
		)
		self.assertEqual(
			result.reasons,
			(
				reason(
					Code.NEAREST_LIABILITY,
					amount="2480.00",
					outstanding="2500.00",
					difference="20.00",
					period="2026-11",
				),
				reason(Code.PROPOSAL_ONLY),
				reason(Code.PERIOD_MATCHES_REFERENCE, period="2026-11"),
			),
		)

	def test_more_than_open_is_proposed_too(self):
		result = self.match(payout("-2600.00", text="Gehalt"))
		self.assertTrue(result.value.posting.proposal_only)
		self.assertEqual(result.reasons[0].param("difference"), "100.00")
		self.assertEqual(result.reasons[-1], reason(Code.PERIOD_NOT_IN_REFERENCE))

	def test_an_exact_match_stays_certain_and_automatic(self):
		result = self.match(payout("-2500.00"))
		self.assertEqual(result.codes()[0], Code.LIABILITY_MATCHED)
		self.assertFalse(result.value.posting.proposal_only)

	def test_without_the_parameter_nothing_is_proposed(self):
		result = match_liability_payment(WAGES_PAYOUT, LIABILITIES, PAYEES)
		self.assertEqual(result.codes(), (Code.NO_LIABILITY_MATCHES_AMOUNT,))
		self.assertIsNone(result.value)

	def test_the_nearest_of_several_open_months(self):
		october = replace(NET_WAGES, amount=Decimal("20.00"), period="2026-10")
		result = self.match(payout("-2480.00", text="Gehalt"), liabilities=(october, NET_WAGES))
		self.assertEqual(result.value.liabilities, (NET_WAGES,))
		self.assertTrue(result.value.posting.proposal_only)

	def test_equal_months_are_proposed_oldest_first_and_a_named_period_wins(self):
		october = replace(NET_WAGES, period="2026-10")
		liabilities = (october, NET_WAGES)
		oldest = self.match(payout("-2480.00", text="Gehalt"), liabilities=liabilities)
		self.assertEqual(oldest.value.liabilities, (october,))
		self.assertTrue(oldest.value.posting.proposal_only)
		self.assertIn(reason(Code.OLDEST_OF_EQUAL_LIABILITIES, count=2, period="2026-10"), oldest.reasons)
		named = self.match(payout("-2480.00", text="Gehalt 10/2026"), liabilities=liabilities)
		self.assertEqual(named.value.liabilities, (october,))
		self.assertEqual(named.reasons[-1], reason(Code.PERIOD_MATCHES_REFERENCE, period="2026-10"))
		exact = self.match(payout("-2500.00", text="Gehalt"), liabilities=liabilities)
		self.assertEqual(exact.codes()[:2], (Code.LIABILITY_MATCHED, Code.OLDEST_OF_EQUAL_LIABILITIES))
		apart = (replace(NET_WAGES, period="2026-10", party="Employee Three"), NET_WAGES)
		payee = LiabilityPayee(("net_wages",), ibans=(EMPLOYEE_IBAN,))
		unclear = match_liability_payment(
			payout("-2480.00", text="Gehalt"), apart, (payee,), propose_nearest=True
		)
		self.assertEqual(unclear.reasons, (reason(Code.NEAREST_LIABILITY_UNCLEAR, amount="2480.00"),))

	def test_a_phrase_of_the_month_tells_the_nearest_of_equal_months_apart(self):
		december = replace(NET_WAGES, period="2026-12")
		liabilities = (december, replace(NET_WAGES, period="2027-01"))
		result = self.match(
			payout("-2480.00", text="Gehalt - Muster den letzten Kalendermonat"), liabilities=liabilities
		)
		self.assertEqual(result.value.liabilities, (december,))
		self.assertTrue(result.value.posting.proposal_only)
		self.assertEqual(result.reasons[-1], reason(Code.PERIOD_MATCHES_REFERENCE, period="2026-12"))
		unclear = self.match(
			payout("-2480.00", text="Gehalt den letzten Kalendermonat"),
			liabilities=(replace(NET_WAGES, period="2026-10"), NET_WAGES),
		)
		self.assertEqual(unclear.value.liabilities[0].period, "2026-10")

	def test_a_period_named_in_the_text_that_has_no_open_liability(self):
		result = self.match(payout("-2480.00", text="Gehalt 12/2026"))
		self.assertEqual(result.codes(), (Code.PERIOD_MISMATCH,))
		self.assertEqual(result.reasons[0].param("quoted"), "2026-12")
		self.assertEqual([item.liabilities for item in result.candidates], [(NET_WAGES,)])

	def test_a_set_of_one_period_is_never_proposed_for_another_amount(self):
		result = self.match(payment("-440.00", text="LSt"))
		self.assertEqual(result.reasons, (reason(Code.NEAREST_LIABILITY_UNCLEAR, amount="440.00"),))
		self.assertEqual([item.liabilities for item in result.candidates], [(WAGE_TAX, CHURCH_TAX)])

	def test_no_open_liability_of_the_payee(self):
		"""The payroll journal is not posted yet, or not on or before the date of the row."""
		others = (WAGE_TAX, OTHER_NET_WAGES)
		result = self.match(WAGES_PAYOUT, liabilities=others)
		self.assertEqual(result.status, Status.NOT_CERTAIN)
		self.assertEqual(result.reasons, (reason(Code.NO_LIABILITY_NEAR_AMOUNT, amount="2480.00"),))
		self.assertEqual(result.candidates, ())

	def test_a_liability_further_away_than_its_own_amount_is_not_near(self):
		"""What is left of an earlier month is no explanation of a whole payout."""
		rest = replace(NET_WAGES, amount=Decimal("20.00"), period="2026-10")
		far = self.match(payout("-2480.00", text="Gehalt"), liabilities=(rest,))
		self.assertEqual(far.reasons, (reason(Code.NO_LIABILITY_NEAR_AMOUNT, amount="2480.00"),))
		self.assertEqual([item.liabilities for item in far.candidates], [(rest,)])
		edge = self.match(payout("-40.00", text="Gehalt"), liabilities=(rest,))
		self.assertEqual(edge.codes(), (Code.NO_LIABILITY_NEAR_AMOUNT,))
		near = self.match(payout("-39.99", text="Gehalt"), liabilities=(rest,))
		self.assertEqual(near.value.liabilities, (rest,))
		self.assertEqual(near.reasons[0].param("difference"), "19.99")

	def test_a_set_further_away_than_its_own_amount_is_not_near_either(self):
		result = self.match(payment("-1000.00", text="LSt"), liabilities=(WAGE_TAX, CHURCH_TAX))
		self.assertEqual(result.reasons, (reason(Code.NO_LIABILITY_NEAR_AMOUNT, amount="1000.00"),))

	def test_social_security_by_creditor_id_from_another_iban(self):
		paid = payment(
			"-990.40",
			counterparty_iban=STRANGER_IBAN,
			creditor_id="DE98ZZZ09999999999",
			text="Beitrag 11/2026",
		)
		result = self.match(paid)
		self.assertEqual(result.value.liabilities, (SOCIAL,))
		self.assertEqual(result.reasons[0].param("difference"), "10.00")
