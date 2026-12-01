"""A document seen again: the same seller and the same number is attached to the document that exists and never booked
again, whichever way the seller is named, and an invoice and a credit note of one number are held."""

from unittest import TestCase

from automatisierungsbote.packs.documents.duplicates import (
	SeenDocument,
	find_duplicate,
	number_key,
	seller_keys,
)
from automatisierungsbote.packs.documents.fixed_rules import Code, Effect
from automatisierungsbote.tests.documents_data import DOMESTIC_VAT_ID, reading


def seen(ref, number="RE-2026-0042", kind="invoice", **named):
	return SeenDocument(ref, seller_keys(reading(**named)), number, kind)


class KeysTest(TestCase):
	def test_a_number_is_compared_without_case_blanks_and_punctuation(self):
		self.assertEqual(number_key(" re 2026/0042 "), "re20260042")
		self.assertEqual(number_key("RE-2026-0042"), number_key("re.2026.0042"))
		self.assertNotEqual(number_key("INV-0042"), number_key("INV-42"))
		self.assertEqual(number_key(""), "")

	def test_a_seller_is_known_by_every_key_the_reading_gives(self):
		keys = seller_keys(reading(tax_number="12/345/67890"), supplier="SUP-0001")
		self.assertEqual(
			keys,
			{
				"supplier:SUP-0001",
				f"vat_id:{DOMESTIC_VAT_ID.lower()}",
				"tax_number:1234567890",
				"name:examplesuppliergmbh",
			},
		)

	def test_a_key_the_reading_does_not_give_is_left_out(self):
		self.assertEqual(seller_keys(reading(vat_id="", seller="")), frozenset())
		self.assertEqual(seller_keys({}), frozenset())


class DuplicateTest(TestCase):
	def test_the_same_seller_and_number_is_attached_to_the_document_that_exists(self):
		result = find_duplicate(reading(), [seen("PINV-0001")])
		self.assertEqual(result.code, Code.DUPLICATE_DOCUMENT)
		self.assertEqual(result.effect, Effect.ATTACH)
		self.assertEqual(result.detail, {"attach_to": "PINV-0001", "matches": "1"})

	def test_a_copy_of_an_invoice_with_the_number_written_differently_is_found(self):
		result = find_duplicate(reading(number="re 2026 0042"), [seen("PINV-0001")])
		self.assertEqual(result.effect, Effect.ATTACH)

	def test_a_refund_receipt_that_prints_the_number_of_the_credit_note_is_attached(self):
		credit_note = seen("PINV-0002", number="GS-77", kind="credit_note")
		receipt = reading(number="GS-77", kind="receipt")
		self.assertEqual(find_duplicate(receipt, [credit_note]).detail["attach_to"], "PINV-0002")

	def test_the_first_of_several_is_the_one_attached_to(self):
		result = find_duplicate(reading(), [seen("PINV-0001"), seen("PINV-0003")])
		self.assertEqual(result.detail, {"attach_to": "PINV-0001", "matches": "2"})

	def test_the_document_itself_is_no_duplicate_of_itself(self):
		result = find_duplicate(reading(), [seen("PINV-0001")], own_ref="PINV-0001")
		self.assertEqual((result.code, result.effect), (Code.NOT_A_DUPLICATE, Effect.NONE))

	def test_another_number_or_another_seller_is_no_duplicate(self):
		self.assertEqual(
			find_duplicate(reading(number="RE-2026-0043"), [seen("PINV-0001")]).effect, Effect.NONE
		)
		other = seen("PINV-0001", vat_id="DE987654321", seller="Example Other GmbH")
		self.assertEqual(find_duplicate(reading(), [other]).effect, Effect.NONE)
		self.assertEqual(find_duplicate(reading(), []).code, Code.NOT_A_DUPLICATE)

	def test_the_seller_is_found_by_any_key_they_share(self):
		earlier = seen("PINV-0001", vat_id="", seller="Example Supplier GmbH")
		self.assertEqual(find_duplicate(reading(), [earlier]).effect, Effect.ATTACH)
		by_supplier = SeenDocument("PINV-0004", frozenset({"supplier:SUP-0001"}), "RE-2026-0042", "invoice")
		self.assertEqual(find_duplicate(reading(vat_id="", seller=""), [by_supplier]).effect, Effect.NONE)
		self.assertEqual(
			find_duplicate(reading(vat_id="", seller=""), [by_supplier], supplier="SUP-0001").effect,
			Effect.ATTACH,
		)

	def test_a_document_without_a_number_cannot_be_checked(self):
		result = find_duplicate(reading(number=" "), [seen("PINV-0001", number="")])
		self.assertEqual((result.code, result.effect), (Code.DUPLICATE_NOT_CHECKABLE, Effect.NONE))

	def test_an_invoice_and_a_credit_note_of_one_number_are_held(self):
		result = find_duplicate(reading(kind="credit_note"), [seen("PINV-0001")])
		self.assertEqual((result.code, result.effect), (Code.DUPLICATE_TYPE_CONFLICT, Effect.HOLD))
		self.assertEqual(
			result.detail, {"existing": "PINV-0001", "existing_type": "invoice", "type": "credit_note"}
		)
		credit_note = seen("PINV-0002", kind="credit_note")
		self.assertEqual(find_duplicate(reading(), [credit_note]).effect, Effect.HOLD)

	def test_two_credit_notes_of_one_number_are_a_copy(self):
		credit_note = seen("PINV-0002", kind="credit_note")
		self.assertEqual(find_duplicate(reading(kind="credit_note"), [credit_note]).effect, Effect.ATTACH)
