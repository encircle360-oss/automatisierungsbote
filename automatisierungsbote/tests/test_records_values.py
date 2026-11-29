"""The stored form of the values of the core: the options of the select fields, which read as words in the desk, and
the JSON of facts, previews and parameters, which keeps decimals and dates exact both ways."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import canonical_json, written_json
from automatisierungsbote.core.lifecycle import Mode, RuleState
from automatisierungsbote.core.outcome import ModelAnswer, Outcome
from automatisierungsbote.records.values import (
	ANSWERS,
	MODES,
	OUTCOMES,
	REVIEWS,
	STATES,
	Review,
	StoredValueError,
	from_stored,
	parse_object,
	restore,
	to_stored,
)


class OptionsTest(TestCase):
	def test_every_member_of_the_core_has_one_option(self):
		for mapping, members in (
			(STATES, RuleState),
			(MODES, Mode),
			(OUTCOMES, Outcome),
			(ANSWERS, ModelAnswer),
			(REVIEWS, Review),
		):
			with self.subTest(members=members.__name__):
				self.assertEqual(set(mapping), set(members))
				self.assertEqual(len(set(mapping.values())), len(mapping))

	def test_the_options_read_as_words(self):
		self.assertEqual(list(STATES.values()), ["Draft", "Released", "Suspended", "Retired"])
		self.assertEqual(list(MODES.values()), ["Off", "Shadow", "Proposal", "Automatic"])
		self.assertEqual(list(OUTCOMES.values()), ["Certain", "Proposal", "Candidate", "None"])
		self.assertEqual(list(ANSWERS.values()), ["Valid", "No Answer"])
		self.assertEqual(list(REVIEWS.values()), ["Confirmed", "Changed", "Rejected"])

	def test_a_value_goes_there_and_back(self):
		self.assertEqual(to_stored(MODES, Mode.SHADOW), "Shadow")
		self.assertEqual(to_stored(MODES, "automatic"), "Automatic")
		self.assertIs(from_stored(MODES, "Automatic"), Mode.AUTOMATIC)
		self.assertIs(from_stored(STATES, "Retired"), RuleState.RETIRED)

	def test_an_unknown_option_is_refused_both_ways(self):
		with self.assertRaises(StoredValueError) as raised:
			from_stored(MODES, "automatic")
		self.assertEqual(raised.exception.code, "option_unknown")
		for value in ("Shadow", "", None):
			with self.subTest(value=value), self.assertRaises(StoredValueError):
				to_stored(MODES, value)


class RestoreTest(TestCase):
	def test_restores_what_the_canonical_form_tags(self):
		value = {
			"amount": Decimal("12.50"),
			"day": date(2026, 11, 29),
			"at": datetime(2026, 11, 29, 8, 30, tzinfo=UTC),
			"rows": [Decimal("1"), "text", None, True, 3],
			"nested": {"inner": [date(2026, 1, 1)]},
		}
		restored = restore(json.loads(canonical_json(value)))
		self.assertEqual(restored, value)
		self.assertIsInstance(restored["amount"], Decimal)
		self.assertIsInstance(restored["rows"][0], Decimal)
		self.assertEqual(restored["at"].utcoffset(), UTC.utcoffset(None))

	def test_refuses_a_tag_that_does_not_parse_and_a_float(self):
		for value in ({"$decimal": "x"}, {"$date": "2026-13-01"}, {"$datetime": 5}, {"$other": "1"}, 1.5):
			with self.subTest(value=value), self.assertRaises(StoredValueError) as raised:
				restore(value)
			self.assertEqual(raised.exception.code, "stored_value_invalid")

	def test_a_mapping_with_a_tag_and_more_keys_is_refused(self):
		with self.assertRaises(StoredValueError):
			restore({"$decimal": "1", "more": 2})


class ParseObjectTest(TestCase):
	def test_reads_numbers_exactly_and_keeps_strings(self):
		self.assertEqual(
			parse_object('{"account": "4970", "rate": 1.50, "count": 2, "flag": true, "none": null}'),
			{"account": "4970", "rate": Decimal("1.50"), "count": 2, "flag": True, "none": None},
		)
		self.assertIsInstance(parse_object('{"rate": 0.1}')["rate"], Decimal)

	def test_nothing_is_an_empty_object(self):
		for text in ("", "   ", None):
			with self.subTest(text=text):
				self.assertEqual(parse_object(text), {})

	def test_refuses_what_is_no_json_object_with_a_canonical_form(self):
		for text in ("[1]", '"text"', "{", '{"$decimal": "1"}', '{"a": NaN}', '{"a": Infinity}', "1"):
			with self.subTest(text=text), self.assertRaises(StoredValueError) as raised:
				parse_object(text)
			self.assertEqual(raised.exception.code, "parameters_invalid")


class WrittenObjectTest(TestCase):
	def test_what_is_written_reads_back_with_the_same_canonical_form(self):
		values = (
			{"max_amount": Decimal("100.50"), "count": 3, "whole": Decimal("100"), "zero": Decimal("0.0")},
			{
				"phrases": ["Gebühr", "Entgelt"],
				"flag": True,
				"none": None,
				"nested": {"list": [Decimal("-1.5")]},
			},
			{},
		)
		for value in values:
			with self.subTest(value=value):
				self.assertEqual(canonical_json(parse_object(written_json(value))), canonical_json(value))
