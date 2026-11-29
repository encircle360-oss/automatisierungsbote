"""The safe pattern subset: what it matches like a regular expression, what it refuses when it is compiled, and that
no pattern takes long, whatever the text."""

import random
import re
import time
from unittest import TestCase

from automatisierungsbote.core.pattern import (
	MAX_PATTERN_LENGTH,
	MAX_TEXT_LENGTH,
	PatternError,
	compile_pattern,
)


class MatchTest(TestCase):
	CASES = (
		("abc", "xxabcxx", True),
		("abc", "ab c", False),
		("^abc", "abcd", True),
		("^abc", "xabc", False),
		("abc$", "xxabc", True),
		("abc$", "abcx", False),
		("^abc$", "abc", True),
		("^abc$", "abcabc", False),
		("a.c", "abc", True),
		("a.c", "ac", False),
		(r"\d{4}", "RE 2026 01", True),
		(r"\d{4}", "RE 202", False),
		(r"\D", "123", False),
		(r"\w+", "---", False),
		(r"\W", "abc_1", False),
		(r"\s", "a b", True),
		(r"\S", "   ", False),
		("[a-c]+x", "bbx", True),
		("[^0-9]", "123", False),
		("[^0-9]", "12a", True),
		(r"[\d_]", "a_", True),
		(r"[\d]", "ab", False),
		("[-a]", "-", True),
		("[a-]", "-", True),
		(r"[\]]", "]", True),
		("ab*c", "ac", True),
		("ab*c", "abbbc", True),
		("ab+c", "ac", False),
		("ab?c", "abbc", False),
		("ab{2}c", "abbc", True),
		("ab{2}c", "abc", False),
		("ab{2,}c", "abbbbc", True),
		("ab{1,2}c", "abbbc", False),
		("ab{0,2}c", "ac", True),
		("^re-|^ar-", "AR-2026", True),
		("gebühr|entgelt", "Kontoentgelt", True),
		("gebühr|entgelt", "Zinsen", False),
		(r"\$\.\*\+\?\{\}\[\]\(\)\|\\\^\-\/", "$.*+?{}[]()|\\^-/", True),
		("x*$", "abc", True),
		("a", "", False),
		("b*", "", True),
	)

	def test_matches_like_a_regular_expression_ignoring_case(self):
		for pattern, text, expected in self.CASES:
			with self.subTest(pattern=pattern, text=text):
				self.assertIs(compile_pattern(pattern).search(text), expected)
				self.assertIs(re.search(pattern, text, re.IGNORECASE) is not None, expected)

	def test_case_is_ignored_on_both_sides(self):
		self.assertTrue(compile_pattern("GEBÜHR").search("gebühr"))
		self.assertTrue(compile_pattern("[A-Z]{2}\\d\\d").search("de12"))
		self.assertTrue(compile_pattern("[a-z]").search("Q"))
		self.assertFalse(compile_pattern("[^a-z]").search("Q"))
		self.assertFalse(compile_pattern("straße").search("STRASSE"))

	def test_agrees_with_python_on_random_texts(self):
		randomness = random.Random(42)  # noqa: S311  invented data, not secrets
		patterns = ("a+b", "^ab*c$", "[ab]{2,3}c", "a.?b|ca", r"\d+\.\d{2}$", "[^a]b+")
		for _ in range(300):
			text = "".join(randomness.choice("abc.1 ") for _ in range(randomness.randint(0, 10)))
			for pattern in patterns:
				with self.subTest(pattern=pattern, text=text):
					self.assertIs(
						compile_pattern(pattern).search(text), re.search(pattern, text, re.I) is not None
					)

	def test_a_text_too_long_is_not_searched(self):
		pattern = compile_pattern("a")
		self.assertTrue(pattern.search("a" * MAX_TEXT_LENGTH))
		self.assertIsNone(pattern.search("a" * (MAX_TEXT_LENGTH + 1)))

	def test_no_pattern_backtracks(self):
		for source in ("a+a+b", "a*a*a*a*a*a*a*a*b", "[ab]*[ab]*[ab]*c", ".*.*.*.*x"):
			with self.subTest(pattern=source):
				pattern = compile_pattern(source)
				started = time.perf_counter()
				self.assertFalse(pattern.search("a" * MAX_TEXT_LENGTH))
				self.assertLess(time.perf_counter() - started, 5)


class RefuseTest(TestCase):
	def test_what_is_outside_the_subset_is_refused(self):
		wrong = (
			"",
			None,
			1,
			"a" * (MAX_PATTERN_LENGTH + 1),
			"(ab)",
			"a)",
			"*a",
			"a**",
			"a+?",
			"a{2}+",
			"^*",
			"a^",
			"a$b",
			"]",
			"}",
			"a|",
			"|a",
			"^",
			"$",
			"a{0}",
			r"\b",
			r"\1",
			"a\\",
			"[abc",
			"[]",
			"[^]",
			"[a[]",
			"[z-a]",
			r"[a-\d]",
			"a{",
			"a{,3}",
			"a{2",
			"a{2x}",
			"a{51}",
			"a{1,51}",
			"a{3,2}",
			"[a-z]{50}" * 9,
			"a{50}b{50}c{50}d{50}e{50}f{50}g{50}h{50}i{50}",
			"a{50}b{50}c{50}d{50}e{50}|f{50}g{50}h{50}i{50}j{50}",
		)
		for source in wrong:
			with self.subTest(pattern=source), self.assertRaises(PatternError):
				compile_pattern(source)

	def test_a_refusal_says_what_to_do(self):
		with self.assertRaises(PatternError) as raised:
			compile_pattern("a(b|c)")
		self.assertIn("groups are not supported", str(raised.exception))
		with self.assertRaises(PatternError) as raised:
			compile_pattern("1$2")
		self.assertIn("\\$", str(raised.exception))

	def test_the_limits_are_allowed(self):
		compile_pattern("a" * MAX_PATTERN_LENGTH)
		compile_pattern("a{50}")
		compile_pattern("a{0,50}b{50}c{50}d{50}e{50}f{50}g{50}h{50}")
