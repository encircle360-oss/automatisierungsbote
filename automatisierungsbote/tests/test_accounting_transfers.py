"""Transfers between own accounts: the legs bank to bank and payment service to bank, their pairing within the
window, the posting of each leg through the transit account and the open transit balance."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.records import OwnAccount
from automatisierungsbote.packs.accounting.results import (
	Code,
	Posting,
	PostingLine,
	Role,
	Side,
	Status,
	reason,
)
from automatisierungsbote.packs.accounting.transfers import (
	ServiceTransferSettings,
	TransferPairing,
	open_transit_balance,
	pair_own_transfer,
	pair_service_transfer,
	transfer_leg_posting,
)
from automatisierungsbote.tests.accounting_data import (
	ACCOUNTS,
	BROKEN_IBAN,
	COMPANY,
	DAY,
	GIRO,
	GIRO_IBAN,
	HOLDING_IBAN,
	OTHER_COMPANY,
	SAVINGS,
	SAVINGS_IBAN,
	SERVICE_IBAN,
	STRANGER_IBAN,
	row,
)

# A withdrawal from the giro account to the savings account, and its mirror two days later.
OUT = row("out", counterparty_iban=SAVINGS_IBAN)
IN = row(
	"in",
	account="savings",
	amount=Decimal("100.00"),
	counterparty_iban=GIRO_IBAN,
	booking_date=DAY + timedelta(days=2),
	value_date=DAY + timedelta(days=2),
)


def later(days: int, **fields):
	moved = {"booking_date": DAY + timedelta(days=days), "value_date": DAY + timedelta(days=days)}
	return replace(IN, **(moved | fields))


class OwnTransferTest(TestCase):
	def pair(self, leg, *candidates, accounts=ACCOUNTS, window=5):
		return pair_own_transfer(leg, accounts, candidates, window)

	def test_a_leg_pairs_with_its_mirror_from_either_side(self):
		result = self.pair(OUT, IN)
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(result.value, TransferPairing(OUT, "savings", IN))
		self.assertEqual(
			result.reasons,
			(
				reason(Code.COUNTERPARTY_IS_OWN_ACCOUNT, account="savings"),
				reason(Code.TRANSFER_PAIRED, mirror="in"),
			),
		)
		self.assertEqual(self.pair(IN, OUT).value, TransferPairing(IN, "giro", OUT))

	def test_the_row_among_its_own_candidates_is_ignored(self):
		self.assertEqual(self.pair(OUT, OUT, IN).value.mirror, IN)

	def test_near_misses_leave_the_leg_alone(self):
		cases = {
			"amount off by 0.01": later(2, amount=Decimal("100.01")),
			"outside the window by a day": later(6),
			"before the window by a day": later(-6),
			"same direction": later(2, amount=Decimal("-100.00")),
			"other currency": later(2, currency="USD"),
			"other account": later(2, account="service"),
			"other company": later(2, company=OTHER_COMPANY),
			"names another IBAN": later(2, counterparty_iban=STRANGER_IBAN),
			"names a broken IBAN": later(2, counterparty_iban=BROKEN_IBAN),
		}
		for name, candidate in cases.items():
			with self.subTest(name):
				result = self.pair(OUT, candidate)
				self.assertEqual(result.status, Status.CERTAIN)
				self.assertEqual(result.value, TransferPairing(OUT, "savings"))
				self.assertEqual(result.codes()[-1], Code.TRANSFER_LEG_ALONE)

	def test_the_edges_of_the_window_pair(self):
		for days in (5, -5, 0):
			with self.subTest(days=days):
				self.assertEqual(self.pair(OUT, later(days)).value.mirror, later(days))
		self.assertEqual(self.pair(OUT, later(0), window=0).codes()[-1], Code.TRANSFER_PAIRED)
		self.assertEqual(self.pair(OUT, later(1), window=0).codes()[-1], Code.TRANSFER_LEG_ALONE)

	def test_the_mirror_may_name_the_iban_in_any_spelling_or_not_at_all(self):
		for iban in ("de17 1234 5678 0000 0000 01", None, ""):
			with self.subTest(iban=iban):
				self.assertEqual(
					self.pair(OUT, later(2, counterparty_iban=iban)).codes()[-1], Code.TRANSFER_PAIRED
				)

	def test_the_row_may_name_the_iban_in_any_spelling(self):
		leg = replace(OUT, counterparty_iban="de87 1234 5678 0000 0000 02")
		self.assertEqual(self.pair(leg, IN).value.mirror, IN)

	def test_value_dates_count_when_a_booking_date_is_unknown(self):
		self.assertEqual(self.pair(OUT, later(2, booking_date=None)).codes()[-1], Code.TRANSFER_PAIRED)
		self.assertEqual(
			self.pair(OUT, replace(later(9, booking_date=None), value_date=DAY)).codes()[-1],
			Code.TRANSFER_PAIRED,
		)

	def test_a_mirror_without_dates_is_not_certain(self):
		result = self.pair(OUT, later(2, booking_date=None, value_date=None))
		self.assertEqual(result.status, Status.NOT_CERTAIN)
		self.assertEqual(result.reasons[-1], reason(Code.MIRROR_DATE_UNKNOWN, count=1))

	def test_two_mirrors_are_not_certain(self):
		second = later(3, key="in-2")
		result = self.pair(OUT, IN, second)
		self.assertEqual(result.status, Status.NOT_CERTAIN)
		self.assertEqual(result.reasons[-1], reason(Code.SEVERAL_MIRRORS, count=2))
		self.assertEqual([found.mirror for found in result.candidates], [IN, second])
		self.assertIsNone(result.value)

	def test_a_mirror_that_has_another_mirror_is_not_certain(self):
		twin = replace(OUT, key="out-2")
		result = self.pair(OUT, IN, twin)
		self.assertEqual(result.status, Status.NOT_CERTAIN)
		self.assertEqual(result.reasons[-1], reason(Code.MIRROR_AMBIGUOUS, mirror="in"))
		self.assertEqual(self.pair(IN, OUT, twin).codes()[-1], Code.SEVERAL_MIRRORS)

	def test_an_own_account_without_iban_accepts_only_mirrors_that_name_none(self):
		accounts = (replace(GIRO, iban=None), SAVINGS)
		self.assertEqual(self.pair(OUT, IN, accounts=accounts).codes()[-1], Code.TRANSFER_LEG_ALONE)
		self.assertEqual(
			self.pair(OUT, later(2, counterparty_iban=None), accounts=accounts).codes()[-1],
			Code.TRANSFER_PAIRED,
		)

	def test_rows_that_are_no_own_transfer(self):
		cases = {
			"a stranger": (replace(OUT, counterparty_iban=STRANGER_IBAN), Code.COUNTERPARTY_NOT_OWN_ACCOUNT),
			"another company's account": (
				replace(OUT, counterparty_iban=HOLDING_IBAN),
				Code.COUNTERPARTY_NOT_OWN_ACCOUNT,
			),
		}
		for name, (leg, code) in cases.items():
			with self.subTest(name):
				result = self.pair(leg, IN)
				self.assertEqual(result.status, Status.NOT_APPLICABLE)
				self.assertEqual(result.codes(), (code,))

	def test_rows_that_are_not_certain(self):
		twin = OwnAccount("twin", COMPANY, "EUR", iban=SAVINGS_IBAN)
		cases = {
			"IBAN unknown": (replace(OUT, counterparty_iban=None), ACCOUNTS, 5, Code.FIELD_UNKNOWN),
			"IBAN blank": (replace(OUT, counterparty_iban=" "), ACCOUNTS, 5, Code.FIELD_UNKNOWN),
			"IBAN broken": (replace(OUT, counterparty_iban=BROKEN_IBAN), ACCOUNTS, 5, Code.FIELD_INVALID),
			"its own IBAN": (
				replace(OUT, counterparty_iban=GIRO_IBAN),
				ACCOUNTS,
				5,
				Code.COUNTERPARTY_IS_SAME_ACCOUNT,
			),
			"two accounts with the IBAN": (OUT, (*ACCOUNTS, twin), 5, Code.SEVERAL_OWN_ACCOUNTS_WITH_IBAN),
			"unknown own account": (replace(OUT, account="cash"), ACCOUNTS, 5, Code.OWN_ACCOUNT_UNKNOWN),
			"own account twice": (OUT, (*ACCOUNTS, GIRO), 5, Code.SETTING_INVALID),
			"row in another currency": (replace(OUT, currency="USD"), ACCOUNTS, 5, Code.CURRENCY_MISMATCH),
			"other account in another currency": (
				OUT,
				(GIRO, replace(SAVINGS, currency="USD")),
				5,
				Code.CURRENCY_MISMATCH,
			),
			"amount unknown": (replace(OUT, amount=None), ACCOUNTS, 5, Code.FIELD_UNKNOWN),
			"currency unknown": (replace(OUT, currency=None), ACCOUNTS, 5, Code.FIELD_UNKNOWN),
			"currency invalid": (replace(OUT, currency="EURO"), ACCOUNTS, 5, Code.FIELD_INVALID),
			"negative window": (OUT, ACCOUNTS, -1, Code.SETTING_INVALID),
			"window as text": (OUT, ACCOUNTS, "5", Code.SETTING_INVALID),
			"window as flag": (OUT, ACCOUNTS, True, Code.SETTING_INVALID),
		}
		for name, (leg, accounts, window, code) in cases.items():
			with self.subTest(name):
				result = self.pair(leg, IN, accounts=accounts, window=window)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertEqual(result.codes(), (code,))


SETTINGS = ServiceTransferSettings("service", ("T0300", "T0400"), counterparty_ibans=(SERVICE_IBAN,))
# A withdrawal from the payment service to the giro account, and the bank row two days later.
SERVICE_OUT = row(
	"service-out",
	account="service",
	source_event_code="T0400",
	source_bank_reference="1AB23CD45EF",
)
BANK_IN = row(
	"bank-in",
	amount=Decimal("100.00"),
	counterparty_iban=SERVICE_IBAN,
	text="Payment service Europe 1AB23CD45EF withdrawal",
	booking_date=DAY + timedelta(days=2),
)


class ServiceTransferTest(TestCase):
	def pair(self, leg, *candidates, settings=SETTINGS, accounts=ACCOUNTS):
		return pair_service_transfer(leg, accounts, candidates, settings)

	def test_a_service_record_pairs_with_its_bank_row_from_either_side(self):
		result = self.pair(SERVICE_OUT, BANK_IN)
		self.assertEqual(result.status, Status.CERTAIN)
		self.assertEqual(result.value, TransferPairing(SERVICE_OUT, "giro", BANK_IN))
		self.assertEqual(
			result.reasons,
			(
				reason(Code.SERVICE_TRANSFER_EVENT, event="T0400"),
				reason(Code.TRANSFER_PAIRED, mirror="bank-in"),
			),
		)
		back = self.pair(BANK_IN, SERVICE_OUT)
		self.assertEqual(back.value, TransferPairing(BANK_IN, "service", SERVICE_OUT))
		self.assertEqual(back.codes(), (Code.SERVICE_TRANSFER_EVENT, Code.TRANSFER_PAIRED))

	def test_the_bank_reference_may_be_the_reference_of_the_bank_row(self):
		bank = replace(BANK_IN, text=None, reference="1ab23cd45ef")
		self.assertEqual(self.pair(SERVICE_OUT, bank).value.mirror, bank)
		self.assertEqual(self.pair(bank, SERVICE_OUT).value.mirror, SERVICE_OUT)

	def test_the_event_code_is_read_in_any_case(self):
		record = replace(SERVICE_OUT, source_event_code=" t0400 ")
		self.assertEqual(self.pair(record, BANK_IN).codes()[-1], Code.TRANSFER_PAIRED)

	def test_near_misses_leave_the_service_record_alone(self):
		cases = {
			"reference inside a longer token": replace(BANK_IN, text="Payment X1AB23CD45EF"),
			"amount off by 0.01": replace(BANK_IN, amount=Decimal("100.01")),
			"outside the window by a day": replace(BANK_IN, booking_date=DAY + timedelta(days=6)),
			"same direction": replace(BANK_IN, amount=Decimal("-100.00")),
			"other currency": replace(BANK_IN, currency="USD"),
			"other company": replace(BANK_IN, company=OTHER_COMPANY, account="holding"),
			"on the service account": replace(BANK_IN, account="service"),
		}
		for name, bank in cases.items():
			with self.subTest(name):
				result = self.pair(SERVICE_OUT, bank)
				self.assertEqual(result.status, Status.CERTAIN)
				self.assertEqual(result.value, TransferPairing(SERVICE_OUT, None))
				self.assertEqual(result.codes()[-1], Code.TRANSFER_LEG_ALONE)

	def test_a_bank_row_alone_is_no_transfer_leg(self):
		result = self.pair(BANK_IN)
		self.assertEqual((result.status, result.codes()), (Status.NOT_CERTAIN, (Code.COUNTERPART_MISSING,)))
		other_event = replace(SERVICE_OUT, source_event_code="T0006")
		self.assertEqual(self.pair(BANK_IN, other_event).codes(), (Code.COUNTERPART_MISSING,))
		without_reference = replace(SERVICE_OUT, source_bank_reference=None)
		self.assertEqual(self.pair(BANK_IN, without_reference).codes(), (Code.COUNTERPART_MISSING,))
		stranger = replace(BANK_IN, counterparty_iban=STRANGER_IBAN)
		self.assertEqual(self.pair(stranger).status, Status.NOT_APPLICABLE)
		self.assertEqual(self.pair(stranger).codes(), (Code.NOT_A_SERVICE_TRANSFER,))
		silent = replace(BANK_IN, counterparty_iban=None, text=None, reference=" ")
		self.assertEqual(self.pair(silent).reasons, (reason(Code.FIELD_UNKNOWN, field="reference,text"),))

	def test_two_bank_rows_are_not_certain(self):
		second = replace(BANK_IN, key="bank-in-2")
		result = self.pair(SERVICE_OUT, BANK_IN, second)
		self.assertEqual(result.reasons[-1], reason(Code.SEVERAL_MIRRORS, count=2))
		self.assertEqual(len(result.candidates), 2)

	def test_two_service_records_are_not_certain(self):
		twin = replace(SERVICE_OUT, key="service-out-2")
		self.assertEqual(self.pair(BANK_IN, SERVICE_OUT, twin).codes()[-1], Code.SEVERAL_MIRRORS)
		result = self.pair(SERVICE_OUT, BANK_IN, twin)
		self.assertEqual(result.status, Status.NOT_CERTAIN)
		self.assertEqual(result.reasons[-1], reason(Code.MIRROR_AMBIGUOUS, mirror="bank-in"))

	def test_a_counterpart_without_dates_is_not_certain(self):
		bank = replace(BANK_IN, booking_date=None, value_date=None)
		self.assertEqual(self.pair(SERVICE_OUT, bank).codes()[-1], Code.MIRROR_DATE_UNKNOWN)

	def test_service_records_that_are_no_transfer_or_not_certain(self):
		cases = {
			"other event": (replace(SERVICE_OUT, source_event_code="T0006"), Status.NOT_APPLICABLE, "not"),
			"event unknown": (replace(SERVICE_OUT, source_event_code=None), Status.NOT_CERTAIN, "event"),
			"bank reference unknown": (
				replace(SERVICE_OUT, source_bank_reference=""),
				Status.NOT_CERTAIN,
				"ref",
			),
		}
		expected = {
			"not": (reason(Code.NOT_A_SERVICE_TRANSFER),),
			"event": (reason(Code.FIELD_UNKNOWN, field="source_event_code"),),
			"ref": (reason(Code.FIELD_UNKNOWN, field="source_bank_reference"),),
		}
		for name, (record, status, key) in cases.items():
			with self.subTest(name):
				result = self.pair(record, BANK_IN)
				self.assertEqual((result.status, result.reasons), (status, expected[key]))

	def test_settings_and_rows_that_cannot_be_read(self):
		cases = {
			"service account not own": (
				SERVICE_OUT,
				replace(SETTINGS, service_account="wallet"),
				"service_account",
			),
			"window invalid": (SERVICE_OUT, replace(SETTINGS, window_days=None), "window_days"),
		}
		for name, (record, settings, setting) in cases.items():
			with self.subTest(name):
				result = self.pair(record, BANK_IN, settings=settings)
				self.assertEqual(result.reasons, (reason(Code.SETTING_INVALID, setting=setting),))
		self.assertEqual(self.pair(replace(BANK_IN, currency=None)).codes(), (Code.FIELD_UNKNOWN,))


class TransitTest(TestCase):
	def test_each_leg_posts_through_the_transit_account_on_its_own_date(self):
		out = transfer_leg_posting(TransferPairing(OUT, "savings", IN))
		self.assertTrue(out.certain)
		self.assertEqual(
			out.value,
			Posting(
				DAY,
				"EUR",
				(
					PostingLine(Role.BANK, Side.CREDIT, Decimal("100.00"), qualifier="giro"),
					PostingLine(Role.TRANSIT, Side.DEBIT, Decimal("100.00")),
				),
			),
		)
		self.assertEqual(
			out.reasons, (reason(Code.TRANSFER_LEG_POSTING, date=DAY, amount="100.00", direction="credit"),)
		)
		incoming = transfer_leg_posting(TransferPairing(IN, "giro", OUT)).value
		self.assertEqual(incoming.posting_date, DAY + timedelta(days=2))
		self.assertEqual(
			incoming.lines,
			(
				PostingLine(Role.BANK, Side.DEBIT, Decimal("100.00"), qualifier="savings"),
				PostingLine(Role.TRANSIT, Side.CREDIT, Decimal("100.00")),
			),
		)

	def test_a_leg_without_date_amount_or_currency_has_no_posting(self):
		for field in ("booking_date", "amount", "currency"):
			with self.subTest(field=field):
				result = transfer_leg_posting(TransferPairing(replace(OUT, **{field: None}), "savings"))
				self.assertEqual(result.reasons, (reason(Code.FIELD_UNKNOWN, field=field),))

	def test_the_open_transit_balance_is_what_is_in_flight(self):
		out = transfer_leg_posting(TransferPairing(OUT, "savings", IN)).value
		incoming = transfer_leg_posting(TransferPairing(IN, "giro", OUT)).value
		self.assertEqual(open_transit_balance([out, incoming]).value, (("EUR", Decimal("0.00")),))
		self.assertEqual(open_transit_balance([out]).value, (("EUR", Decimal("100.00")),))
		self.assertEqual(
			open_transit_balance([out, incoming], on=DAY + timedelta(days=1)).value,
			(("EUR", Decimal("100.00")),),
		)
		self.assertEqual(open_transit_balance([]).value, ())
		dollars = replace(incoming, currency="USD")
		result = open_transit_balance([out, dollars])
		self.assertEqual(result.value, (("EUR", Decimal("100.00")), ("USD", Decimal("-100.00"))))
		self.assertEqual(
			result.reasons, (reason(Code.TRANSIT_BALANCE, balances=("EUR 100.00", "USD -100.00")),)
		)

	def test_a_posting_that_cannot_be_read_makes_the_balance_not_certain(self):
		out = transfer_leg_posting(TransferPairing(OUT, "savings", IN)).value
		broken_line = PostingLine(Role.TRANSIT, Side.DEBIT, 1.5)
		cases = [
			replace(out, currency="euro"),
			replace(out, posting_date=None),
			replace(out, lines=(broken_line,)),
			replace(out, lines=(PostingLine(Role.TRANSIT, "both", Decimal(1)),)),
			replace(out, lines=(PostingLine(Role.TRANSIT, Side.DEBIT, Decimal("NaN")),)),
		]
		for posting in cases:
			with self.subTest(posting=posting):
				result = open_transit_balance([posting])
				self.assertEqual(result.reasons, (reason(Code.FIELD_INVALID, field="posting"),))
		self.assertEqual(
			open_transit_balance([out], on="2027-01-01").reasons,
			(reason(Code.SETTING_INVALID, setting="on"),),
		)
