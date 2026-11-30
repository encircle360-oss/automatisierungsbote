"""Open money in transit: which legs that the app posted through the transit account are open on a day, found with
the pack's own pairing, and the rows that set them beside the balance of the transit account in the general ledger."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.actions.transfer_leg import pair_leg
from automatisierungsbote.packs.accounting.results import Status
from automatisierungsbote.packs.accounting.transit import (
	BY_HAND,
	DIFFERENCE,
	LEDGER,
	OPEN_LEG,
	OPEN_LEGS,
	TEXTS,
	Balance,
	LedgerEntry,
	PostedLeg,
	TransitError,
	open_legs,
	transit_rows,
	transit_sums,
)
from automatisierungsbote.tests.accounting_data import DAY, GIRO_IBAN, SAVINGS_IBAN, SERVICE_IBAN, row
from automatisierungsbote.tests.test_accounting_plans import ACCOUNTS, SETTINGS

LATER = DAY + timedelta(days=2)
HUNDRED = Decimal("100.00")


def entry(day: date, debit=Decimal(0), credit=Decimal(0), currency="EUR") -> LedgerEntry:
	return LedgerEntry(day, currency, debit, credit)


def withdrawal_leg(*entries: LedgerEntry, key="row-1", decision="dec-1") -> PostedLeg:
	"""The leg of 100.00 EUR leaving the giro account for the savings account on DAY."""
	return PostedLeg(
		decision,
		row(key, counterparty_iban=SAVINGS_IBAN),
		"Journal Entry",
		f"JV-{key}",
		entries or (entry(DAY, debit=HUNDRED),),
	)


def deposit_leg(*entries: LedgerEntry, key="row-2", decision="dec-2") -> PostedLeg:
	"""The other leg: 100.00 EUR arriving on the savings account two days later."""
	return PostedLeg(
		decision,
		row(key, account="savings", amount=HUNDRED, booking_date=LATER, counterparty_iban=GIRO_IBAN),
		"Journal Entry",
		f"JV-{key}",
		entries or (entry(LATER, credit=HUNDRED),),
	)


def translate(text: str) -> str:
	return f"<{text}>"


class PairLegTest(TestCase):
	def test_a_bank_row_pairs_with_its_other_leg_and_a_service_row_with_its_bank_row(self):
		leg, mirror = withdrawal_leg().row, deposit_leg().row
		result = pair_leg(leg, ACCOUNTS, (mirror,), SETTINGS)
		self.assertEqual((result.status, result.value.mirror), (Status.CERTAIN, mirror))
		record = row(
			"pay-1",
			account="service",
			amount=Decimal("-100.00"),
			source_event_code="T0400",
			source_bank_reference="7XK29QF",
		)
		bank = row("bank-1", amount=HUNDRED, text="Transfer 7XK29QF", counterparty_iban=SERVICE_IBAN)
		self.assertEqual(pair_leg(record, ACCOUNTS, (bank,), SETTINGS).value.mirror, bank)
		self.assertEqual(pair_leg(bank, ACCOUNTS, (record,), SETTINGS).value.mirror, record)

	def test_without_a_payment_service_a_row_that_is_no_transfer_is_not_applicable(self):
		settings = replace(SETTINGS, service_bank_account=None)
		stranger = row(counterparty_iban="DE65123456780000000010")
		self.assertEqual(pair_leg(stranger, ACCOUNTS, (), settings).status, Status.NOT_APPLICABLE)


class OpenLegsTest(TestCase):
	def test_a_leg_whose_other_leg_is_posted_too_is_not_open(self):
		legs = (withdrawal_leg(), deposit_leg())
		self.assertEqual(open_legs(legs, ACCOUNTS, SETTINGS, LATER), ())

	def test_until_the_other_leg_is_posted_the_first_is_open_for_as_many_days(self):
		legs = (withdrawal_leg(), deposit_leg())
		(found,) = open_legs(legs, ACCOUNTS, SETTINGS, DAY + timedelta(days=1))
		self.assertEqual(
			(found.leg.row.key, found.currency, found.amount, found.posted_on, found.days_open),
			("row-1", "EUR", HUNDRED, DAY, 1),
		)
		self.assertEqual(open_legs(legs, ACCOUNTS, SETTINGS, DAY - timedelta(days=1)), ())

	def test_a_leg_alone_stays_open_and_so_does_one_whose_other_leg_was_posted_by_hand(self):
		(found,) = open_legs((deposit_leg(),), ACCOUNTS, SETTINGS, LATER + timedelta(days=30))
		self.assertEqual((found.amount, found.days_open), (Decimal("-100.00"), 30))

	def test_a_leg_whose_voucher_was_taken_back_is_no_longer_posted(self):
		taken_back = withdrawal_leg(entry(DAY, debit=HUNDRED), entry(LATER, credit=HUNDRED))
		self.assertEqual(len(open_legs((taken_back,), ACCOUNTS, SETTINGS, DAY)), 1)
		self.assertEqual(open_legs((taken_back,), ACCOUNTS, SETTINGS, LATER), ())

	def test_two_candidates_the_pairing_cannot_tell_apart_leave_the_leg_open(self):
		legs = (withdrawal_leg(), deposit_leg(), deposit_leg(key="row-3", decision="dec-3"))
		found = open_legs(legs, ACCOUNTS, SETTINGS, LATER)
		self.assertEqual([item.leg.row.key for item in found], ["row-1", "row-2", "row-3"])

	def test_a_leg_outside_the_window_is_no_candidate_unless_the_window_cannot_be_read(self):
		far = deposit_leg(entry(DAY + timedelta(days=9), credit=HUNDRED))
		far = replace(far, row=replace(far.row, booking_date=DAY + timedelta(days=9)))
		on = DAY + timedelta(days=9)
		self.assertEqual(len(open_legs((withdrawal_leg(), far), ACCOUNTS, SETTINGS, on)), 2)
		unread = replace(SETTINGS, window_days=None)
		self.assertEqual(len(open_legs((withdrawal_leg(), deposit_leg()), ACCOUNTS, unread, LATER)), 2)

	def test_a_line_that_is_not_exact_is_refused(self):
		with self.assertRaises(TransitError):
			transit_sums((entry(DAY, debit=100.0),), DAY)  # type: ignore[arg-type]


class RowsTest(TestCase):
	def test_the_open_legs_and_beside_them_the_balance_by_hand_and_the_difference(self):
		balances = (Balance(DAY, "EUR", Decimal("300.00"), HUNDRED),)
		rows = transit_rows(DAY, (), (withdrawal_leg(),), balances, ACCOUNTS, SETTINGS, translate)
		self.assertEqual(
			rows[0],
			{
				"line": f"<{OPEN_LEG}>",
				"date": DAY,
				"bank_transaction": "row-1",
				"bank_account": "giro",
				"direction": "<Withdrawal>",
				"amount": HUNDRED,
				"currency": "EUR",
				"days_open": 0,
				"voucher_type": "Journal Entry",
				"voucher": "JV-row-1",
				"decision": "dec-1",
			},
		)
		self.assertEqual(
			[(row["line"], row["date"], row["amount"], row["currency"]) for row in rows[1:]],
			[
				(f"<{OPEN_LEGS}>", DAY, HUNDRED, "EUR"),
				(f"<{BY_HAND}>", DAY, Decimal("200.00"), "EUR"),
				(f"<{LEDGER}>", DAY, Decimal("300.00"), "EUR"),
				(f"<{DIFFERENCE}>", DAY, Decimal("0.00"), "EUR"),
			],
		)

	def test_a_difference_the_open_legs_do_not_explain_is_shown(self):
		balances = (Balance(LATER, "EUR", Decimal("-40.00"), Decimal("-40.00")),)
		rows = transit_rows(LATER, (), (deposit_leg(),), balances, ACCOUNTS, SETTINGS, translate)
		self.assertEqual(rows[0]["direction"], "<Deposit>")
		self.assertEqual(
			[(row["line"], row["amount"]) for row in rows[1:]],
			[
				(f"<{OPEN_LEGS}>", Decimal("-100.00")),
				(f"<{BY_HAND}>", Decimal("0.00")),
				(f"<{LEDGER}>", Decimal("-40.00")),
				(f"<{DIFFERENCE}>", Decimal("60.00")),
			],
		)

	def test_each_month_end_gets_its_own_figures_and_a_currency_without_a_balance_counts_from_zero(self):
		usd = withdrawal_leg(entry(DAY, debit=Decimal("5"), currency="USD"), key="row-9", decision="dec-9")
		month_end = date(2026, 12, 31)
		balances = (
			Balance(month_end, "EUR", Decimal("12.00"), Decimal(0)),
			Balance(DAY, "EUR", Decimal(0), Decimal(0)),
		)
		rows = transit_rows(DAY, (month_end, DAY), (usd,), balances, ACCOUNTS, SETTINGS, translate)
		self.assertEqual(
			[(row["line"], row["date"], row["currency"], row["amount"]) for row in rows],
			[
				(f"<{OPEN_LEG}>", DAY, "USD", Decimal("5")),
				(f"<{OPEN_LEGS}>", DAY, "EUR", Decimal(0)),
				(f"<{BY_HAND}>", DAY, "EUR", Decimal(0)),
				(f"<{LEDGER}>", DAY, "EUR", Decimal(0)),
				(f"<{DIFFERENCE}>", DAY, "EUR", Decimal(0)),
				(f"<{OPEN_LEGS}>", DAY, "USD", Decimal("5")),
				(f"<{BY_HAND}>", DAY, "USD", Decimal(0)),
				(f"<{LEDGER}>", DAY, "USD", Decimal(0)),
				(f"<{DIFFERENCE}>", DAY, "USD", Decimal("-5")),
				(f"<{OPEN_LEGS}>", month_end, "EUR", Decimal(0)),
				(f"<{BY_HAND}>", month_end, "EUR", Decimal("12.00")),
				(f"<{LEDGER}>", month_end, "EUR", Decimal("12.00")),
				(f"<{DIFFERENCE}>", month_end, "EUR", Decimal("0.00")),
			],
		)

	def test_nothing_to_show_is_no_row(self):
		self.assertEqual(transit_rows(DAY, (), (), (), ACCOUNTS, SETTINGS, translate), [])

	def test_every_text_is_listed_for_the_translation(self):
		self.assertEqual(
			set(TEXTS), {OPEN_LEG, OPEN_LEGS, BY_HAND, LEDGER, DIFFERENCE, "Withdrawal", "Deposit"}
		)
