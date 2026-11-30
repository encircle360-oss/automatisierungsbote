"""Values a form offers from the documents a trigger evaluates ("Choose from the rows"): a fact declared observed, a
fact provider that can observe it, and what the browser receives of the values seen. An observed value is masked and
travels under a key that only the server can compute, unless its fact is declared plain; the keys name only values
that were offered."""

from datetime import date
from unittest import TestCase

from automatisierungsbote.core import observed
from automatisierungsbote.core.observed import (
	MAX_CHOICES,
	Seen,
	choices,
	chosen,
	masked,
	value_key,
)
from automatisierungsbote.core.registry import Fact, FactProvider, FactType, InvalidEntry

IBAN = "DE60123456780000000003"
OTHER_IBAN = "DE33123456780000000004"
TYPED_IBAN = "DE65123456780000000010"


def provide(document):
	return {}


def observe(company, fact, limit):
	return []


def key(value: str) -> str:
	return f"k-{value[-2:]}"


class DeclarationTest(TestCase):
	def test_a_fact_is_not_observed_unless_declared_and_then_masked_unless_declared_plain(self):
		"""A fact declared observed without more is treated like an account identifier: the default fails closed,
		so that a pack that forgets to say how a value may be shown never shows it in full."""
		plain = Fact("amount", FactType.NUMBER, "Amount")
		self.assertEqual((plain.observed, plain.plain), (False, False))
		iban = Fact("counterparty_iban", FactType.CODE, "Counterparty IBAN", observed=True)
		self.assertEqual((iban.observed, iban.plain), (True, False))
		code = Fact("event_code", FactType.CODE, "Event code", observed=True, plain=True)
		self.assertEqual((code.observed, code.plain), (True, True))
		self.assertTrue(Fact("name", FactType.TEXT, "Name", observed=True).observed)

	def test_only_a_text_or_code_without_choices_or_document_type_is_observed(self):
		for fact_type in (FactType.NUMBER, FactType.DATE, FactType.BOOLEAN):
			with self.subTest(fact_type=fact_type), self.assertRaises(InvalidEntry):
				Fact("fact", fact_type, "Fact", observed=True)
		with self.assertRaises(InvalidEntry):
			Fact("fact", FactType.CODE, "Fact", choices=(("a", "A"),), observed=True)
		with self.assertRaises(InvalidEntry):
			Fact("fact", FactType.TEXT, "Fact", document_type="Company", observed=True)

	def test_plain_needs_observed_and_both_are_true_or_false(self):
		with self.assertRaises(InvalidEntry):
			Fact("fact", FactType.CODE, "Fact", plain=True)
		for value in (1, "yes", None):
			with self.subTest(value=value):
				with self.assertRaises(InvalidEntry):
					Fact("fact", FactType.CODE, "Fact", observed=value)
				with self.assertRaises(InvalidEntry):
					Fact("fact", FactType.CODE, "Fact", observed=True, plain=value)

	def test_a_fact_is_offered_from_the_rows_only_by_a_provider_that_observes(self):
		"""A provider without an observe function, such as one a test builds from a pack's facts, still provides
		them; the form only offers nothing to choose from."""
		facts = (
			Fact("counterparty_iban", FactType.CODE, "Counterparty IBAN", observed=True),
			Fact("amount", FactType.NUMBER, "Amount"),
		)
		with self.assertRaises(InvalidEntry):
			FactProvider("bank", ("bank.submitted",), facts, provide, observe="observe")
		provider = FactProvider("bank", ("bank.submitted",), facts, provide, observe=observe)
		self.assertIs(provider.observe, observe)
		self.assertEqual(
			[(key, provider.observes(key)) for key in ("counterparty_iban", "amount", "unknown")],
			[("counterparty_iban", True), ("amount", False), ("unknown", False)],
		)
		blind = FactProvider("bank", ("bank.submitted",), facts, provide)
		self.assertIsNone(blind.observe)
		self.assertFalse(blind.observes("counterparty_iban"))


class MaskTest(TestCase):
	def test_a_value_is_masked_to_its_first_and_last_four_characters(self):
		self.assertEqual(masked("de60 1234 5678 0000 0000 03"), "DE60…0003")
		self.assertEqual(masked("12345678901"), "1234…8901")
		self.assertEqual(masked("12345678"), "12345678")

	def test_the_key_depends_on_the_secret_and_the_scope_and_hides_the_value(self):
		one = value_key("secret", "user\ncompany", IBAN)
		self.assertEqual(one, value_key(b"secret", "user\ncompany", IBAN))
		self.assertNotEqual(one, value_key("other", "user\ncompany", IBAN))
		self.assertNotEqual(one, value_key("secret", "user\nother", IBAN))
		self.assertNotEqual(one, value_key("secret", "user\ncompany", OTHER_IBAN))
		self.assertNotIn(IBAN[-6:], one)
		self.assertRegex(one, r"^[0-9a-f]{32}$")


class ChoicesTest(TestCase):
	SEEN = (
		Seen(OTHER_IBAN, 2, date(2027, 1, 9), "Example Supplies Ltd", ("Withdrawal",)),
		Seen(IBAN, 7, date(2027, 1, 3), None, ("Deposit", "Withdrawal")),
		Seen("DE22123456780000000008", 2, date(2027, 1, 12)),
		Seen("DE49123456780000000007", 2, None),
	)

	def test_the_values_seen_most_rows_first_then_the_latest_masked_under_their_keys(self):
		found, limited = choices(self.SEEN, [], key, plain=False)
		self.assertFalse(limited)
		self.assertEqual(
			[(item["shown"], item["rows"], item["latest"]) for item in found],
			[
				("DE60…0003", 7, "2027-01-03"),
				("DE22…0008", 2, "2027-01-12"),
				("DE33…0004", 2, "2027-01-09"),
				("DE49…0007", 2, ""),
			],
		)
		self.assertEqual(
			found[2],
			{
				"key": "k-04",
				"shown": "DE33…0004",
				"rows": 2,
				"latest": "2027-01-09",
				"name": "Example Supplies Ltd",
				"kinds": ["Withdrawal"],
				"seen": True,
				"chosen": False,
			},
		)
		self.assertEqual(found[0]["name"], "")
		for iban in (IBAN, OTHER_IBAN, IBAN[4:]):
			self.assertNotIn(iban, repr(found))

	def test_the_values_of_the_condition_are_chosen_and_listed_when_the_rows_lack_them(self):
		found, _limited = choices(self.SEEN, [IBAN.lower(), f" {TYPED_IBAN} "], key, plain=False)
		self.assertEqual([item["chosen"] for item in found], [True, False, False, False, True])
		self.assertEqual(
			{name: found[-1][name] for name in ("key", "shown", "rows", "seen", "chosen")},
			{"key": "k-10", "shown": "DE65…0010", "rows": 0, "seen": False, "chosen": True},
		)

	def test_a_plain_fact_shows_its_values_in_full(self):
		found, _limited = choices([Seen("T0006", 4), Seen("T1107", 1)], ["t1107"], key, plain=True)
		self.assertEqual(
			[(item["shown"], item["chosen"]) for item in found], [("T0006", False), ("T1107", True)]
		)

	def test_at_most_the_limit_of_values_is_listed_and_the_condition_s_values_stay(self):
		seen = [Seen(f"C{number:04d}", 1000 - number) for number in range(MAX_CHOICES + 5)]
		found, limited = choices(seen, ["c0502", "C0600"], key, plain=True)
		self.assertTrue(limited)
		self.assertEqual(len(found), MAX_CHOICES + 2)
		self.assertEqual(
			[(item["shown"], item["rows"], item["seen"], item["chosen"]) for item in found[-2:]],
			[("C0502", 498, True, True), ("C0600", 0, False, True)],
		)
		self.assertEqual(choices(seen[:3], [], key, plain=True, limit=2)[1], True)

	def test_the_keys_name_only_values_that_were_offered(self):
		offered = [IBAN, OTHER_IBAN, IBAN]
		self.assertEqual(chosen(["k-04", "k-03", "k-99", 5, None], offered, key), [IBAN, OTHER_IBAN])
		self.assertEqual(chosen("k-04", offered, key), [])
		self.assertEqual(chosen(None, offered, key), [])

	def test_the_module_names_no_frappe(self):
		self.assertNotIn("frappe", observed.__dict__)
