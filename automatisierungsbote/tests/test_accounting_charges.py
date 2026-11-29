"""Bank fees and interest: recognised by code or phrase, booked by the account's own bank, within their bound, posted
without tax; interest only as a proposal."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.charges import Charge, ChargeKind, ChargeSettings, classify_charge
from automatisierungsbote.packs.accounting.results import (
	Code,
	Posting,
	PostingLine,
	Role,
	Side,
	Status,
	reason,
)
from automatisierungsbote.tests.accounting_data import BANK_IBAN, BROKEN_IBAN, DAY, STRANGER_IBAN, row

SETTINGS = ChargeSettings(
	account="giro",
	max_fee=Decimal("50.00"),
	max_interest=Decimal("1000.00"),
	fee_codes=("805",),
	interest_codes=("814",),
	fee_phrases=("Entgelt", "Kontoführung"),
	interest_phrases=("Zinsen", "interest credit"),
	bank_names=("Example Bank AG",),
	bank_ibans=(BANK_IBAN,),
)
FEE = row(amount=Decimal("-4.90"), bank_transaction_code="805", counterparty_name="Example Bank AG")
INTEREST = row(amount=Decimal("12.34"), text="Zinsen 2026", counterparty_iban=BANK_IBAN)


class ChargeTest(TestCase):
	def classify(self, charge, settings=SETTINGS):
		return classify_charge(charge, settings)

	def test_a_fee_posts_to_the_fee_expense_account(self):
		result = self.classify(FEE)
		self.assertEqual(result.status, Status.CERTAIN)
		lines = (
			PostingLine(Role.FEE_EXPENSE, Side.DEBIT, Decimal("4.90")),
			PostingLine(Role.BANK, Side.CREDIT, Decimal("4.90"), qualifier="giro"),
		)
		self.assertEqual(result.value, Charge(ChargeKind.FEE, Posting(DAY, "EUR", lines)))
		self.assertEqual(
			result.reasons,
			(reason(Code.BANK_FEE, by="code"), reason(Code.COUNTERPARTY_IS_OWN_BANK, by="name")),
		)

	def test_interest_is_only_ever_proposed(self):
		result = self.classify(INTEREST)
		self.assertTrue(result.certain)
		lines = (
			PostingLine(Role.BANK, Side.DEBIT, Decimal("12.34"), qualifier="giro"),
			PostingLine(Role.INTEREST_INCOME, Side.CREDIT, Decimal("12.34")),
		)
		self.assertEqual(
			result.value, Charge(ChargeKind.INTEREST, Posting(DAY, "EUR", lines, proposal_only=True))
		)
		self.assertEqual(
			result.reasons,
			(
				reason(Code.INTEREST, by="text"),
				reason(Code.COUNTERPARTY_IS_OWN_BANK, by="iban"),
				reason(Code.PROPOSAL_ONLY),
			),
		)

	def test_the_evidence_of_a_fee(self):
		cases = {
			"code": (FEE, "code"),
			"code with blanks": (replace(FEE, bank_transaction_code=" 805 "), "code"),
			"phrase": (replace(FEE, bank_transaction_code=None, text="Entgelt 12/2026"), "text"),
			"phrase in another case": (replace(FEE, bank_transaction_code=None, text="KONTOFÜHRUNG"), "text"),
			"code and phrase": (replace(FEE, text="Entgelt"), "code,text"),
		}
		for name, (charge, by) in cases.items():
			with self.subTest(name):
				self.assertEqual(self.classify(charge).reasons[0], reason(Code.BANK_FEE, by=by))

	def test_the_counterparty_must_be_the_own_bank(self):
		cases = {
			"IBAN of the bank in any spelling": (
				replace(FEE, counterparty_iban="de22 1234 5678 0000 0000 08"),
				SETTINGS,
				Status.CERTAIN,
				Code.COUNTERPARTY_IS_OWN_BANK,
			),
			"name with other blanks and case": (
				replace(FEE, counterparty_name=" example  bank ag "),
				SETTINGS,
				Status.CERTAIN,
				Code.COUNTERPARTY_IS_OWN_BANK,
			),
			"another IBAN": (
				replace(FEE, counterparty_iban=STRANGER_IBAN),
				SETTINGS,
				Status.NOT_CERTAIN,
				Code.COUNTERPARTY_NOT_OWN_BANK,
			),
			"another name": (
				replace(FEE, counterparty_name="Example Shop"),
				SETTINGS,
				Status.NOT_CERTAIN,
				Code.COUNTERPARTY_NOT_OWN_BANK,
			),
			"broken IBAN": (
				replace(FEE, counterparty_iban=BROKEN_IBAN),
				SETTINGS,
				Status.NOT_CERTAIN,
				Code.FIELD_INVALID,
			),
			"no counterparty": (
				replace(FEE, counterparty_name=None),
				SETTINGS,
				Status.NOT_CERTAIN,
				Code.FIELD_UNKNOWN,
			),
			"no counterparty, accepted": (
				replace(FEE, counterparty_name=""),
				replace(SETTINGS, accept_unknown_counterparty=True),
				Status.CERTAIN,
				Code.COUNTERPARTY_IS_OWN_BANK,
			),
		}
		for name, (charge, settings, status, code) in cases.items():
			with self.subTest(name):
				result = self.classify(charge, settings)
				self.assertEqual(result.status, status)
				self.assertEqual(result.codes()[1], code)

	def test_direction_and_bound(self):
		cases = {
			"fee refunded": (replace(FEE, amount=Decimal("4.90")), Code.DIRECTION_DOES_NOT_FIT),
			"negative interest": (replace(INTEREST, amount=Decimal("-12.34")), Code.DIRECTION_DOES_NOT_FIT),
			"fee above the bound by 0.01": (replace(FEE, amount=Decimal("-50.01")), Code.AMOUNT_ABOVE_BOUND),
			"interest above the bound": (
				replace(INTEREST, amount=Decimal("1000.01")),
				Code.AMOUNT_ABOVE_BOUND,
			),
		}
		for name, (charge, code) in cases.items():
			with self.subTest(name):
				result = self.classify(charge)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertEqual(result.codes()[-1], code)
		self.assertTrue(self.classify(replace(FEE, amount=Decimal("-50.00"))).certain)

	def test_rows_that_are_neither_or_both(self):
		neither = self.classify(replace(FEE, bank_transaction_code="166", text="Entgeltabrechnung"))
		self.assertEqual(
			(neither.status, neither.codes()), (Status.NOT_APPLICABLE, (Code.NOT_FEE_OR_INTEREST,))
		)
		both = self.classify(replace(FEE, text="interest credit"))
		self.assertEqual((both.status, both.codes()), (Status.NOT_CERTAIN, (Code.FEE_AND_INTEREST,)))

	def test_rows_and_settings_that_cannot_be_read(self):
		cases = {
			"other account": (replace(FEE, account="savings"), SETTINGS, (Code.SETTING_INVALID,)),
			"no code, no text": (replace(FEE, bank_transaction_code=None), SETTINGS, (Code.FIELD_UNKNOWN,)),
			"amount unknown": (replace(FEE, amount=None), SETTINGS, (Code.BANK_FEE, Code.FIELD_UNKNOWN)),
			"currency unknown": (replace(FEE, currency=None), SETTINGS, (Code.BANK_FEE, Code.FIELD_UNKNOWN)),
			"booking date unknown": (
				replace(FEE, booking_date=None),
				SETTINGS,
				(Code.BANK_FEE, Code.FIELD_UNKNOWN),
			),
			"booking date invalid": (
				replace(FEE, booking_date="2027-01-11"),
				SETTINGS,
				(Code.BANK_FEE, Code.FIELD_INVALID),
			),
			"bound missing": (
				FEE,
				replace(SETTINGS, max_fee=None),
				(Code.BANK_FEE, Code.SETTING_INVALID),
			),
			"bound zero": (
				FEE,
				replace(SETTINGS, max_fee=Decimal(0)),
				(Code.BANK_FEE, Code.SETTING_INVALID),
			),
		}
		for name, (charge, settings, codes) in cases.items():
			with self.subTest(name):
				result = self.classify(charge, settings)
				self.assertEqual((result.status, result.codes()), (Status.NOT_CERTAIN, codes))
