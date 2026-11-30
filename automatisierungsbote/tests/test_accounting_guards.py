"""The guards before an automatic posting: stop list, amount cap, start date, open period, nothing allocated yet and
the currency of the account. Each passes only when it can tell."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.guards import (
	check_account_currency,
	check_amount_cap,
	check_not_allocated,
	check_period_open,
	check_start_date,
	check_stop_list,
)
from automatisierungsbote.packs.accounting.results import Code, Status, reason
from automatisierungsbote.tests.accounting_data import (
	ACCOUNTS,
	BROKEN_IBAN,
	DAY,
	GIRO,
	HOLDING_IBAN,
	STRANGER_IBAN,
	row,
)


class GuardTest(TestCase):
	def assertPasses(self, result, expected):
		self.assertEqual((result.status, result.value, result.reasons), (Status.CERTAIN, True, (expected,)))

	def assertFails(self, result, expected):
		self.assertEqual(
			(result.status, result.value, result.reasons), (Status.NOT_CERTAIN, None, (expected,))
		)

	def test_stop_list(self):
		stopped = ("de92 1234 5678 0000 0000 09",)
		self.assertFails(
			check_stop_list(row(counterparty_iban=HOLDING_IBAN), stopped), reason(Code.COUNTERPARTY_STOPPED)
		)
		self.assertFails(
			check_stop_list(row(counterparty_iban=HOLDING_IBAN.lower()), (HOLDING_IBAN,)),
			reason(Code.COUNTERPARTY_STOPPED),
		)
		self.assertPasses(
			check_stop_list(row(counterparty_iban=STRANGER_IBAN), stopped),
			reason(Code.COUNTERPARTY_NOT_STOPPED, iban="known"),
		)
		self.assertPasses(
			check_stop_list(row(), stopped), reason(Code.COUNTERPARTY_NOT_STOPPED, iban="unknown")
		)
		self.assertFails(
			check_stop_list(row(counterparty_iban=BROKEN_IBAN), stopped),
			reason(Code.FIELD_INVALID, field="counterparty_iban"),
		)
		self.assertFails(
			check_stop_list(row(counterparty_iban=STRANGER_IBAN), (BROKEN_IBAN,)),
			reason(Code.SETTING_INVALID, setting="stopped_ibans"),
		)

	def test_amount_cap(self):
		cap = Decimal("500.00")
		self.assertPasses(
			check_amount_cap(row(amount=Decimal("-500.00")), cap),
			reason(Code.AMOUNT_WITHIN_CAP, amount="500.00", cap="500.00"),
		)
		self.assertFails(
			check_amount_cap(row(amount=Decimal("500.01")), cap),
			reason(Code.AMOUNT_ABOVE_CAP, amount="500.01", cap="500.00"),
		)
		self.assertFails(check_amount_cap(row(), None), reason(Code.AMOUNT_CAP_NOT_SET))
		self.assertFails(check_amount_cap(row(amount=None), None), reason(Code.AMOUNT_CAP_NOT_SET))
		for value in (500.0, Decimal(0), Decimal(-1), "x"):
			with self.subTest(cap=value):
				self.assertFails(
					check_amount_cap(row(), value), reason(Code.SETTING_INVALID, setting="amount_cap")
				)
		self.assertFails(check_amount_cap(row(amount=None), cap), reason(Code.FIELD_UNKNOWN, field="amount"))

	def test_start_date(self):
		self.assertPasses(
			check_start_date(row(), DAY), reason(Code.DATE_ON_OR_AFTER_START, date=DAY, start=DAY)
		)
		later = DAY + timedelta(days=1)
		self.assertFails(
			check_start_date(row(), later), reason(Code.DATE_BEFORE_START, date=DAY, start=later)
		)
		self.assertFails(
			check_start_date(row(), "2027-01-01"), reason(Code.SETTING_INVALID, setting="start_date")
		)
		self.assertFails(
			check_start_date(row(booking_date=None), DAY), reason(Code.FIELD_UNKNOWN, field="booking_date")
		)

	def test_period_open(self):
		self.assertPasses(check_period_open(True), reason(Code.PERIOD_OPEN))
		self.assertFails(check_period_open(False), reason(Code.PERIOD_CLOSED))
		self.assertFails(check_period_open(None), reason(Code.FIELD_UNKNOWN, field="period_open"))
		self.assertFails(check_period_open("yes"), reason(Code.FIELD_INVALID, field="period_open"))
		self.assertFails(check_period_open(1), reason(Code.FIELD_INVALID, field="period_open"))

	def test_not_allocated(self):
		self.assertPasses(check_not_allocated(False), reason(Code.ROW_NOT_ALLOCATED))
		self.assertFails(check_not_allocated(True), reason(Code.ROW_ALREADY_ALLOCATED))
		self.assertFails(check_not_allocated(None), reason(Code.FIELD_UNKNOWN, field="allocated"))
		self.assertFails(check_not_allocated(0), reason(Code.FIELD_INVALID, field="allocated"))

	def test_account_currency(self):
		self.assertPasses(
			check_account_currency(row(currency="eur"), ACCOUNTS),
			reason(Code.CURRENCY_OF_ACCOUNT, currency="EUR"),
		)
		self.assertFails(
			check_account_currency(row(currency="USD"), ACCOUNTS),
			reason(Code.CURRENCY_MISMATCH, row="USD", account="giro"),
		)
		self.assertFails(
			check_account_currency(row(currency=None), ACCOUNTS), reason(Code.FIELD_UNKNOWN, field="currency")
		)
		self.assertFails(
			check_account_currency(row(account="cash"), ACCOUNTS),
			reason(Code.OWN_ACCOUNT_UNKNOWN, account="cash"),
		)
		self.assertTrue(check_account_currency(row(), (replace(GIRO, currency="eur "),)).certain)
