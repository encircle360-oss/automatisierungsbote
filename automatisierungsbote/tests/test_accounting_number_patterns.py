"""A pattern of invoice numbers derived from the numbers a company already has: letters are kept, each run of digits
becomes a run of digits of the lengths seen, other characters are kept as they are; the most common shapes are joined
until nearly every number matches, and the pattern says which share of the numbers it matches. Invented numbers
only."""

from unittest import TestCase

from automatisierungsbote.core.pattern import compile_pattern
from automatisierungsbote.packs.accounting.normalise import invoice_numbers
from automatisierungsbote.packs.accounting.number_patterns import derive_pattern


class DerivePatternTest(TestCase):
	def test_one_shape_with_digit_runs_of_one_length(self):
		derived = derive_pattern(["ACC-SINV-2026-00001", "ACC-SINV-2026-00002", "ACC-SINV-2027-00113"])
		self.assertEqual(derived.pattern, r"ACC-SINV-\d{4}-\d{5}")
		self.assertEqual((derived.matched, derived.total), (3, 3))
		self.assertEqual(derived.share, 100)

	def test_digit_runs_of_several_lengths_and_other_characters(self):
		derived = derive_pattern(["RE 12/7", "RE 1234/26", "re 99/2026"])
		self.assertEqual(derived.pattern, r"RE \d{2,4}/\d{1,4}")
		self.assertEqual((derived.matched, derived.total), (3, 3))
		compile_pattern(derive_pattern(["A.1", "A.22"]).pattern)
		self.assertEqual(derive_pattern(["A.1", "A.22"]).pattern, r"A\.\d{1,2}")

	def test_the_most_common_shapes_until_nearly_every_number_matches(self):
		numbers = [f"RE-{index:05d}" for index in range(18)] + ["2026-001", "GS-7"]
		derived = derive_pattern(numbers)
		self.assertEqual(derived.pattern, r"RE-\d{5}|\d{4}-\d{3}")
		self.assertEqual((derived.matched, derived.total, derived.share), (19, 20, 95))
		self.assertEqual(derived.examples, ("RE-00000", "2026-001"))

	def test_the_pattern_finds_the_numbers_in_the_text_of_a_bank_row(self):
		derived = derive_pattern(["ACC-SINV-2026-00001", "ACC-SINV-2026-00002"])
		compile_pattern(derived.pattern)
		found = invoice_numbers(derived.pattern, "Payment ACC-SINV-2026-00017 thanks")
		self.assertEqual(found.value, ("acc-sinv-2026-00017",))

	def test_numbers_that_repeat_or_are_empty_count_once_or_not_at_all(self):
		derived = derive_pattern(["RE-1", "RE-1", " ", None, "RE-22"])
		self.assertEqual((derived.pattern, derived.total), (r"RE-\d{1,2}", 2))

	def test_without_numbers_there_is_no_pattern(self):
		derived = derive_pattern([])
		self.assertEqual((derived.pattern, derived.matched, derived.total, derived.share), (None, 0, 0, 0))

	def test_a_number_too_long_for_a_pattern_gives_none(self):
		derived = derive_pattern(["R" * 250])
		self.assertEqual((derived.pattern, derived.matched, derived.total), (None, 0, 1))

	def test_a_pattern_stays_within_the_bounds_of_the_safe_subset(self):
		numbers = [f"{'X' * 40}{index}-{'Y' * 40}" for index in range(10)] + [
			f"{chr(65 + index) * 60}-1" for index in range(10)
		]
		derived = derive_pattern(numbers)
		compile_pattern(derived.pattern)
		self.assertLessEqual(len(derived.pattern), 200)
		self.assertLess(derived.matched, derived.total)
