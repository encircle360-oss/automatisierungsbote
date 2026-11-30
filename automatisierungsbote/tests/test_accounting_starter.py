"""The starter rules of the accounting pack: data for the cases the pack posts that a manager loads into a company as drafts
in the mode Shadow. Every account comes from the Bank Posting Settings by its role; a rule whose settings are missing
is not built, and the setting is named. Each rule is valid against the registry of the packs, and on the facts of a
typical row exactly one of them matches, on known facts only."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.conditions import Truth
from automatisierungsbote.core.registry import build
from automatisierungsbote.core.rules import validate_rule
from automatisierungsbote.packs import PACKS
from automatisierungsbote.packs.accounting import plans
from automatisierungsbote.packs.accounting.actions import (
	account_posting,
	direct_debit_return,
	fee,
	interest,
	invoice_payment,
	liability_payment,
	transfer_leg,
)
from automatisierungsbote.packs.accounting.charges import ChargeKind, ChargeSettings, classify_charge
from automatisierungsbote.packs.accounting.liabilities import LiabilityPayee
from automatisierungsbote.packs.accounting.results import Code
from automatisierungsbote.packs.accounting.settings import BankPostingSettings, LiabilityAccount
from automatisierungsbote.packs.accounting.starter import (
	CASES,
	OPTIONAL,
	REMARKS,
	TITLES,
	WARNINGS,
	MissingSettings,
	key_suffix,
	starter_rules,
)
from automatisierungsbote.records.conditions import ConditionRow, to_conditions
from automatisierungsbote.records.rules import rule_from_fields
from automatisierungsbote.tests.accounting_data import (
	BANK_IBAN,
	CUSTOMER_IBAN,
	EMPLOYEE_IBAN,
	SAVINGS_IBAN,
	SERVICE_IBAN,
	SUPPLIER_IBAN,
	TAX_OFFICE_IBAN,
	row,
)
from automatisierungsbote.tests.test_accounting_plans import SETTINGS

INSURER_IBAN = "DE38123456780000000011"
FULL = replace(
	SETTINGS,
	purchase_invoice_pattern=r"INV-\d{4}-\d+",
	liability_accounts=(
		*SETTINGS.liability_accounts,
		LiabilityAccount("social_security", "Social security"),
	),
	payees=(*SETTINGS.payees, LiabilityPayee(("social_security",), (INSURER_IBAN,))),
)
REGISTRY = build(PACKS)
TRIGGER = "bank.transaction_submitted"


def compiled(rule):
	rows = [ConditionRow(item.group, item.fact, item.operator, item.value) for item in rule.conditions]
	conditions = to_conditions(rows, REGISTRY.fact_types(TRIGGER))
	fields = {
		"rule_key": rule.key,
		"version": 1,
		"trigger": rule.trigger,
		"action": rule.action,
		"parameters": json.dumps(rule.parameters),
		"checks": "\n".join(rule.checks),
	}
	return validate_rule(rule_from_fields(fields, conditions), REGISTRY)


def matching(rules, facts) -> list[tuple[str, frozenset]]:
	"""The cases whose rules match the facts, each with the facts it read that were unknown."""
	found = []
	for rule in rules:
		result = compiled(rule).evaluate(facts)
		if result.truth == Truth.TRUE:
			found.append((rule.case, result.unknown))
	return found


def withdrawal(**facts) -> dict:
	return {"direction": "withdrawal", "amount": Decimal("100.00"), "currency": "EUR", **facts}


def deposit(**facts) -> dict:
	return withdrawal(direction="deposit", **facts)


class StarterRulesTest(TestCase):
	def setUp(self):
		self.rules, self.missing = starter_rules(FULL, "ext")
		self.by_case = {rule.case: rule for rule in self.rules}

	def test_the_cases_the_pack_posts(self):
		self.assertEqual(
			CASES,
			(
				"transfer",
				"service_transfer",
				"service_transfer_bank",
				"sales_invoice",
				"purchase_invoice",
				"fee",
				"interest",
				"wage_tax",
				"social_security",
				"net_wages",
				"service_fees",
				"third_party_money",
				"direct_debit_return",
			),
		)
		self.assertEqual(tuple(OPTIONAL), ("third_party_money",))
		self.assertEqual([rule.case for rule in self.rules], [case for case in CASES if case not in OPTIONAL])
		self.assertEqual(self.missing, ())
		self.assertEqual(set(TITLES), set(CASES))
		self.assertEqual(set(REMARKS), set(CASES))

	def test_each_key_names_the_case_and_the_company(self):
		self.assertEqual(
			[rule.key for rule in self.rules], [f"bank.{case}.ext" for case in CASES if case not in OPTIONAL]
		)

	def test_each_rule_is_valid_against_the_registry_and_names_its_trigger_and_action(self):
		actions = {
			"transfer": transfer_leg.TRANSFER_LEG,
			"service_transfer": transfer_leg.TRANSFER_LEG,
			"service_transfer_bank": transfer_leg.TRANSFER_LEG,
			"sales_invoice": invoice_payment.INVOICE_PAYMENT,
			"purchase_invoice": invoice_payment.INVOICE_PAYMENT,
			"fee": fee.FEE,
			"interest": interest.INTEREST,
			"wage_tax": liability_payment.LIABILITY_PAYMENT,
			"social_security": liability_payment.LIABILITY_PAYMENT,
			"net_wages": liability_payment.LIABILITY_PAYMENT,
			"service_fees": account_posting.ACCOUNT_POSTING,
			"third_party_money": account_posting.ACCOUNT_POSTING,
			"direct_debit_return": direct_debit_return.DIRECT_DEBIT_RETURN,
		}
		rules, _missing = starter_rules(FULL, "ext", {"third_party_money": {"account": "Money of others"}})
		self.assertEqual([rule.case for rule in rules], list(CASES))
		for rule in rules:
			with self.subTest(case=rule.case):
				compiled(rule)
				self.assertEqual((rule.trigger, rule.action), (TRIGGER, actions[rule.case]))
				self.assertEqual(rule.checks, ())

	def test_the_rules_name_an_account_only_in_a_link_parameter_of_their_action(self):
		"""Accounts come from the settings by their role when the action builds its voucher, or are named in a
		parameter that the form shows as a link to the account and the site checks at save, release and execution."""
		accounts = {"Transit", "Bank charges", "Interest income", "Wage tax", "Net wages", "Social security"}
		for rule in self.rules:
			links = {
				item.key
				for item in REGISTRY.action(rule.action).parameters
				if item.document_type == "Account"
			}
			values = {item.value for item in rule.conditions} | {
				value for key, value in rule.parameters.items() if isinstance(value, str) and key not in links
			}
			with self.subTest(case=rule.case):
				self.assertEqual(accounts & values, set())
		self.assertEqual(self.by_case["service_fees"].parameters["account"], "Bank charges")

	def test_each_remark_template_has_only_placeholders_of_the_voucher(self):
		for rule in self.rules:
			with self.subTest(case=rule.case):
				template = rule.parameters["remark"]
				self.assertEqual(template, REMARKS[rule.case])
				self.assertIsNotNone(plans.remark(template, {}))
				self.assertIn("{bank_transaction}", template)
		self.assertIn("{invoice}", REMARKS["sales_invoice"])

	def test_every_parameter_of_a_rule_is_one_its_action_declares(self):
		for rule in self.rules:
			with self.subTest(case=rule.case):
				declared = {item.key for item in REGISTRY.action(rule.action).parameters}
				self.assertLessEqual(set(rule.parameters), declared)

	def test_the_parameters_are_exact_json(self):
		for rule in self.rules:
			with self.subTest(case=rule.case):
				self.assertNotIn(".", json.dumps(rule.parameters.get("max_amount", 0)))

	def test_a_typical_row_of_each_case_matches_exactly_its_rule_on_known_facts(self):
		rows = {
			"transfer": withdrawal(counterparty_iban=SAVINGS_IBAN, counterparty_is_own_account=True),
			"service_transfer": withdrawal(service_event_code="T0400", service_fee_row=False),
			"service_transfer_bank": deposit(
				counterparty_iban=SERVICE_IBAN, counterparty_is_own_account=False
			),
			"sales_invoice": deposit(
				description="payment re-2027-0042",
				counterparty_iban=CUSTOMER_IBAN,
				counterparty_is_own_account=False,
			),
			"purchase_invoice": withdrawal(
				description="invoice inv-2027-77",
				counterparty_iban=SUPPLIER_IBAN,
				counterparty_is_own_account=False,
			),
			"fee": withdrawal(description="kontoführungsentgelt 12/2026"),
			"interest": deposit(description="habenzinsen 4. quartal", counterparty_iban=BANK_IBAN),
			"wage_tax": withdrawal(
				description="lohnsteuer 12/2026",
				counterparty_iban=TAX_OFFICE_IBAN,
				counterparty_is_own_account=False,
			),
			"social_security": withdrawal(
				description="beitrag 12/2026",
				counterparty_iban=INSURER_IBAN,
				counterparty_is_own_account=False,
			),
			"net_wages": withdrawal(
				description="gehalt 12/2026",
				counterparty_iban=EMPLOYEE_IBAN,
				counterparty_is_own_account=False,
			),
			"service_fees": withdrawal(service_event_code="T0006-fee", service_fee_row=True),
			"direct_debit_return": withdrawal(
				description="SEPA-Lastschrift Retoure EREF+C-2027-0042 OAMT+44,63 COAM+3,00",
				transaction_type="Retoure",
				counterparty_iban=CUSTOMER_IBAN,
				counterparty_is_own_account=False,
			),
		}
		for case, facts in rows.items():
			with self.subTest(case=case):
				self.assertEqual(matching(self.rules, facts), [(case, frozenset())])

	def test_the_fees_of_the_payment_service_by_their_event_code(self):
		"""A fee row of the payment service carries a code that ends in -fee in its transaction type, whatever its
		text says; its cashback is posted to the fee expense account too."""
		for facts in (
			withdrawal(service_event_code="T1107-fee", service_fee_row=True, description="Refund"),
			deposit(service_event_code="T1107-fee", service_fee_row=True),
			deposit(service_event_code="T0801", service_fee_row=False),
		):
			with self.subTest(facts=facts):
				self.assertEqual(matching(self.rules, facts), [("service_fees", frozenset())])
		for facts in (
			withdrawal(service_event_code="T0801", service_fee_row=False),
			deposit(service_event_code="T0006", service_fee_row=False),
			withdrawal(service_fee_row=None, service_event_code=None, description="Payment"),
		):
			with self.subTest(facts=facts):
				self.assertNotIn("service_fees", [case for case, _unknown in matching(self.rules, facts)])
		rule = self.by_case["service_fees"]
		self.assertEqual(
			(rule.parameters["deposits"], rule.parameters["withdrawals"], rule.parameters["max_amount"]),
			(True, True, 100),
		)

	def test_a_returned_direct_debit_is_never_taken_for_a_fee_or_a_payment_alone(self):
		"""A return whose text names its fee matches the fee rule too, and the decision goes to a person."""
		for facts in (
			withdrawal(
				description="RUECKLASTSCHRIFT Entgelt 3,00 MREF+M-0042", counterparty_iban=CUSTOMER_IBAN
			),
			withdrawal(description="Rücklastschrift Gebühr", transaction_type="Retoure"),
		):
			with self.subTest(facts=facts):
				self.assertEqual(
					sorted(case for case, _unknown in matching(self.rules, facts)),
					["direct_debit_return", "fee"],
				)
		self.assertEqual(
			matching(self.rules, withdrawal(transaction_type="Retoure", description="SEPA EREF+X OAMT+1,00")),
			[("direct_debit_return", frozenset())],
		)
		self.assertEqual(matching(self.rules, deposit(transaction_type="Retoure", description="Retoure")), [])

	def test_a_row_of_no_case_matches_no_rule(self):
		self.assertEqual(
			matching(self.rules, deposit(description="refund", counterparty_iban=CUSTOMER_IBAN)), []
		)

	def test_the_phrases_of_a_fee_and_of_interest_are_those_the_action_reads(self):
		fee, interest = self.by_case["fee"], self.by_case["interest"]
		self.assertTrue(fee.parameters["accept_unknown_counterparty"])
		for phrase in fee.parameters["phrases"]:
			with self.subTest(phrase=phrase):
				result = classify_charge(
					row(amount=Decimal("-7.50"), text=f"{phrase} 12/2026"),
					ChargeSettings(
						account="giro",
						max_fee=Decimal(fee.parameters["max_amount"]),
						max_interest=Decimal(0),
						fee_phrases=tuple(fee.parameters["phrases"]),
						accept_unknown_counterparty=True,
					),
				)
				self.assertEqual(result.value.kind, ChargeKind.FEE)
				self.assertEqual(
					matching(self.rules, withdrawal(description=phrase.lower())), [("fee", frozenset())]
				)
		for phrase in interest.parameters["phrases"]:
			with self.subTest(phrase=phrase):
				self.assertEqual(
					matching(self.rules, deposit(description=phrase.lower())), [("interest", frozenset())]
				)
		self.assertFalse(set(fee.parameters["phrases"]) & set(interest.parameters["phrases"]))
		self.assertLessEqual(
			{*interest.parameters["phrases"], "Sollzinsen"}, set(fee.parameters["other_phrases"])
		)

	def test_the_periodic_closing_of_the_bank_is_a_fee(self):
		"""German banks book their fees, sometimes with debit interest, as the closing of the account."""
		fee = self.by_case["fee"]
		settings = ChargeSettings(
			account="giro",
			max_fee=Decimal(fee.parameters["max_amount"]),
			max_interest=Decimal(0),
			fee_phrases=tuple(fee.parameters["phrases"]),
			interest_phrases=tuple(fee.parameters["other_phrases"]),
			accept_unknown_counterparty=True,
		)
		for text in (
			"Abschluss per 31.12.2026",
			"Rechnungsabschluss 4. Quartal 2026",
			"Abschlussposten",
			"Kontoabschluss, siehe Anlage",
			"ABSCHLUSS",
			"Kontoführungsgebühren Januar",
			"Postenentgelte 12/2026",
		):
			with self.subTest(text=text):
				self.assertEqual(matching(self.rules, withdrawal(description=text)), [("fee", frozenset())])
				result = classify_charge(row(amount=Decimal("-12.35"), text=text), settings)
				self.assertEqual((result.certain, result.value.kind), (True, ChargeKind.FEE))
		for text in ("Abschlusszahlung Einkommensteuer 2025", "ABSCHLUSSRECHNUNG Projekt"):
			with self.subTest(text=text):
				self.assertEqual(matching(self.rules, withdrawal(description=text)), [])
		with_interest = classify_charge(
			row(amount=Decimal("-21.75"), text="Abschluss Entgelte Sollzinsen"), settings
		)
		self.assertEqual(with_interest.codes(), (Code.FEE_AND_INTEREST,))

	def test_the_fee_rule_reads_only_the_direction_and_the_text(self):
		"""Banks fill the transaction type with words of their own, and rows delivered before the transport fills its
		structured fields have no bank transaction code; the rule must not depend on either."""
		self.assertEqual({item.fact for item in self.by_case["fee"].conditions}, {"direction", "description"})
		self.assertEqual(self.by_case["fee"].parameters.get("codes", []), [])

	def test_the_conditions_come_from_the_settings(self):
		values = {rule.case: [item.value for item in rule.conditions] for rule in self.rules}
		self.assertEqual(values["service_transfer"], ["T0300\nT0400"])
		self.assertEqual(values["service_transfer_bank"], [SERVICE_IBAN])
		self.assertEqual(values["sales_invoice"], ["deposit", r"RE-\d{4}-\d{4}"])
		self.assertEqual(values["purchase_invoice"], ["withdrawal", r"INV-\d{4}-\d+"])
		self.assertEqual(values["wage_tax"], ["withdrawal", TAX_OFFICE_IBAN])
		self.assertEqual(values["social_security"], ["withdrawal", INSURER_IBAN])
		self.assertEqual(values["net_wages"], ["withdrawal", EMPLOYEE_IBAN])

	def test_the_ibans_of_several_payees_of_a_role(self):
		other = "DE11123456780000000012"
		settings = replace(
			FULL, payees=(*FULL.payees, LiabilityPayee(("net_wages",), (other, EMPLOYEE_IBAN)))
		)
		rules, _missing = starter_rules(settings, "ext")
		(wages,) = [rule for rule in rules if rule.case == "net_wages"]
		self.assertEqual(wages.conditions[1].value, f"{EMPLOYEE_IBAN}\n{other}")


class MissingSettingsTest(TestCase):
	def missing(self, settings) -> dict[str, tuple]:
		rules, missing = starter_rules(settings, "ext")
		self.assertEqual({rule.case for rule in rules} & {item.case for item in missing}, set())
		self.assertEqual(len(rules) + len(missing), len(CASES) - len(OPTIONAL))
		for item in missing:
			self.assertIsInstance(item, MissingSettings)
			self.assertEqual((item.key, item.title), (f"bank.{item.case}.ext", TITLES[item.case]))
		return {item.case: (item.fields, item.role) for item in missing}

	def test_empty_settings_name_what_each_rule_needs(self):
		self.assertEqual(
			self.missing(BankPostingSettings(company="Example Trading GmbH")),
			{
				"transfer": (("transit_account",), None),
				"service_transfer": (
					("transit_account", "service_bank_account", "service_event_codes"),
					None,
				),
				"service_transfer_bank": (
					("transit_account", "service_bank_account", "service_counterparty_ibans"),
					None,
				),
				"sales_invoice": (("sales_invoice_pattern",), None),
				"purchase_invoice": (("purchase_invoice_pattern",), None),
				"fee": (("fee_expense_account",), None),
				"interest": (("interest_income_account",), None),
				"wage_tax": (("liabilities",), "wage_tax"),
				"social_security": (("liabilities",), "social_security"),
				"net_wages": (("liabilities",), "net_wages"),
				"service_fees": (("fee_expense_account", "service_bank_account"), None),
			},
		)

	def test_a_liability_role_needs_its_account_and_a_payee_with_an_iban(self):
		no_payee = replace(
			FULL, payees=tuple(item for item in FULL.payees if "social_security" not in item.account_roles)
		)
		self.assertEqual(self.missing(no_payee), {"social_security": (("liabilities",), "social_security")})
		no_iban = replace(
			FULL, payees=(*no_payee.payees, LiabilityPayee(("social_security",), (), ("DE98ZZZ09999999999",)))
		)
		self.assertEqual(self.missing(no_iban), {"social_security": (("liabilities",), "social_security")})
		no_account = replace(
			FULL,
			liability_accounts=tuple(item for item in FULL.liability_accounts if item.role != "wage_tax"),
		)
		self.assertEqual(self.missing(no_account), {"wage_tax": (("liabilities",), "wage_tax")})

	def test_a_window_is_no_setting_the_rules_need(self):
		self.assertEqual(self.missing(replace(FULL, window_days=None, start_date=date(2027, 1, 1))), {})


class KeySuffixTest(TestCase):
	def test_the_abbreviation_of_the_company_as_a_plain_name(self):
		cases = {
			"EXT": "ext",
			"ex-T 2": "ex_t_2",
			"Ä&B": "b",
			"7EL": "c7el",
			"__": None,
			"": None,
			None: None,
			7: None,
		}
		for abbreviation, expected in cases.items():
			with self.subTest(abbreviation=abbreviation):
				self.assertEqual(key_suffix(abbreviation), expected)


class OptionalStarterRulesTest(TestCase):
	"""Money of others passed through the payment service: the rule is loaded only when the manager chooses it, with
	the account, because it posts every payment with its event codes there, a customer's too."""

	def test_an_optional_rule_is_built_only_when_chosen_with_the_values_it_asks_for(self):
		self.assertNotIn("third_party_money", [rule.case for rule in starter_rules(FULL, "ext")[0]])
		chosen = {"third_party_money": {"account": "Money of others", "max_amount": 5, "remark": "x"}}
		rules, missing = starter_rules(FULL, "ext", chosen)
		(rule,) = [rule for rule in rules if rule.case == "third_party_money"]
		self.assertEqual(missing, ())
		self.assertEqual(rule.key, "bank.third_party_money.ext")
		self.assertEqual(
			dict(rule.parameters),
			{
				"account": "Money of others",
				"deposits": True,
				"withdrawals": True,
				"max_amount": 1000,
				"remark": REMARKS["third_party_money"],
			},
		)
		compiled(rule)
		self.assertEqual(OPTIONAL["third_party_money"].asks, ("account",))
		self.assertIn("real customer", WARNINGS["third_party_money"])

	def test_it_matches_the_payments_received_and_refunded(self):
		rules, _missing = starter_rules(FULL, "ext", {"third_party_money": {"account": "Money of others"}})
		for facts in (
			deposit(service_event_code="T0006", service_fee_row=False),
			withdrawal(service_event_code="T1107", service_fee_row=False),
		):
			with self.subTest(facts=facts):
				self.assertEqual(matching(rules, facts), [("third_party_money", frozenset())])
		for facts in (
			withdrawal(service_event_code="T0006", service_fee_row=False),
			deposit(service_event_code="T1107", service_fee_row=False),
		):
			with self.subTest(facts=facts):
				self.assertEqual(matching(rules, facts), [])
		self.assertEqual(
			matching(rules, withdrawal(service_event_code="T0006-fee", service_fee_row=True)),
			[("service_fees", frozenset())],
		)

	def test_without_the_account_of_the_payment_service_it_is_named_with_the_setting(self):
		settings = replace(FULL, service_bank_account=None)
		rules, missing = starter_rules(settings, "ext", {"third_party_money": "not a mapping"})
		self.assertNotIn("third_party_money", [rule.case for rule in rules])
		self.assertIn(
			MissingSettings(
				"third_party_money",
				"bank.third_party_money.ext",
				TITLES["third_party_money"],
				("service_bank_account",),
			),
			missing,
		)

	def test_a_choice_that_is_no_mapping_gives_no_value(self):
		rules, _missing = starter_rules(FULL, "ext", {"third_party_money": "not a mapping"})
		(rule,) = [rule for rule in rules if rule.case == "third_party_money"]
		self.assertNotIn("account", rule.parameters)
