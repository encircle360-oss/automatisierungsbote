"""A credit note: the sign comes from the type of the document and not from the printed sign, and a credit note of a net
amount of 0 that refunds only VAT and names the invoice before it proposes reverse charge for that invoice."""

from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.packs.documents.credit_notes import (
	document_sign,
	sign_decision,
	signed_amount,
	signed_totals,
	vat_only_credit_note,
)
from automatisierungsbote.packs.documents.fixed_rules import Code, Effect
from automatisierungsbote.tests.documents_data import FRENCH_VAT_ID, IRISH_VAT_ID, reading


def vat_refund(**changes):
	"""A credit note over a net amount of 0 that refunds 34.20 of VAT and names an invoice."""
	named = {
		"kind": "credit_note",
		"country": "IE",
		"vat_id": IRISH_VAT_ID,
		"net": "0.00",
		"tax": "34.20",
		"preceding": "RE-2026-0010",
	}
	value = reading(**{**named, **changes})
	value["totals"]["total_gross"] = "34.20"
	return value


class SignTest(TestCase):
	def test_the_sign_comes_from_the_type_of_the_document(self):
		self.assertEqual(document_sign("credit_note"), -1)
		self.assertEqual(document_sign(" Invoice "), 1)
		self.assertEqual(document_sign("receipt"), 1)
		for kind in ("correction", "proforma", "reminder", "other", ""):
			with self.subTest(kind=kind):
				self.assertIsNone(document_sign(kind))

	def test_a_credit_note_is_negative_whatever_sign_it_prints(self):
		self.assertEqual(signed_amount("credit_note", "34.20"), Decimal("-34.20"))
		self.assertEqual(signed_amount("credit_note", "-34.20"), Decimal("-34.20"))
		self.assertEqual(signed_amount("invoice", "-34.20"), Decimal("34.20"))
		self.assertEqual(signed_amount("receipt", "34.20"), Decimal("34.20"))

	def test_an_amount_without_a_sign_or_a_reading_is_none(self):
		self.assertIsNone(signed_amount("correction", "34.20"))
		self.assertIsNone(signed_amount("credit_note", ""))
		self.assertIsNone(signed_amount("credit_note", "34,20"))

	def test_the_totals_are_signed_by_the_type(self):
		value = reading(kind="credit_note")
		self.assertEqual(
			signed_totals(value),
			{
				"total_net": Decimal("-100.00"),
				"total_vat": Decimal("-19.00"),
				"total_gross": Decimal("-119.00"),
			},
		)
		self.assertEqual(signed_totals(reading())["total_gross"], Decimal("119.00"))

	def test_totals_that_are_not_all_read_or_have_no_sign_are_none(self):
		value = reading(kind="credit_note")
		value["totals"]["total_vat"] = ""
		self.assertIsNone(signed_totals(value))
		self.assertIsNone(signed_totals(reading(kind="correction")))

	def test_the_decision_names_the_type_that_fixed_the_sign(self):
		result = sign_decision(reading(kind="credit_note"))
		self.assertEqual((result.code, result.effect), (Code.CREDIT_NOTE_SIGN_FROM_TYPE, Effect.FIXED))
		self.assertEqual(result.detail, {"type": "credit_note", "sign": "-1"})

	def test_a_type_without_a_sign_holds_the_document(self):
		result = sign_decision(reading(kind="correction"))
		self.assertEqual((result.code, result.effect), (Code.DOCUMENT_TYPE_HAS_NO_SIGN, Effect.HOLD))
		self.assertEqual(sign_decision({}).detail, {"type": "none"})


class VatRefundTest(TestCase):
	def test_a_credit_note_of_vat_only_proposes_reverse_charge_for_the_invoice_it_names(self):
		result = vat_only_credit_note(vat_refund())
		self.assertEqual((result.code, result.effect), (Code.VAT_REFUND_CREDIT_NOTE, Effect.PROPOSE))
		self.assertEqual(result.tax_choices, ("eu_goods", "eu_service_rc"))
		self.assertIsNone(result.tax_case)
		self.assertEqual(result.detail, {"invoice": "RE-2026-0010", "vat": "34.20", "seat": "IE"})

	def test_the_seat_in_a_third_country_fixes_the_tax_case(self):
		result = vat_only_credit_note(vat_refund(country="US", vat_id=""))
		self.assertEqual(result.tax_case, "third_country_rc")
		self.assertEqual(result.tax_choices, ("third_country_rc",))

	def test_a_refund_that_prints_its_vat_negative_is_the_same(self):
		value = vat_refund(tax="-34.20")
		value["totals"]["total_gross"] = "-34.20"
		self.assertEqual(vat_only_credit_note(value).detail["vat"], "34.20")

	def test_a_gross_that_is_not_printed_is_no_reason_to_hold(self):
		value = vat_refund(country="FR", vat_id=FRENCH_VAT_ID)
		value["totals"]["total_gross"] = ""
		self.assertEqual(vat_only_credit_note(value).effect, Effect.PROPOSE)

	def test_a_document_that_is_no_such_credit_note_is_not_judged(self):
		self.assertIsNone(vat_only_credit_note(vat_refund(kind="invoice")))
		self.assertIsNone(vat_only_credit_note(vat_refund(net="10.00")))
		self.assertIsNone(vat_only_credit_note(vat_refund(net="")))
		self.assertIsNone(vat_only_credit_note(vat_refund(tax="0.00")))
		self.assertIsNone(vat_only_credit_note(vat_refund(tax="")))

	def test_amounts_that_are_not_read_or_do_not_agree_hold_the_document(self):
		value = vat_refund()
		value["totals"]["total_gross"] = "40.00"
		result = vat_only_credit_note(value)
		self.assertEqual((result.code, result.effect), (Code.AMOUNT_INCONSISTENT, Effect.HOLD))
		self.assertEqual(result.detail, {"total_vat": "34.20", "total_gross": "40.00"})
		value["totals"]["total_gross"] = "34,20"
		self.assertEqual(vat_only_credit_note(value).code, Code.AMOUNT_INCONSISTENT)

	def test_a_credit_note_that_names_no_invoice_is_held(self):
		result = vat_only_credit_note(vat_refund(preceding=""))
		self.assertEqual((result.code, result.effect), (Code.VAT_REFUND_WITHOUT_REFERENCE, Effect.HOLD))

	def test_an_unclear_seat_holds_the_document(self):
		result = vat_only_credit_note(vat_refund(country="US"))
		self.assertEqual((result.code, result.effect), (Code.SEAT_UNCLEAR, Effect.HOLD))

	def test_a_domestic_or_unknown_seat_holds_the_document(self):
		domestic = vat_only_credit_note(vat_refund(country="DE", vat_id="DE123456789"))
		self.assertEqual((domestic.code, domestic.effect), (Code.VAT_REFUND_SEAT_NOT_FOREIGN, Effect.HOLD))
		self.assertEqual(domestic.detail, {"seat": "DE"})
		unknown = vat_only_credit_note(vat_refund(country="", vat_id=""))
		self.assertEqual(unknown.detail, {"seat": "none"})
