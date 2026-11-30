"""Choosing the value of a condition from the rows, on an ERPNext site: the values of an observed fact on the latest
submitted Bank Transactions of the rule's company, each with its rows, directions, latest date and counterparty's name;
an IBAN masked and behind a key that only the server reads back, a code in full. Only a person who may write the
company's rules and read its Bank Transactions is answered, and a refusal says nothing of the company."""

import json

import frappe
from frappe.utils import add_days, getdate, today

from automatisierungsbote import rules, site_registry
from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import PACKS
from automatisierungsbote.tests.test_accounting_site import (
	CLERK,
	COMPANY,
	GIRO,
	MANAGER_OF_ALL,
	MANAGER_OF_COMPANY,
	MANAGER_OF_OTHER,
	MANAGER_ONLY,
	MANAGER_ROLE,
	OTHER_COMPANY,
	SAVINGS,
	SERVICE,
	AccountingSiteTestCase,
	acting_as,
	make_user,
	other_company,
	restrict,
	transaction,
)

TRIGGER = "bank.transaction_submitted"
SEEN_IBAN = "DE02123456780000000014"
TYPED_IBAN = "DE72123456780000000015"
DRAFT_IBAN = "DE45123456780000000016"
LATEST = getdate(add_days(today(), -3))


class ObservedRowsTest(AccountingSiteTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		other_company()
		for user in (MANAGER_OF_OTHER, MANAGER_OF_COMPANY, MANAGER_OF_ALL):
			make_user(user, [MANAGER_ROLE, "Accounts User"])
		make_user(MANAGER_ONLY, [MANAGER_ROLE])
		restrict(MANAGER_OF_OTHER, OTHER_COMPANY)
		restrict(MANAGER_OF_COMPANY, COMPANY)
		day = add_days(LATEST, -20)
		transaction(
			GIRO, day, withdrawal=40, bank_party_iban=SEEN_IBAN, bank_party_name="Example Office Supplies"
		)
		transaction(SAVINGS, LATEST, deposit=5, bank_party_iban=SEEN_IBAN, bank_party_name="EXAMPLE OFFICE")
		transaction(
			GIRO,
			add_days(day, 1),
			withdrawal=9,
			bank_party_iban=SEEN_IBAN,
			bank_party_name="Example Office Supplies",
		)
		transaction(GIRO, LATEST, withdrawal=9, bank_party_iban=DRAFT_IBAN, submit=False)
		transaction(SERVICE, day, deposit=12, transaction_type="X9931")
		transaction(SERVICE, LATEST, withdrawal=3, transaction_type="X9931")

	def setUp(self):
		super().setUp()
		accounting = site_registry.using(build(PACKS))
		accounting.__enter__()
		self.addCleanup(accounting.__exit__, None, None, None)

	def offered(self, fact, operator="is one of", value=None, company=COMPANY):
		return rules.observed_values(TRIGGER, fact, company, operator, value)

	def test_the_form_learns_which_facts_are_observed_and_which_are_masked(self):
		facts = {item["value"]: item for item in rules.rule_options(TRIGGER)["facts"]}
		self.assertEqual(
			{
				key: facts[key].get("observed")
				for key in ("counterparty_iban", "service_event_code", "amount")
			},
			{"counterparty_iban": "masked", "service_event_code": "plain", "amount": None},
		)

	def test_an_iban_is_offered_masked_with_what_the_rows_show_of_it(self):
		answer = self.offered("counterparty_iban", value=TYPED_IBAN)
		offered = {item["shown"]: item for item in answer["values"]}
		self.assertEqual(
			{
				name: offered["DE02…0014"][name]
				for name in ("rows", "latest", "name", "kinds", "seen", "chosen")
			},
			{
				"rows": 3,
				"latest": str(LATEST),
				"name": "Example Office Supplies",
				"kinds": ["Deposit", "Withdrawal"],
				"seen": True,
				"chosen": False,
			},
		)
		self.assertEqual(
			{name: offered["DE72…0015"][name] for name in ("rows", "seen", "chosen")},
			{"rows": 0, "seen": False, "chosen": True},
		)
		self.assertNotIn("DE45…0016", offered)
		self.assertEqual(
			(answer["masked"], answer["limited"], answer["rows"]), (True, False, rules.OBSERVED_ROWS)
		)
		for iban in (SEEN_IBAN, TYPED_IBAN, SEEN_IBAN[4:], DRAFT_IBAN):
			self.assertNotIn(iban, json.dumps(answer))

	def test_the_chosen_keys_are_written_in_full_by_the_server(self):
		offered = self.offered("counterparty_iban", value=TYPED_IBAN)["values"]
		keys = {item["shown"]: item["key"] for item in offered}
		both = json.dumps([keys["DE02…0014"], keys["DE72…0015"]])
		self.assertEqual(
			rules.apply_observed(TRIGGER, "counterparty_iban", COMPANY, "is one of", both, TYPED_IBAN),
			{"value": f"{TYPED_IBAN}\n{SEEN_IBAN}"},
		)
		one = json.dumps([keys["DE02…0014"]])
		self.assertEqual(
			rules.apply_observed(TRIGGER, "counterparty_iban", COMPANY, "equals", one, TYPED_IBAN),
			{"value": SEEN_IBAN},
		)
		with acting_as(MANAGER_OF_ALL), self.assertRaises(frappe.ValidationError):
			rules.apply_observed(TRIGGER, "counterparty_iban", COMPANY, "equals", one, None)
		with self.assertRaises(frappe.ValidationError):
			rules.apply_observed(TRIGGER, "counterparty_iban", COMPANY, "equals", both, TYPED_IBAN)

	def test_an_event_code_is_offered_in_full(self):
		offered = {item["shown"]: item for item in self.offered("service_event_code", "equals")["values"]}
		self.assertEqual(
			(offered["X9931"]["rows"], offered["X9931"]["kinds"]), (2, ["Deposit", "Withdrawal"])
		)
		self.assertEqual(
			rules.apply_observed(
				TRIGGER, "service_event_code", COMPANY, "equals", json.dumps([offered["X9931"]["key"]])
			),
			{"value": "X9931"},
		)

	def test_a_fact_that_is_not_observed_or_a_comparison_without_such_values_is_refused(self):
		for fact, operator in (
			("amount", "equals"),
			("no_such_fact", "equals"),
			("counterparty_iban", "between"),
		):
			with self.subTest(fact=fact, operator=operator), self.assertRaises(frappe.ValidationError):
				self.offered(fact, operator)
		with self.assertRaises(frappe.ValidationError):
			rules.observed_values("no.such_trigger", "counterparty_iban", COMPANY, "equals")

	def test_only_a_person_who_may_write_the_company_s_rules_and_read_its_rows_is_answered(self):
		for user in (MANAGER_OF_COMPANY, MANAGER_OF_ALL):
			with self.subTest(user=user), acting_as(user):
				self.assertTrue(self.offered("counterparty_iban")["values"])
		for user in (MANAGER_OF_OTHER, MANAGER_ONLY, CLERK):
			with self.subTest(user=user), acting_as(user):
				with self.assertRaises(frappe.PermissionError) as raised:
					self.offered("counterparty_iban")
				self.assertNotIn(SEEN_IBAN[-4:], str(raised.exception))
				with self.assertRaises(frappe.PermissionError):
					rules.apply_observed(TRIGGER, "counterparty_iban", COMPANY, "equals", "[]")
		with acting_as(MANAGER_OF_ALL):
			for company in (None, "", "No such company"):
				with self.subTest(company=company), self.assertRaises(frappe.PermissionError):
					self.offered("counterparty_iban", company=company)
