"""Invented data for the tests of the accounting pack: one company with a giro account, a savings account and a
payment service account, and builders for rows. Every IBAN has bank code 12345678 and valid check digits."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from automatisierungsbote.packs.accounting.records import BankRow, OwnAccount

COMPANY = "Example Trading GmbH"
OTHER_COMPANY = "Example Holding GmbH"

GIRO_IBAN = "DE17123456780000000001"
SAVINGS_IBAN = "DE87123456780000000002"
SERVICE_IBAN = "DE60123456780000000003"
CUSTOMER_IBAN = "DE33123456780000000004"
SUPPLIER_IBAN = "DE06123456780000000005"
TAX_OFFICE_IBAN = "DE76123456780000000006"
EMPLOYEE_IBAN = "DE49123456780000000007"
BANK_IBAN = "DE22123456780000000008"
HOLDING_IBAN = "DE92123456780000000009"
STRANGER_IBAN = "DE65123456780000000010"
# The giro IBAN with one check digit changed.
BROKEN_IBAN = "DE18123456780000000001"

GIRO = OwnAccount("giro", COMPANY, "EUR", iban=GIRO_IBAN, ledger_account="Giro account")
SAVINGS = OwnAccount("savings", COMPANY, "EUR", iban=SAVINGS_IBAN, ledger_account="Savings account")
SERVICE = OwnAccount("service", COMPANY, "EUR", iban=SERVICE_IBAN, ledger_account="Payment service")
HOLDING = OwnAccount("holding", OTHER_COMPANY, "EUR", iban=HOLDING_IBAN)
ACCOUNTS = (GIRO, SAVINGS, SERVICE, HOLDING)

DAY = date(2027, 1, 11)


def row(key: str = "row-1", **fields: object) -> BankRow:
	"""A withdrawal of 100.00 EUR from the giro account on DAY, changed by `fields`."""
	base = BankRow(
		key=key,
		account="giro",
		company=COMPANY,
		booking_date=DAY,
		value_date=DAY,
		amount=Decimal("-100.00"),
		currency="EUR",
	)
	return replace(base, **fields)
