"""Which action of the accounting pack a voucher a person posted for a row suggests, for a rule made from its
decision: a voucher that has the form of one of the five actions suggests it, anything else suggests none."""

from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import accounting
from automatisierungsbote.packs.accounting import site, views
from automatisierungsbote.packs.accounting.plans import (
	FEE,
	INTEREST,
	INVOICE_PAYMENT,
	LIABILITY_PAYMENT,
	TRANSFER_LEG,
)
from automatisierungsbote.packs.accounting.suggestions import IDENTITY, suggested_action
from automatisierungsbote.tests.test_accounting_plans import SETTINGS

BANK = "Giro account"


def journal(*lines):
	return {
		"doctype": "Journal Entry",
		"lines": [
			{"account": account, "debit": Decimal(debit), "credit": Decimal(credit)}
			for account, debit, credit in lines
		],
	}


class SuggestedActionTest(TestCase):
	def test_a_journal_entry_between_the_bank_and_the_account_of_an_action(self):
		cases = (
			((("Transit", 5, 0), (BANK, 0, 5)), TRANSFER_LEG),
			(((BANK, 5, 0), ("Transit", 0, 5)), TRANSFER_LEG),
			((("Bank charges", 5, 0), (BANK, 0, 5)), FEE),
			(((BANK, 5, 0), ("Interest income", 0, 5)), INTEREST),
			((("Wage tax", 3, 0), ("Net wages", 2, 0), (BANK, 0, 5)), LIABILITY_PAYMENT),
		)
		for lines, expected in cases:
			with self.subTest(expected=expected):
				self.assertEqual(suggested_action(journal(*lines), SETTINGS, BANK), expected)

	def test_a_payment_entry_against_an_invoice(self):
		for invoice, payment_type in (("Sales Invoice", "Receive"), ("Purchase Invoice", "Pay")):
			with self.subTest(invoice=invoice):
				voucher = {
					"doctype": "Payment Entry",
					"payment_type": payment_type,
					"invoice_doctype": invoice,
					"invoice": "X-1",
				}
				self.assertEqual(suggested_action(voucher, SETTINGS, BANK), INVOICE_PAYMENT)

	def test_anything_else_suggests_nothing(self):
		cases = (
			journal(("Office costs", 5, 0), (BANK, 0, 5)),
			journal(("Bank charges", 5, 0), ("Transit", 0, 5)),
			journal(("Bank charges", 5, 0), ("Interest income", 0, 5), (BANK, 0, 0)),
			journal(("Bank charges", 5, 0)),
			journal(("Bank charges", 5, 0), ("Other bank", 0, 5)),
			{
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"invoice_doctype": "Purchase Invoice",
				"invoice": "X",
			},
			{"doctype": "Payment Entry", "payment_type": "Pay"},
			{"doctype": "Expense Claim"},
			{"doctype": "Journal Entry", "lines": "x"},
			"not a voucher",
		)
		for voucher in cases:
			with self.subTest(voucher=voucher):
				self.assertIsNone(suggested_action(voucher, SETTINGS, BANK))
		self.assertIsNone(suggested_action(journal(("Transit", 5, 0), (BANK, 0, 5)), SETTINGS, None))
		self.assertIsNone(suggested_action(journal(("Transit", 5, 0), (BANK, 0, 5)), None, BANK))

	def test_a_line_that_is_not_one_is_left_out(self):
		voucher = journal(("Transit", 5, 0), (BANK, 0, 5))
		voucher["lines"].append("not a line")
		voucher["lines"].append({"account": None, "debit": Decimal(0), "credit": Decimal(0)})
		self.assertEqual(suggested_action(voucher, SETTINGS, BANK), TRANSFER_LEG)


class RegisteredTest(TestCase):
	def test_the_pack_declares_what_identifies_a_row_and_how_a_posted_voucher_reads(self):
		registry = build([accounting])
		trigger = registry.trigger(accounting.TRIGGER)
		self.assertIs(trigger.identity, IDENTITY)
		self.assertEqual(IDENTITY.always, ("direction",))
		self.assertEqual(
			IDENTITY.first_of, ("counterparty_iban", "creditor_id", "mandate_reference", "counterparty_name")
		)
		self.assertEqual((IDENTITY.suggested, IDENTITY.name_from), (("description",), ("counterparty_name",)))
		comparer = registry.comparer(accounting.COMPARER)
		self.assertIs(comparer.describe, site.describe_compared)
		self.assertIs(comparer.suggest, site.suggest)
		self.assertTrue(callable(views.describe_voucher))
