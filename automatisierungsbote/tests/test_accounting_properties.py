"""Properties of the accounting pack over many generated records: no function raises, every result has the shape
its status promises, every posting balances, pairing is symmetric, and a second candidate that fits as well never
leaves a result certain. The generator is seeded, so a failure repeats."""

import random
from dataclasses import fields, replace
from datetime import datetime, timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.accounting.charges import Charge, ChargeSettings, classify_charge
from automatisierungsbote.packs.accounting.guards import (
	check_account_currency,
	check_amount_cap,
	check_not_allocated,
	check_period_open,
	check_start_date,
	check_stop_list,
)
from automatisierungsbote.packs.accounting.invoices import InvoiceSettings, match_invoice_payment
from automatisierungsbote.packs.accounting.liabilities import (
	LiabilityPayee,
	LiabilityPayment,
	match_liability_payment,
)
from automatisierungsbote.packs.accounting.normalise import signed_amount
from automatisierungsbote.packs.accounting.records import (
	BankRow,
	InvoiceKind,
	OpenInvoice,
	OpenLiability,
	OwnAccount,
)
from automatisierungsbote.packs.accounting.results import Posting, Result, Side, Status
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
	BANK_IBAN,
	BROKEN_IBAN,
	COMPANY,
	CUSTOMER_IBAN,
	DAY,
	EMPLOYEE_IBAN,
	GIRO_IBAN,
	OTHER_COMPANY,
	SAVINGS_IBAN,
	SERVICE_IBAN,
	STRANGER_IBAN,
	TAX_OFFICE_IBAN,
)

ROUNDS = 400
ODD = [
	None,
	"",
	"  ",
	0,
	1.5,
	True,
	Decimal("NaN"),
	Decimal("sNaN"),
	Decimal("-Infinity"),
	("a",),
	["a"],
	{},
	datetime(2027, 1, 1),
]
TEXTS = [
	"RE-2026-0015",
	"re-2026-0015 RE-2026-0016",
	"LSt 11/2026",
	"Zinsen",
	"Entgelt",
	"1AB23CD45EF",
	"X1AB23CD45EF",
	"SVWZ+RE-2026-0015/EREF+1AB23CD45EF",
	"USt Q4/2026 12-2026",
	"Ü (ß) [x] {y} * # | ? = &",
]
IBANS = [GIRO_IBAN, SAVINGS_IBAN, SERVICE_IBAN, CUSTOMER_IBAN, TAX_OFFICE_IBAN, EMPLOYEE_IBAN, BANK_IBAN]
POOLS = {
	"key": ["a", "b", "c", "d", *ODD],
	"account": ["giro", "savings", "service", "holding", *ODD],
	"company": [COMPANY, COMPANY, OTHER_COMPANY, *ODD],
	"booking_date": [DAY, DAY + timedelta(days=3), DAY - timedelta(days=6), "2027-01-11", *ODD],
	"value_date": [DAY, DAY + timedelta(days=1), *ODD],
	"amount": [
		Decimal("-100.00"),
		Decimal("100.00"),
		Decimal("238.00"),
		Decimal("-412.50"),
		"12.30",
		5,
		*ODD,
	],
	"deposit": [None, None, Decimal("100.00"), Decimal(0), Decimal(-1), *ODD],
	"withdrawal": [None, None, Decimal("100.00"), Decimal(0), *ODD],
	"currency": ["EUR", "eur", "USD", "EURO", *ODD],
	"counterparty_iban": [*IBANS, STRANGER_IBAN, BROKEN_IBAN, "de17 1234 5678 0000 0000 01", *ODD],
	"creditor_id": ["DE98ZZZ09999999999", *ODD],
	"bank_transaction_code": ["805", "814", *ODD],
	"source_event_code": ["T0400", "T0300", "T0006", *ODD],
	"source_bank_reference": ["1AB23CD45EF", *ODD],
}


def pick(generator: random.Random, name: str) -> object:
	return generator.choice(POOLS.get(name, [*TEXTS, *ODD]))


def any_row(generator: random.Random) -> BankRow:
	return BankRow(**{field.name: pick(generator, field.name) for field in fields(BankRow)})


def any_invoice(generator: random.Random) -> OpenInvoice:
	return OpenInvoice(
		number=generator.choice(["RE-2026-0015", "RE-2026-0016", "INV 77/2026", *ODD]),
		kind=generator.choice([InvoiceKind.SALES, InvoiceKind.PURCHASE, "credit", None]),
		company=pick(generator, "company"),
		party=generator.choice(["Customer One", "Supplier One", None]),
		outstanding=pick(generator, "amount"),
		currency=pick(generator, "currency"),
		party_ibans=generator.choice([(CUSTOMER_IBAN,), (), None, (BROKEN_IBAN, 5)]),
	)


def any_liability(generator: random.Random) -> OpenLiability:
	return OpenLiability(
		account_role=generator.choice(["wage_tax", "church_tax", "net_wages", None]),
		company=pick(generator, "company"),
		amount=pick(generator, "amount"),
		period=generator.choice(["2026-11", "2026-Q4", "2026-13", *ODD]),
		party=generator.choice(["Employee One", None]),
	)


def any_account(generator: random.Random) -> OwnAccount:
	return OwnAccount(
		key=pick(generator, "account"),
		company=pick(generator, "company"),
		currency=pick(generator, "currency"),
		iban=pick(generator, "counterparty_iban"),
	)


SERVICE_SETTINGS = ServiceTransferSettings("service", ("T0300", "T0400"), (SERVICE_IBAN,))
CHARGE_SETTINGS = ChargeSettings(
	"giro",
	Decimal(50),
	Decimal(1000),
	("805",),
	("814",),
	("Entgelt",),
	("Zinsen",),
	("Example Bank AG",),
	(BANK_IBAN,),
)
INVOICE_SETTINGS = InvoiceSettings(sales_pattern=r"RE-\d{4}-\d{4}")
PAYEES = (
	LiabilityPayee(("wage_tax", "church_tax"), ibans=(TAX_OFFICE_IBAN,)),
	LiabilityPayee(("net_wages",), ibans=(EMPLOYEE_IBAN,), party="Employee One"),
)


def all_results(generator: random.Random) -> list[Result]:
	"""Every public decision of the pack on one generated row and generated surroundings."""
	subject = any_row(generator)
	rows = [any_row(generator) for _ in range(generator.randrange(4))]
	accounts = [*ACCOUNTS, *(any_account(generator) for _ in range(generator.randrange(3)))]
	invoices = [any_invoice(generator) for _ in range(generator.randrange(4))]
	liabilities = [any_liability(generator) for _ in range(generator.randrange(4))]
	pairing = TransferPairing(subject, None)
	leg = transfer_leg_posting(pairing)
	return [
		signed_amount(subject),
		pair_own_transfer(subject, accounts, rows, generator.choice([5, 0, -1, None])),
		pair_service_transfer(subject, accounts, rows, SERVICE_SETTINGS),
		leg,
		open_transit_balance([leg.value] if leg.value else [], generator.choice([None, DAY, "x"])),
		match_invoice_payment(subject, invoices, INVOICE_SETTINGS),
		classify_charge(subject, CHARGE_SETTINGS),
		match_liability_payment(subject, liabilities, PAYEES),
		check_stop_list(subject, (STRANGER_IBAN,)),
		check_amount_cap(subject, generator.choice([Decimal(500), None, 1.5])),
		check_start_date(subject, generator.choice([DAY, None])),
		check_period_open(generator.choice([True, False, None, "x"])),
		check_not_allocated(generator.choice([True, False, None, 0])),
		check_account_currency(subject, accounts),
	]


def postings_of(result: Result) -> list[Posting]:
	values = [result.value, *result.candidates]
	found = []
	for value in values:
		if isinstance(value, Posting):
			found.append(value)
		elif isinstance(value, Charge | LiabilityPayment):
			found.append(value.posting)
	return found


class PropertyTest(TestCase):
	def test_no_function_raises_and_every_result_keeps_its_shape(self):
		generator = random.Random(20270101)  # noqa: S311  invented data, not secrets
		for _ in range(ROUNDS * 5):
			for result in all_results(generator):
				self.assertTrue(result.reasons)
				if result.status is Status.CERTAIN:
					self.assertIsNotNone(result.value)
					self.assertEqual(result.candidates, ())
				else:
					self.assertIsNone(result.value)
				if result.status is Status.NOT_APPLICABLE:
					self.assertEqual(result.candidates, ())
				for reason in result.reasons:
					self.assertTrue(all(isinstance(value, str) for _, value in reason.params))

	def test_every_posting_balances_in_exact_amounts(self):
		generator = random.Random(4711)  # noqa: S311  invented data, not secrets
		for _ in range(ROUNDS * 5):
			for result in all_results(generator):
				for posting in postings_of(result):
					debit = sum(
						(line.amount for line in posting.lines if line.side == Side.DEBIT), Decimal(0)
					)
					credit = sum(
						(line.amount for line in posting.lines if line.side == Side.CREDIT), Decimal(0)
					)
					self.assertEqual(debit, credit)
					self.assertTrue(
						all(isinstance(line.amount, Decimal) and line.amount > 0 for line in posting.lines)
					)


def transfer_rows(generator: random.Random) -> list[BankRow]:
	"""Rows between the giro and the savings account that are near each other: the cases where pairing is hard."""
	rows = []
	for index in range(generator.randrange(2, 6)):
		account = generator.choice(["giro", "savings"])
		other_iban = SAVINGS_IBAN if account == "giro" else GIRO_IBAN
		rows.append(
			BankRow(
				key=f"row-{index}",
				account=account,
				company=COMPANY,
				booking_date=DAY + timedelta(days=generator.randrange(8)),
				value_date=generator.choice([None, DAY + timedelta(days=generator.randrange(8))]),
				amount=generator.choice([Decimal("100.00"), Decimal("-100.00"), Decimal("100.01")]),
				currency="EUR",
				counterparty_iban=generator.choice([other_iban, other_iban.lower(), STRANGER_IBAN]),
			)
		)
	return rows


def service_rows(generator: random.Random) -> list[BankRow]:
	rows = []
	for index in range(generator.randrange(2, 6)):
		on_service = generator.random() < 0.5
		rows.append(
			BankRow(
				key=f"row-{index}",
				account="service" if on_service else generator.choice(["giro", "savings"]),
				company=COMPANY,
				booking_date=DAY + timedelta(days=generator.randrange(8)),
				amount=generator.choice([Decimal("100.00"), Decimal("-100.00")]),
				currency="EUR",
				counterparty_iban=None if on_service else SERVICE_IBAN,
				text=None if on_service else generator.choice(["ref 1AB23CD45EF", "ref 2ZZ", "1ab23cd45ef"]),
				source_event_code=generator.choice(["T0400", "T0300", "T0006"]) if on_service else None,
				source_bank_reference=generator.choice(["1AB23CD45EF", "2ZZ"]) if on_service else None,
			)
		)
	return rows


class PairingTest(TestCase):
	def assertSymmetric(self, pair, make_rows, seed):
		generator = random.Random(seed)  # noqa: S311  invented data, not secrets
		paired = 0
		for _ in range(ROUNDS):
			rows = make_rows(generator)
			for leg in rows:
				result = pair(leg, rows)
				mirror = result.value.mirror if result.certain else None
				for other in rows:
					back = pair(other, rows)
					back_mirror = back.value.mirror if back.certain else None
					with self.subTest(leg=leg, other=other):
						self.assertEqual(mirror == other, back_mirror == leg)
				paired += mirror is not None
		self.assertGreater(paired, ROUNDS // 10)

	def test_pairing_bank_to_bank_is_symmetric(self):
		self.assertSymmetric(lambda leg, rows: pair_own_transfer(leg, ACCOUNTS, rows, 5), transfer_rows, 1)

	def test_pairing_service_to_bank_is_symmetric(self):
		self.assertSymmetric(
			lambda leg, rows: pair_service_transfer(leg, ACCOUNTS, rows, SERVICE_SETTINGS), service_rows, 2
		)

	def test_a_second_mirror_that_fits_as_well_is_never_certain(self):
		generator = random.Random(3)  # noqa: S311  invented data, not secrets
		for make_rows, pair in (
			(transfer_rows, lambda leg, rows: pair_own_transfer(leg, ACCOUNTS, rows, 5)),
			(service_rows, lambda leg, rows: pair_service_transfer(leg, ACCOUNTS, rows, SERVICE_SETTINGS)),
		):
			for _ in range(ROUNDS):
				rows = make_rows(generator)
				for leg in rows:
					result = pair(leg, rows)
					if result.certain and result.value.mirror is not None:
						twin = replace(result.value.mirror, key="twin")
						self.assertFalse(pair(leg, [*rows, twin]).certain)
						self.assertFalse(pair(twin, [*rows, twin]).certain)

	def test_a_second_invoice_that_fits_as_well_is_never_certain(self):
		generator = random.Random(4)  # noqa: S311  invented data, not secrets
		certain_found = 0
		for _ in range(ROUNDS * 2):
			subject, invoices = near_invoices(generator)
			result = match_invoice_payment(subject, invoices, INVOICE_SETTINGS)
			if result.certain:
				certain_found += 1
				twin = replace(result.value, party="Twin")
				self.assertFalse(match_invoice_payment(subject, [*invoices, twin], INVOICE_SETTINGS).certain)
		self.assertGreater(certain_found, ROUNDS // 20)

	def test_a_second_liability_that_fits_as_well_is_never_certain(self):
		generator = random.Random(5)  # noqa: S311  invented data, not secrets
		certain_found = 0
		for _ in range(ROUNDS * 2):
			subject, liabilities = near_liabilities(generator)
			result = match_liability_payment(subject, liabilities, PAYEES)
			if result.certain:
				certain_found += 1
				twins = [*liabilities, *result.value.liabilities]
				self.assertFalse(match_liability_payment(subject, twins, PAYEES).certain)
		self.assertGreater(certain_found, ROUNDS // 10)


def near_invoices(generator: random.Random) -> tuple[BankRow, list[OpenInvoice]]:
	"""A payment and open invoices that are close to it in number, amount, direction, currency and IBAN."""
	numbers = ["RE-2026-0015", "RE-2026-0016", "INV 77/2026"]
	invoices = [
		OpenInvoice(
			number=generator.choice(numbers),
			kind=generator.choice([InvoiceKind.SALES, InvoiceKind.PURCHASE]),
			company=COMPANY,
			party="Customer One",
			outstanding=generator.choice([Decimal("238.00"), Decimal("238.01")]),
			currency="EUR",
			party_ibans=generator.choice([(CUSTOMER_IBAN,), ()]),
		)
		for _ in range(generator.randrange(1, 4))
	]
	subject = BankRow(
		key="payment",
		account="giro",
		company=COMPANY,
		booking_date=DAY,
		amount=generator.choice([Decimal("238.00"), Decimal("-238.00")]),
		currency="EUR",
		counterparty_iban=generator.choice([CUSTOMER_IBAN, None, STRANGER_IBAN]),
		text=" ".join(generator.sample(numbers, generator.randrange(0, 3))),
	)
	return subject, invoices


def near_liabilities(generator: random.Random) -> tuple[BankRow, list[OpenLiability]]:
	"""A payment to the tax office and open liabilities that are close to it in amount and period."""
	liabilities = [
		OpenLiability(
			account_role=generator.choice(["wage_tax", "church_tax"]),
			company=COMPANY,
			amount=generator.choice([Decimal("412.50"), Decimal("33.00")]),
			period=generator.choice(["2026-10", "2026-11"]),
		)
		for _ in range(generator.randrange(1, 4))
	]
	subject = BankRow(
		key="payment",
		account="giro",
		company=COMPANY,
		booking_date=DAY,
		amount=generator.choice([Decimal("-412.50"), Decimal("-445.50"), Decimal("-33.00")]),
		currency="EUR",
		counterparty_iban=TAX_OFFICE_IBAN,
		text=generator.choice(["LSt", "LSt 11/2026", "LSt 10/2026"]),
	)
	return subject, liabilities
