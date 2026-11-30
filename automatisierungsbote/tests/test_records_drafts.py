"""A rule made from a decision: a new draft of an Automation Rule of the decision's company, in the mode Shadow,
prefilled from the facts the decision stored with the conditions that identify its case, the action a posted voucher
suggests, and a key from the company's suffix; nothing that changes per document becomes a condition."""

from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.display import Formatter, Sentence, render
from automatisierungsbote.core.names import is_name, key_suffix, slug
from automatisierungsbote.core.registry import Fact, FactType, Identity, Trigger
from automatisierungsbote.records.drafts import MAX_SUGGESTED, draft_rule

IDENTITY = Identity(
	always=("direction",),
	first_of=("counterparty_iban", "creditor_id", "mandate_reference", "counterparty_name"),
	suggested=("description",),
	name_from=("counterparty_name",),
)
TRIGGER = Trigger(
	"bank.transaction_submitted", "Bank Transaction", "on_submit", lambda document: True, identity=IDENTITY
)
LABELS = {
	"direction": "Direction (deposit or withdrawal)",
	"counterparty_iban": "Counterparty IBAN",
	"creditor_id": "Creditor id",
	"mandate_reference": "Mandate reference",
	"counterparty_name": "Counterparty name",
	"description": "Description",
}
FACTS = tuple(Fact(key, FactType.TEXT, label) for key, label in LABELS.items())
STORED = {
	"bank_transaction": "ACC-BTN-0001",
	"direction": "deposit",
	"amount": Decimal("714.00"),
	"booking_date": date(2026, 11, 27),
	"counterparty_name": "Example Customer GmbH",
	"counterparty_iban": "DE33123456780000000004",
	"creditor_id": "DE98ZZZ09999999999",
	"description": "Invoice ANLP-10004-002 thank you",
	"reference": "ANLP-10004-002",
}


def draft(facts=STORED, **arguments):
	values = {
		"company": "Example Trading GmbH",
		"trigger": TRIGGER,
		"facts": facts,
		"facts_declared": FACTS,
		"action": None,
		"suffix": "ext",
		"taken": frozenset(),
	} | arguments
	return draft_rule(**values)


def said(sentences):
	return [render(sentence, Formatter()) for sentence in sentences]


class SlugTest(TestCase):
	def test_a_readable_part_of_a_key(self):
		cases = {
			"Example Customer GmbH": "example_customer_gmbh",
			"Müller & Söhne Straße": "mueller_soehne_strasse",
			"Café Crème": "cafe_creme",
			"1&1 Telecom": "n1_1_telecom",
			"  --  ": None,
			"": None,
			None: None,
			"A" * 80: "a" * 40,
			"word " * 20: "word_word_word_word_word_word_word_word",
		}
		for text, expected in cases.items():
			with self.subTest(text=text):
				self.assertEqual(slug(text), expected)
				if expected:
					self.assertTrue(is_name(expected))

	def test_the_suffix_of_a_company_is_the_starter_rules_own(self):
		self.assertEqual(key_suffix("ex-T 2"), "ex_t_2")
		self.assertIsNone(key_suffix("__"))


class DraftTest(TestCase):
	def test_a_draft_of_the_company_in_the_mode_shadow_without_a_title(self):
		fields = draft()["fields"]
		self.assertEqual(
			fields,
			{
				"company": "Example Trading GmbH",
				"rule_trigger": "bank.transaction_submitted",
				"mode": "Shadow",
				"rule_key": "bank.example_customer_gmbh.ext",
				"title": "",
				"action": "",
				"parameters": "",
			},
		)

	def test_the_conditions_test_the_direction_and_the_counterparty_iban(self):
		self.assertEqual(
			draft()["conditions"],
			[
				{"condition_group": 1, "fact": "direction", "operator": "equals", "value": "deposit"},
				{
					"condition_group": 1,
					"fact": "counterparty_iban",
					"operator": "equals",
					"value": "DE33123456780000000004",
				},
			],
		)

	def test_without_an_iban_the_creditor_id_then_the_mandate_reference_then_the_name(self):
		cases = (
			({"counterparty_iban": None}, ("creditor_id", "DE98ZZZ09999999999")),
			(
				{"counterparty_iban": " ", "creditor_id": None, "mandate_reference": "M-7"},
				("mandate_reference", "M-7"),
			),
			({"counterparty_iban": None, "creditor_id": ""}, ("counterparty_name", "Example Customer GmbH")),
		)
		for changes, expected in cases:
			with self.subTest(changes=changes):
				facts = {key: value for key, value in (STORED | changes).items() if value is not None}
				conditions = draft(facts)["conditions"]
				self.assertEqual([(row["fact"], row["value"]) for row in conditions][1:], [expected])

	def test_never_the_amount_the_date_or_a_reference_of_the_document(self):
		facts = draft()["conditions"]
		self.assertFalse(
			{"amount", "booking_date", "reference", "bank_transaction", "description"}
			& {row["fact"] for row in facts}
		)

	def test_the_text_is_only_a_suggestion_for_the_person(self):
		result = draft()
		self.assertNotIn("description", [row["fact"] for row in result["conditions"]])
		self.assertEqual(
			said(result["notes"]),
			[
				"Not a condition: Description reads “Invoice ANLP-10004-002 thank you”. Add a condition on it "
				"only if words of it identify every such case.",
				"No action is chosen: choose the action the rule takes, and its parameters.",
			],
		)
		long = draft(STORED | {"description": "word " * 40})["notes"][0]
		self.assertTrue(render(long, Formatter()).count("word") <= MAX_SUGGESTED // 4)

	def test_the_action_a_posted_voucher_suggests(self):
		result = draft(action="bank.fee")
		self.assertEqual(result["fields"]["action"], "bank.fee")
		self.assertEqual(len(result["notes"]), 1)

	def test_the_parameters_a_posted_voucher_suggests_are_written_as_the_form_writes_them(self):
		found = draft(
			action="bank.account_posting",
			parameters={
				"withdrawals": True,
				"deposits": False,
				"account": "Office costs",
				"max_amount": None,
			},
		)
		self.assertEqual(
			found["fields"]["parameters"], '{\n  "account": "Office costs",\n  "withdrawals": true\n}'
		)
		self.assertIn(
			"The parameters are taken from the voucher posted by hand: review them, and fill in what is empty.",
			said(found["notes"]),
		)

	def test_no_parameters_without_an_action_or_without_a_value(self):
		for arguments in (
			{"action": None, "parameters": {"account": "Office costs"}},
			{"action": "bank.fee", "parameters": {}},
			{"action": "bank.fee", "parameters": {"deposits": False}},
			{"action": "bank.fee"},
		):
			with self.subTest(arguments=arguments):
				found = draft(**arguments)
				self.assertEqual(found["fields"]["parameters"], "")
				self.assertNotIn(
					"The parameters are taken from the voucher posted by hand: review them, and fill in what is empty.",
					said(found["notes"]),
				)

	def test_a_boolean_fact_is_tested_as_yes_or_no_and_other_values_are_left_out(self):
		identity = Identity(always=("own", "stopped", "amount", "booking_date"))
		trigger = Trigger(
			"bank.booked", "Bank Transaction", "on_submit", lambda document: True, identity=identity
		)
		facts = {"own": True, "stopped": False, "amount": Decimal(1), "booking_date": date(2026, 1, 1)}
		self.assertEqual(
			[
				(row["fact"], row["value"])
				for row in draft(facts, trigger=trigger, facts_declared=())["conditions"]
			],
			[("own", "yes"), ("stopped", "no")],
		)

	def test_a_key_that_is_taken_gets_a_number(self):
		taken = frozenset({"bank.example_customer_gmbh.ext", "bank.example_customer_gmbh_2.ext"})
		self.assertEqual(draft(taken=taken)["fields"]["rule_key"], "bank.example_customer_gmbh_3.ext")

	def test_the_key_without_a_name_or_a_suffix(self):
		facts = {key: value for key, value in STORED.items() if key != "counterparty_name"}
		self.assertEqual(draft(facts, action="bank.fee")["fields"]["rule_key"], "bank.fee.ext")
		self.assertEqual(draft(facts)["fields"]["rule_key"], "bank.rule.ext")
		self.assertEqual(draft(suffix=None)["fields"]["rule_key"], "bank.example_customer_gmbh")
		self.assertEqual(draft(facts, action="Odd Action")["fields"]["rule_key"], "bank.rule.ext")

	def test_a_trigger_without_an_identity_starts_without_conditions(self):
		trigger = Trigger("bank.booked", "Bank Transaction", "on_submit", lambda document: True)
		result = draft(trigger=trigger)
		self.assertEqual((result["conditions"], result["fields"]["rule_key"]), ([], "bank.rule.ext"))
		self.assertEqual(
			said(result["notes"])[0], "No fact identifies the case: add the conditions that do yourself."
		)

	def test_a_fact_without_a_declared_label_is_named_by_its_key(self):
		notes = draft(facts_declared=())["notes"]
		self.assertIn("description reads", render(notes[0], Formatter()))
		self.assertIsInstance(notes[0], Sentence)

	def test_a_suggested_fact_that_is_not_known_is_not_named(self):
		facts = {key: value for key, value in STORED.items() if key != "description"}
		self.assertEqual(said(draft(facts)["notes"]), [NO_ACTION_TEXT])


NO_ACTION_TEXT = "No action is chosen: choose the action the rule takes, and its parameters."
