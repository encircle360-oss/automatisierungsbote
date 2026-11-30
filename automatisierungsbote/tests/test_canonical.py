"""The canonical form of stored and hashed values: sorted keys, no whitespace, exact decimals, tagged dates, no
floats; the same content gives the same text and hash whatever the order of the keys."""

import json
import random
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from unittest import TestCase

from automatisierungsbote.core.canonical import (
	CanonicalError,
	canonical_json,
	decimal_text,
	digest,
	freeze,
	plain,
	written_json,
)
from automatisierungsbote.core.names import NAME, is_name


class NamesTest(TestCase):
	def test_a_name_is_a_plain_string(self):
		self.assertTrue(is_name("bank.fees"))
		for wrong in ("Bank", "", None, 1, "a..b"):
			with self.subTest(name=wrong):
				self.assertFalse(is_name(wrong))
		self.assertIsNotNone(NAME.fullmatch("own_account.transfer"))


class DecimalTextTest(TestCase):
	def test_the_exact_value_without_trailing_zeros(self):
		cases = {
			"1.50": "1.5",
			"1.5": "1.5",
			"-0.00": "0",
			"0E+5": "0",
			"1E+2": "100",
			"100": "100",
			"-12.3400": "-12.34",
			"0.000001": "0.000001",
			"12345678901234567890.123456789": "12345678901234567890.123456789",
		}
		for given, expected in cases.items():
			with self.subTest(given=given):
				self.assertEqual(decimal_text(Decimal(given)), expected)

	def test_a_number_that_is_not_finite_or_out_of_range_is_refused(self):
		for given in ("NaN", "sNaN", "Infinity", "-Infinity", "1E+65", "1E-65", "1." + "0" * 70):
			with self.subTest(given=given), self.assertRaises(CanonicalError):
				decimal_text(Decimal(given))


class PlainTest(TestCase):
	def test_values_become_plain_data_with_tags(self):
		berlin = timezone(timedelta(hours=1))
		self.assertEqual(
			plain(
				{
					"none": None,
					"yes": True,
					"count": 3,
					"text": "Gebühr",
					"amount": Decimal("12.50"),
					"day": date(2026, 1, 31),
					"moment": datetime(2026, 1, 31, 13, 0, tzinfo=berlin),
					"list": [1, (2, 3)],
					"mapping": MappingProxyType({"a": 1}),
				}
			),
			{
				"none": None,
				"yes": True,
				"count": 3,
				"text": "Gebühr",
				"amount": {"$decimal": "12.5"},
				"day": {"$date": "2026-01-31"},
				"moment": {"$datetime": "2026-01-31T12:00:00+00:00"},
				"list": [1, [2, 3]],
				"mapping": {"a": 1},
			},
		)

	def test_a_bool_stays_a_bool_and_a_str_enum_becomes_its_value(self):
		class Colour(StrEnum):
			RED = "red"

		self.assertIs(plain(True), True)
		self.assertEqual(type(plain(Colour.RED)), str)
		self.assertEqual(plain(Colour.RED), "red")

	def test_what_has_no_exact_canonical_form_is_refused(self):
		wrong = (
			1.5,
			{1: "a"},
			{"$decimal": "1"},
			datetime(2026, 1, 1),
			{"a": {1, 2}},
			object(),
			"\ud800",
			Decimal("NaN"),
		)
		for value in wrong:
			with self.subTest(value=repr(value)), self.assertRaises(CanonicalError):
				plain(value)


class CanonicalJsonTest(TestCase):
	def test_sorted_keys_and_no_whitespace(self):
		self.assertEqual(canonical_json({"b": [1, 2], "a": "ä"}), '{"a":"ä","b":[1,2]}')

	def test_the_digest_is_the_sha256_of_the_text(self):
		self.assertEqual(digest({}), "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a")
		self.assertEqual(len(digest({"a": 1})), 64)

	def test_equal_amounts_are_one_value_and_types_do_not_collide(self):
		self.assertEqual(digest({"a": Decimal("1.50")}), digest({"a": Decimal("1.5")}))
		self.assertNotEqual(digest({"a": Decimal("1")}), digest({"a": 1}))
		self.assertNotEqual(digest({"a": "1"}), digest({"a": Decimal("1")}))
		self.assertNotEqual(digest({"a": date(2026, 1, 1)}), digest({"a": "2026-01-01"}))
		self.assertEqual(
			digest(datetime(2026, 1, 1, 1, tzinfo=timezone(timedelta(hours=1)))),
			digest(datetime(2026, 1, 1, tzinfo=UTC)),
		)

	def test_the_digest_does_not_depend_on_the_order_of_keys(self):
		randomness = random.Random(20261129)  # noqa: S311  invented data, not secrets
		for _ in range(200):
			items = [
				(f"key_{index}", randomness.choice([None, True, index, f"text {index}", Decimal(index) / 8]))
				for index in range(randomness.randint(0, 12))
			]
			nested = {"inner": dict(items), "list": [dict(items)]}
			shuffled = items[:]
			randomness.shuffle(shuffled)
			nested_shuffled = {"list": [dict(shuffled)], "inner": dict(shuffled)}
			self.assertEqual(digest(nested), digest(nested_shuffled))
			self.assertEqual(canonical_json(nested), canonical_json(nested_shuffled))


class FreezeTest(TestCase):
	def test_a_frozen_value_is_read_only_and_keeps_its_content(self):
		value = {"a": [1, {"b": Decimal("2.0")}]}
		frozen = freeze(value)
		self.assertIsInstance(frozen, MappingProxyType)
		self.assertEqual(frozen["a"][0], 1)
		self.assertIsInstance(frozen["a"], tuple)
		with self.assertRaises(TypeError):
			frozen["a"] = 2  # type: ignore[index]
		value["a"].append(3)
		self.assertEqual(len(frozen["a"]), 2)
		self.assertEqual(digest(frozen), digest({"a": [1, {"b": Decimal(2)}]}))

	def test_a_value_without_canonical_form_is_not_frozen(self):
		with self.assertRaises(CanonicalError):
			freeze({"a": 1.0})


class WrittenJsonTest(TestCase):
	"""The JSON a person would write for a value, as the editors of the desk store it: keys sorted, two spaces of
	indentation, one item per line, characters as they are, and a Decimal as the number it is."""

	def test_the_layout_is_that_of_the_json_module_with_sorted_keys_and_two_spaces(self):
		values = (
			{},
			[],
			{"b": [1, "zwei", None, True], "a": {"names": ["Gebühr"], "ibans": []}, "c": False},
			[{"z": 1, "y": [[]]}, "x"],
			'Kontoführung "Giro"\n',
			-7,
			None,
		)
		for value in values:
			with self.subTest(value=value):
				self.assertEqual(
					written_json(value), json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)
				)
		self.assertEqual(written_json({"b": 1, "a": [2]}), '{\n  "a": [\n    2\n  ],\n  "b": 1\n}')

	def test_a_decimal_is_written_as_its_exact_number_and_a_whole_one_keeps_a_fraction(self):
		self.assertEqual(written_json({"max_amount": Decimal("100.50")}), '{\n  "max_amount": 100.5\n}')
		self.assertEqual(
			written_json([Decimal("-0.010"), Decimal("100"), Decimal("1E+2")]),
			"[\n  -0.01,\n  100.0,\n  100.0\n]",
		)
		self.assertEqual(written_json(Decimal("0.00")), "0.0")

	def test_what_has_no_canonical_form_or_is_no_json_is_refused(self):
		for value in (
			1.5,
			{"$decimal": "1"},
			{1: "a"},
			date(2027, 1, 1),
			datetime(2027, 1, 1, tzinfo=UTC),
			Decimal("NaN"),
			object(),
		):
			with self.subTest(value=value), self.assertRaises(CanonicalError):
				written_json(value)
