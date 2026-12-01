"""Values a form offers from the documents a trigger evaluates ("Choose from the rows"): a fact declared observed, a
fact provider that can observe it, and what the browser receives of the values seen. Every value is listed in full;
the values the browser sends back name only values that were offered."""

from datetime import date
from unittest import TestCase

from automatisierungsbote.core import observed
from automatisierungsbote.core.observed import (
	MAX_CHOICES,
	Seen,
	choices,
	chosen,
)
from automatisierungsbote.core.registry import Fact, FactProvider, FactType, InvalidEntry

IBAN = "DE60123456780000000003"
OTHER_IBAN = "DE33123456780000000004"
TYPED_IBAN = "DE65123456780000000010"


def provide(document):
	return {}


def observe(company, fact, limit):
	return []


class DeclarationTest(TestCase):
	def test_a_fact_is_not_observed_unless_declared(self):
		self.assertFalse(Fact("amount", FactType.NUMBER, "Amount").observed)
		self.assertTrue(Fact("counterparty_iban", FactType.CODE, "Counterparty IBAN", observed=True).observed)
		self.assertTrue(Fact("name", FactType.TEXT, "Name", observed=True).observed)

	def test_a_fact_has_no_flag_for_how_its_values_are_shown(self):
		self.assertFalse(hasattr(Fact("fact", FactType.CODE, "Fact", observed=True), "plain"))
		with self.assertRaises(TypeError):
			Fact("fact", FactType.CODE, "Fact", observed=True, plain=True)  # type: ignore[call-arg]

	def test_only_a_text_or_code_without_choices_or_document_type_is_observed(self):
		for fact_type in (FactType.NUMBER, FactType.DATE, FactType.BOOLEAN):
			with self.subTest(fact_type=fact_type), self.assertRaises(InvalidEntry):
				Fact("fact", fact_type, "Fact", observed=True)
		with self.assertRaises(InvalidEntry):
			Fact("fact", FactType.CODE, "Fact", choices=(("a", "A"),), observed=True)
		with self.assertRaises(InvalidEntry):
			Fact("fact", FactType.TEXT, "Fact", document_type="Company", observed=True)

	def test_observed_is_true_or_false(self):
		for value in (1, "yes", None):
			with self.subTest(value=value), self.assertRaises(InvalidEntry):
				Fact("fact", FactType.CODE, "Fact", observed=value)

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


class ChoicesTest(TestCase):
	SEEN = (
		Seen(OTHER_IBAN, 2, date(2027, 1, 9), "Example Supplies Ltd", ("Withdrawal",)),
		Seen(IBAN, 7, date(2027, 1, 3), None, ("Deposit", "Withdrawal")),
		Seen("DE22123456780000000008", 2, date(2027, 1, 12)),
		Seen("DE49123456780000000007", 2, None),
	)

	def test_the_values_seen_most_rows_first_then_the_latest_each_in_full(self):
		found, limited = choices(self.SEEN, [])
		self.assertFalse(limited)
		self.assertEqual(
			[(item["value"], item["rows"], item["latest"]) for item in found],
			[
				(IBAN, 7, "2027-01-03"),
				("DE22123456780000000008", 2, "2027-01-12"),
				(OTHER_IBAN, 2, "2027-01-09"),
				("DE49123456780000000007", 2, ""),
			],
		)
		self.assertEqual(
			found[2],
			{
				"value": OTHER_IBAN,
				"rows": 2,
				"latest": "2027-01-09",
				"name": "Example Supplies Ltd",
				"kinds": ["Withdrawal"],
				"seen": True,
				"chosen": False,
			},
		)
		self.assertEqual(found[0]["name"], "")

	def test_a_value_is_listed_with_nothing_hidden_or_hashed(self):
		found, _limited = choices(self.SEEN, [])
		for item in found:
			self.assertEqual(set(item), {"value", "rows", "latest", "name", "kinds", "seen", "chosen"})

	def test_the_values_of_the_condition_are_chosen_and_listed_when_the_rows_lack_them(self):
		found, _limited = choices(self.SEEN, [IBAN.lower(), f" {TYPED_IBAN} "])
		self.assertEqual([item["chosen"] for item in found], [True, False, False, False, True])
		self.assertEqual(
			{name: found[-1][name] for name in ("value", "rows", "seen", "chosen")},
			{"value": TYPED_IBAN, "rows": 0, "seen": False, "chosen": True},
		)

	def test_at_most_the_limit_of_values_is_listed_and_the_condition_s_values_stay(self):
		seen = [Seen(f"C{number:04d}", 1000 - number) for number in range(MAX_CHOICES + 5)]
		found, limited = choices(seen, ["c0502", "C0600"])
		self.assertTrue(limited)
		self.assertEqual(len(found), MAX_CHOICES + 2)
		self.assertEqual(
			[(item["value"], item["rows"], item["seen"], item["chosen"]) for item in found[-2:]],
			[("C0502", 498, True, True), ("C0600", 0, False, True)],
		)
		self.assertEqual(choices(seen[:3], [], limit=2)[1], True)

	def test_the_values_sent_name_only_values_that_were_offered(self):
		offered = [IBAN, OTHER_IBAN, IBAN, f" {TYPED_IBAN} "]
		self.assertEqual(
			chosen([OTHER_IBAN, IBAN, "DE99123456780000000099", 5, None, TYPED_IBAN], offered),
			[IBAN, OTHER_IBAN, TYPED_IBAN],
		)
		self.assertEqual(chosen(OTHER_IBAN, offered), [])
		self.assertEqual(chosen(None, offered), [])

	def test_the_module_names_no_frappe(self):
		self.assertNotIn("frappe", observed.__dict__)
