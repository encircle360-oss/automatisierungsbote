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
from automatisierungsbote.core.lifecycle import RuleState
from automatisierungsbote.core.registry import RESERVED_PARAMETERS, build
from automatisierungsbote.core.rules import condition_fact_types, rule_hash, validate_rule
from automatisierungsbote.packs import PACKS
from automatisierungsbote.packs.accounting import plans, reading, starter
from automatisierungsbote.packs.accounting.actions import (
	DECLARED,
	account_posting,
	direct_debit_return,
	fee,
	interest,
	invoice_payment,
	liability_payment,
	party_payment,
	tax_payment,
	transfer_leg,
)
from automatisierungsbote.packs.accounting.charges import ChargeKind, ChargeSettings, classify_charge
from automatisierungsbote.packs.accounting.liabilities import LiabilityPayee
from automatisierungsbote.packs.accounting.reading import reads_as_return
from automatisierungsbote.packs.accounting.results import Code
from automatisierungsbote.packs.accounting.settings import (
	BankPostingSettings,
	LiabilityAccount,
	named_counterparties,
)
from automatisierungsbote.packs.accounting.starter import (
	CASES,
	OPTIONAL,
	REMARKS,
	TITLES,
	WARNINGS,
	KnownVersion,
	MissingSettings,
	Standing,
	Superseded,
	key_suffix,
	model_fields,
	open_draft,
	standing,
	starter_hashes,
	starter_rules,
	superseded,
)
from automatisierungsbote.records.conditions import ConditionRow, to_conditions
from automatisierungsbote.records.rules import model_step_of, rule_from_fields
from automatisierungsbote.tests.accounting_data import (
	BANK_IBAN,
	COMPANY,
	CUSTOMER_IBAN,
	EMPLOYEE_IBAN,
	GIRO_IBAN,
	SAVINGS_IBAN,
	SERVICE_IBAN,
	STRANGER_IBAN,
	SUPPLIER_IBAN,
	TAX_OFFICE_IBAN,
	row,
)
from automatisierungsbote.tests.test_accounting_plans import SETTINGS
from automatisierungsbote.tests.test_accounting_reading import transaction

INSURER_IBAN = "DE38123456780000000011"
CREDITOR_ID = "DE98ZZZ09999999999"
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
	return validate_rule(as_loaded(rule), REGISTRY)


def as_loaded(rule):
	"""The core's rule of a starter rule as the site reads it once loaded."""
	rows = [ConditionRow(item.group, item.fact, item.operator, item.value) for item in rule.conditions]
	fields = {
		"rule_key": rule.key,
		"version": 1,
		"trigger": rule.trigger,
		"action": rule.action,
		"parameters": json.dumps(rule.parameters),
		"checks": "\n".join(rule.checks),
		**model_fields(rule),
	}
	step = model_step_of(fields)
	conditions = to_conditions(rows, condition_fact_types(REGISTRY, rule.trigger, step))
	return rule_from_fields(fields, conditions)


FALLBACKS = frozenset(action.name for action in DECLARED if action.fallback)
"""The actions that only ever take a row no other rule takes; the engine decides that, so `matching` leaves their rules
out and `HistoryStarterRuleTest` tests the one starter rule of such an action."""


def matching(rules, facts) -> list[tuple[str, frozenset]]:
	"""The cases whose rules match the facts, each with the facts it read that were unknown; the rules of a fallback
	are left out."""
	found = []
	for rule in rules:
		if rule.action in FALLBACKS:
			continue
		result = compiled(rule).evaluate(facts)
		if result.truth == Truth.TRUE:
			found.append((rule.case, result.unknown))
	return found


OF_SUPPLIER = {
	"counterparty_party": "Example Supplies",
	"counterparty_party_type": "Supplier",
	"counterparty_party_count": Decimal(1),
	"counterparty_known_as": "other",
}
OF_CUSTOMER = {
	"counterparty_party": "Example Customer",
	"counterparty_party_type": "Customer",
	"counterparty_party_count": Decimal(1),
	"counterparty_known_as": "other",
}
OF_NOBODY = {
	"counterparty_party": None,
	"counterparty_party_type": None,
	"counterparty_party_count": Decimal(0),
	"counterparty_known_as": "other",
}
"""The party facts of a row whose counterparty's account belongs to one supplier, one customer, or no party, and
which the company knows as another counterparty than its own accounts, its payment service or a payee of its
liabilities; a row read on a site with settings has that fact whenever it has the party facts."""


def withdrawal(**facts) -> dict:
	"""A row's facts; whether it reads as a returned direct debit follows from its text as the pack reads it."""
	read = reads_as_return(facts.get("transaction_type"), facts.get("description"))
	known = {} if read is None else {"direct_debit_return": read}
	return {"direction": "withdrawal", "amount": Decimal("100.00"), "currency": "EUR", **known, **facts}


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
				"supplier_payment",
				"customer_payment",
				"shared_supplier_payment",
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
				"tax_office",
				"history",
				"choice_confirms",
				"choice_number",
				"choice_internal",
				"choice_open",
			),
		)
		self.assertEqual(tuple(OPTIONAL), ("third_party_money",))
		self.assertEqual(
			[rule.case for rule in self.rules],
			[case for case in CASES if case not in OPTIONAL and case != "wage_tax"],
		)
		self.assertEqual(self.missing, ())
		self.assertEqual(set(TITLES), set(CASES))
		self.assertEqual(set(REMARKS), set(CASES))

	def test_each_key_names_the_case_and_the_company(self):
		self.assertEqual(
			[rule.key for rule in self.rules],
			[f"bank.{case}.ext" for case in CASES if case not in OPTIONAL and case != "wage_tax"],
		)

	def test_each_rule_is_valid_against_the_registry_and_names_its_trigger_and_action(self):
		actions = {
			"transfer": transfer_leg.TRANSFER_LEG,
			"service_transfer": transfer_leg.TRANSFER_LEG,
			"service_transfer_bank": transfer_leg.TRANSFER_LEG,
			"supplier_payment": party_payment.PARTY_PAYMENT,
			"customer_payment": party_payment.PARTY_PAYMENT,
			"shared_supplier_payment": party_payment.PARTY_PAYMENT,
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
			"tax_office": tax_payment.TAX_PAYMENT,
			"history": "bank.history_proposal",
			"choice_confirms": "bank.candidate_choice",
			"choice_number": "bank.candidate_choice",
			"choice_internal": "bank.candidate_choice",
			"choice_open": "bank.candidate_choice",
		}
		rules, _missing = starter_rules(FULL, "ext", {"third_party_money": {"account": "Money of others"}})
		self.assertEqual([rule.case for rule in rules], [case for case in CASES if case != "wage_tax"])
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
				self.assertLessEqual(set(rule.parameters), declared | RESERVED_PARAMETERS)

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
			"supplier_payment": withdrawal(
				description="invoice inv-2027-77",
				counterparty_iban=SUPPLIER_IBAN,
				counterparty_is_own_account=False,
				**OF_SUPPLIER,
			),
			"customer_payment": deposit(
				description="SEPA direct debit MREF+CUST-0001",
				counterparty_iban=CUSTOMER_IBAN,
				counterparty_is_own_account=False,
				**OF_CUSTOMER,
			),
			"shared_supplier_payment": withdrawal(
				description="order 302-1234567",
				counterparty_iban=SUPPLIER_IBAN,
				counterparty_is_own_account=False,
				counterparty_known_as="other",
				counterparty_party=None,
				counterparty_party_type="Supplier",
				counterparty_party_count=Decimal(3),
			),
			"sales_invoice": deposit(
				description="payment re-2027-0042",
				counterparty_iban=CUSTOMER_IBAN,
				counterparty_is_own_account=False,
				**OF_NOBODY,
			),
			"purchase_invoice": withdrawal(
				description="invoice inv-2027-77",
				counterparty_iban=SUPPLIER_IBAN,
				counterparty_is_own_account=False,
				**OF_NOBODY,
			),
			"fee": withdrawal(description="kontoführungsentgelt 12/2026"),
			"interest": deposit(description="habenzinsen 4. quartal", counterparty_iban=BANK_IBAN),
			"tax_office": withdrawal(
				description="lohnsteuer dez.26 412,50 umsatzsteuer nov.26 1.190,00",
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

	def test_a_returned_direct_debit_is_never_taken_for_a_fee(self):
		"""A return whose text names its fee is the return rule's alone: the fee rule takes no row the pack reads as a
		return."""
		for facts in (
			withdrawal(
				description="RUECKLASTSCHRIFT Entgelt 3,00 MREF+M-0042", counterparty_iban=CUSTOMER_IBAN
			),
			withdrawal(description="Rücklastschrift Gebühr", transaction_type="Retoure"),
			withdrawal(description="Entgelt 3,00 EUR", transaction_type="Retoure Lastschrift"),
		):
			with self.subTest(facts=facts):
				self.assertEqual(
					sorted(case for case, _unknown in matching(self.rules, facts)), ["direct_debit_return"]
				)
		self.assertEqual(
			matching(self.rules, withdrawal(description="Kontoführungsentgelt 12/2026")),
			[("fee", frozenset())],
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
		self.assertEqual(
			matching(
				self.rules, withdrawal(description="refund", counterparty_iban=CUSTOMER_IBAN, **OF_CUSTOMER)
			),
			[],
		)

	def test_a_payer_of_the_master_data_is_no_case_of_the_payment_of_an_invoice(self):
		"""A row whose counterparty's account belongs to a party is paid to that party; the payment of an invoice
		takes only rows whose account belongs to nobody, so that no row matches two rules."""
		named = withdrawal(description="invoice inv-2027-77", counterparty_iban=SUPPLIER_IBAN)
		self.assertEqual(matching(self.rules, named | OF_SUPPLIER), [("supplier_payment", frozenset())])
		self.assertEqual(matching(self.rules, named | OF_NOBODY), [("purchase_invoice", frozenset())])
		refund = deposit(description="credit note", counterparty_iban=SUPPLIER_IBAN, **OF_SUPPLIER)
		self.assertEqual(matching(self.rules, refund), [("supplier_payment", frozenset())])

	def test_a_shared_account_is_never_the_case_of_one_party(self):
		shared = withdrawal(
			description="order 302-1234567",
			counterparty_known_as="other",
			counterparty_party=None,
			counterparty_party_type="Supplier",
			counterparty_party_count=Decimal(2),
		)
		self.assertEqual(matching(self.rules, shared), [("shared_supplier_payment", frozenset())])
		self.assertEqual(matching(self.rules, shared | {"counterparty_party_type": None}), [])

	def test_the_payments_to_a_party_need_no_setting_and_bound_the_dates_of_the_invoices(self):
		empty = BankPostingSettings(company="Example Trading GmbH")
		rules, _missing = starter_rules(empty, "ext")
		by_case = {rule.case: rule for rule in rules}
		self.assertEqual(
			by_case["supplier_payment"].parameters,
			{"max_days_invoice_after_payment": 31, "remark": REMARKS["supplier_payment"]},
		)
		self.assertEqual(
			by_case["customer_payment"].parameters,
			{
				"max_days_invoice_after_payment": 31,
				"period_phrases": [
					"current month",
					"this month",
					"laufender Monat",
					"lfd. Monat",
					"aktueller Monat",
					"aktuellen Monat",
					"aktueller Kalendermonat",
					"aktuellen Kalendermonat",
					"laufenden Monat",
					"laufender Kalendermonat",
					"laufenden Kalendermonat",
				],
				"last_month_phrases": [
					"letzten Monat",
					"letzten Kalendermonat",
					"letzter Monat",
					"letzter Kalendermonat",
					"vergangenen Monat",
					"vergangenen Kalendermonat",
					"vergangener Monat",
					"vergangener Kalendermonat",
					"Vormonat",
					"last month",
					"previous month",
				],
				"remark": REMARKS["customer_payment"],
			},
		)
		self.assertEqual(
			by_case["shared_supplier_payment"].parameters,
			{"max_days_payment_after_invoice": 31, "remark": REMARKS["shared_supplier_payment"]},
		)

	def test_a_customer_payment_loaded_without_the_phrases_of_the_last_month_is_named_with_a_newer_starter_version(
		self,
	):
		types = REGISTRY.fact_types(TRIGGER)
		rule = self.by_case["customer_payment"]
		earlier = replace(
			rule,
			parameters={key: value for key, value in rule.parameters.items() if key != "last_month_phrases"},
		)
		now = starter_hashes(rule, types, (REMARKS["customer_payment"],))
		self.assertEqual(standing(now, (KnownVersion(1, rule_hash(as_loaded(earlier))),)), Standing.NEWER)
		self.assertEqual(standing(now, (KnownVersion(1, rule_hash(as_loaded(rule))),)), Standing.UNCHANGED)

	def test_a_customer_payment_loaded_with_the_earlier_phrases_is_named_with_a_newer_starter_version(self):
		types = REGISTRY.fact_types(TRIGGER)
		rule = self.by_case["customer_payment"]
		earlier = replace(
			rule,
			parameters={
				**rule.parameters,
				"period_phrases": [
					"current month",
					"this month",
					"laufender Monat",
					"lfd. Monat",
					"aktueller Monat",
				],
			},
		)
		now = starter_hashes(rule, types, (REMARKS["customer_payment"],))
		self.assertEqual(standing(now, (KnownVersion(1, rule_hash(as_loaded(earlier))),)), Standing.NEWER)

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
		self.assertEqual(
			{item.fact for item in self.by_case["fee"].conditions},
			{"direction", "description", "direct_debit_return"},
		)
		self.assertEqual(self.by_case["fee"].parameters.get("codes", []), [])

	def test_the_conditions_come_from_the_settings(self):
		values = {rule.case: [item.value for item in rule.conditions] for rule in self.rules}
		self.assertEqual(values["service_transfer"], ["T0300\nT0400"])
		self.assertEqual(values["service_transfer_bank"], [SERVICE_IBAN])
		self.assertEqual(values["sales_invoice"], ["deposit", "", r"RE-\d{4}-\d{4}"])
		self.assertEqual(values["purchase_invoice"], ["withdrawal", "", r"INV-\d{4}-\d+"])
		self.assertEqual(
			[(item.fact, item.operator) for item in self.by_case["purchase_invoice"].conditions],
			[
				("direction", "equals"),
				("counterparty_party", "is not set"),
				("description", "matches pattern"),
			],
		)
		self.assertEqual(values["tax_office"], [TAX_OFFICE_IBAN])
		self.assertEqual(values["social_security"], ["withdrawal", INSURER_IBAN])
		self.assertEqual(values["net_wages"], ["withdrawal", EMPLOYEE_IBAN, "gehalt|lohn"])

	def test_the_ibans_of_several_payees_of_a_role(self):
		other = "DE11123456780000000012"
		settings = replace(
			FULL, payees=(*FULL.payees, LiabilityPayee(("net_wages",), (other, EMPLOYEE_IBAN)))
		)
		rules, _missing = starter_rules(settings, "ext")
		(wages,) = [rule for rule in rules if rule.case == "net_wages"]
		self.assertEqual(wages.conditions[1].value, f"{EMPLOYEE_IBAN}\n{other}")

	def test_the_rule_of_the_tax_office_takes_payments_and_refunds_and_names_no_account(self):
		rule = self.by_case["tax_office"]
		self.assertEqual({item.fact for item in rule.conditions}, {"counterparty_iban"})
		self.assertEqual(set(rule.parameters), {"remark"})
		refund = deposit(description="umsatzsteuer 26 75,00", counterparty_iban=TAX_OFFICE_IBAN)
		self.assertEqual(matching(self.rules, refund), [("tax_office", frozenset())])


class HistoryStarterRuleTest(TestCase):
	"""The starter rule of proposals from history needs no setting and takes any row that names its counterparty by
	an IBAN, an account number or a name; the engine lets it take part only where no other rule matches."""

	def setUp(self):
		rules, _missing = starter_rules(BankPostingSettings(company=COMPANY), "ext")
		(self.rule,) = [rule for rule in rules if rule.case == "history"]

	def test_its_action_parameters_and_conditions(self):
		self.assertEqual(self.rule.action, "bank.history_proposal")
		self.assertEqual(
			dict(self.rule.parameters),
			{"min_history": 2, "window": 5, "max_age_days": 400, "remark": REMARKS["history"]},
		)
		self.assertEqual(
			[(item.group, item.fact, item.operator) for item in self.rule.conditions],
			[
				(1, "direction", "is set"),
				(1, "counterparty_iban", "is set"),
				(2, "direction", "is set"),
				(2, "counterparty_account_number", "is set"),
				(3, "direction", "is set"),
				(3, "counterparty_name", "is set"),
			],
		)

	def test_a_row_that_names_its_counterparty(self):
		rule = compiled(self.rule)
		for facts in (
			withdrawal(counterparty_iban=SUPPLIER_IBAN),
			deposit(counterparty_account_number="MERCHANT@EXAMPLE.COM"),
			withdrawal(counterparty_name="example supplies"),
		):
			with self.subTest(facts=facts):
				self.assertEqual(rule.evaluate(facts).truth, Truth.TRUE)
		self.assertEqual(rule.evaluate(withdrawal(description="cash")).truth, Truth.UNKNOWN)
		self.assertFalse(rule.evaluate(withdrawal(description="cash")).supported)


class PartiesOfOtherRulesTest(TestCase):
	"""The counterparties that rules of their own take, also when the master data record them as a party with a Bank
	Account: the general rules of the parties leave the company's own accounts, its payment service and the payees of
	its liabilities, by IBAN or creditor id, to those rules, as the settings name them at the time of the row. Each
	row is read from its fields, the Bank Accounts of the master data and the settings, as a site reads it."""

	SUPPLIER = "Example Supplies"
	PARTY_RULES = ("supplier_payment", "customer_payment", "shared_supplier_payment")

	def setUp(self):
		self.settings = replace(
			FULL,
			payees=(
				*FULL.payees,
				LiabilityPayee(("social_security",), (), (CREDITOR_ID,)),
			),
		)
		self.rules, _missing = starter_rules(self.settings, "ext")

	def account_of(self, iban: str, party: str = SUPPLIER, party_type: str = "Supplier") -> dict:
		return {
			"name": f"{party} {iban[-4:]}",
			"party_type": party_type,
			"party": party,
			"iban": iban,
			"bank_account_no": None,
			"is_company_account": 0,
			"disabled": 0,
			"company": None,
			"party_found": True,
			"party_disabled": 0,
			"party_internal": 0,
			"party_companies": (),
		}

	def read(self, accounts=(), settings=None, **fields) -> dict:
		settings = settings or self.settings
		return reading.facts(
			transaction(company=COMPANY, **fields),
			service_account=None,
			own_ibans={GIRO_IBAN, SAVINGS_IBAN},
			stopped_ibans=settings.stopped_ibans,
			party_accounts=list(accounts),
			named=named_counterparties(settings),
		)

	def cases(self, facts) -> list[str]:
		return sorted(case for case, _unknown in matching(self.rules, facts))

	def test_each_rule_of_a_party_leaves_what_the_company_knows_to_the_rules_of_their_own(self):
		for case in self.PARTY_RULES:
			rule = next(rule for rule in self.rules if rule.case == case)
			groups = {item.group for item in rule.conditions}
			with self.subTest(case=case):
				self.assertEqual(
					[
						(item.group, item.operator, item.value)
						for item in rule.conditions
						if item.fact == "counterparty_known_as"
					],
					[
						(group, "is not one of", "own_account\npayment_service\nliability_payee")
						for group in sorted(groups)
					],
				)
				compiled(rule)

	def test_the_tax_office_recorded_as_a_supplier(self):
		accounts = [self.account_of(TAX_OFFICE_IBAN, "Example Tax Office")]
		debit = self.read(
			accounts,
			bank_party_iban=TAX_OFFICE_IBAN,
			description="Lohnsteuer Dez.26 412,50 Umsatzsteuer Nov.26 1.190,00",
		)
		self.assertEqual(debit["counterparty_party"], "Example Tax Office")
		self.assertEqual(self.cases(debit), ["tax_office"])
		refund = self.read(
			accounts,
			bank_party_iban=TAX_OFFICE_IBAN,
			deposit=119.0,
			withdrawal=0.0,
			description="Erstattung Umsatzsteuer Nov.26 119,00",
		)
		self.assertEqual(self.cases(refund), ["tax_office"])

	def test_the_social_security_fund_recorded_as_a_supplier(self):
		facts = self.read(
			[self.account_of(INSURER_IBAN, "Example Fund")],
			bank_party_iban=INSURER_IBAN,
			description="Beitrag 12/2026",
		)
		self.assertEqual(facts["counterparty_party_type"], "Supplier")
		self.assertEqual(self.cases(facts), ["social_security"])

	def test_the_fund_collecting_from_an_account_of_a_supplier_by_its_creditor_id(self):
		facts = self.read(
			[self.account_of(STRANGER_IBAN)],
			bank_party_iban=STRANGER_IBAN,
			description=f"Beitrag 12/2026 CRED+{CREDITOR_ID}",
		)
		self.assertEqual(facts["counterparty_known_as"], "liability_payee")
		self.assertEqual(self.cases(facts), ["social_security"])

	def test_the_payment_service_and_an_own_account_recorded_as_parties(self):
		payout = self.read(
			[self.account_of(SERVICE_IBAN, "Example Service", "Customer")],
			bank_party_iban=SERVICE_IBAN,
			deposit=250.0,
			withdrawal=0.0,
			description="Transfer",
		)
		self.assertEqual(self.cases(payout), ["service_transfer_bank"])
		own = self.read(
			[self.account_of(SAVINGS_IBAN)], bank_party_iban=SAVINGS_IBAN, description="Umbuchung"
		)
		self.assertEqual(self.cases(own), ["transfer"])

	def test_a_change_of_the_settings_applies_to_the_next_row_without_a_new_rule_version(self):
		accounts = [self.account_of(INSURER_IBAN, "Example Fund")]
		before = replace(self.settings, payees=FULL.payees[:1])
		facts = self.read(accounts, settings=before, bank_party_iban=INSURER_IBAN, description="Beitrag")
		self.assertIn("supplier_payment", self.cases(facts))
		facts = self.read(accounts, bank_party_iban=INSURER_IBAN, description="Beitrag")
		self.assertEqual(self.cases(facts), ["social_security"])

	def test_a_supplier_and_a_customer_are_still_paid_by_their_rules(self):
		paid = self.read(
			[self.account_of(SUPPLIER_IBAN)], bank_party_iban=SUPPLIER_IBAN, description="Invoice INV-2027-77"
		)
		self.assertEqual(self.cases(paid), ["supplier_payment"])
		received = self.read(
			[self.account_of(CUSTOMER_IBAN, "Example Customer", "Customer")],
			bank_party_iban=CUSTOMER_IBAN,
			deposit=119.0,
			withdrawal=0.0,
			description="Payment",
		)
		self.assertEqual(self.cases(received), ["customer_payment"])
		merchant = self.read(
			[
				{
					**self.account_of("", "Example Merchant"),
					"iban": None,
					"bank_account_no": "merchant@example.com",
				}
			],
			bank_party_iban=None,
			bank_party_account_number="merchant@example.com",
			description="Order 1234",
		)
		self.assertEqual(self.cases(merchant), ["supplier_payment"])

	def test_a_returned_direct_debit_from_an_account_of_a_supplier_stays_with_a_person(self):
		facts = self.read(
			[self.account_of(SUPPLIER_IBAN)],
			bank_party_iban=SUPPLIER_IBAN,
			transaction_type="Retoure",
			description="SEPA-Lastschrift Retoure EREF+L-2027-0042 OAMT+44,63 COAM+3,00",
		)
		self.assertEqual(self.cases(facts), ["direct_debit_return", "supplier_payment"])

	def test_without_settings_a_rule_of_a_party_is_never_true(self):
		facts = reading.facts(
			transaction(company=COMPANY, bank_party_iban=SUPPLIER_IBAN),
			service_account=None,
			own_ibans=set(),
			stopped_ibans=None,
			party_accounts=[self.account_of(SUPPLIER_IBAN)],
		)
		rule = next(rule for rule in self.rules if rule.case == "supplier_payment")
		evaluation = compiled(rule).evaluate(facts)
		self.assertEqual(
			(evaluation.truth, evaluation.unknown), (Truth.UNKNOWN, frozenset({"counterparty_known_as"}))
		)


class SupersededTest(TestCase):
	def test_the_tax_office_takes_over_the_wage_tax(self):
		self.assertEqual(
			superseded(FULL, "ext"),
			(
				Superseded(
					"wage_tax",
					"bank.wage_tax.ext",
					TITLES["wage_tax"],
					"bank.tax_office.ext",
					TITLES["tax_office"],
				),
			),
		)
		rules, missing = starter_rules(FULL, "ext")
		self.assertNotIn("wage_tax", {rule.case for rule in rules} | {item.case for item in missing})

	def test_nothing_is_taken_over_where_the_tax_office_is_not_loaded(self):
		no_wage_tax = replace(
			FULL,
			liability_accounts=tuple(item for item in FULL.liability_accounts if item.role != "wage_tax"),
		)
		self.assertEqual(superseded(no_wage_tax, "ext"), ())


class WagesAndSocialSecurityTest(TestCase):
	"""Net wages need the word of a salary in the text, so that a reimbursement to the same person is never taken for
	it; both rules propose a payout that differs from the posted liability against the nearest one; social security
	is also known by the creditor id of its fund, which collects from changing accounts."""

	def setUp(self):
		settings = replace(
			FULL,
			payees=(
				*FULL.payees,
				LiabilityPayee(("social_security",), (), (CREDITOR_ID, "DE11ZZZ00000000001")),
			),
		)
		self.rules, _missing = starter_rules(settings, "ext")
		self.by_case = {rule.case: rule for rule in self.rules}

	def test_the_parameters(self):
		self.assertEqual(liability_payment.WAGE_MARKER, "gehalt|lohn")
		parameters = {case: dict(self.by_case[case].parameters) for case in ("social_security", "net_wages")}
		self.assertEqual(starter.BUILDERS["wage_tax"](FULL).parameters or {}, {})
		self.assertEqual(
			parameters["social_security"],
			{
				"propose_nearest": True,
				"creditor_id_from_description": True,
				"remark": REMARKS["social_security"],
			},
		)
		self.assertEqual(parameters["net_wages"], {"propose_nearest": True, "remark": REMARKS["net_wages"]})

	def test_the_conditions_of_social_security(self):
		self.assertEqual(
			[
				(item.group, item.fact, item.operator, item.value)
				for item in self.by_case["social_security"].conditions
			],
			[
				(1, "direction", "equals", "withdrawal"),
				(1, "counterparty_iban", "is one of", INSURER_IBAN),
				(2, "direction", "equals", "withdrawal"),
				(2, "creditor_id", "is one of", f"{CREDITOR_ID}\nDE11ZZZ00000000001"),
			],
		)
		compiled(self.by_case["social_security"])

	def test_a_salary_matches_net_wages(self):
		for text in ("Gehalt 11/2026", "GEHALT NOVEMBER", "Lohn/Gehalt 2026-11", "Nettolohn"):
			with self.subTest(text=text):
				facts = withdrawal(
					description=text, counterparty_iban=EMPLOYEE_IBAN, counterparty_is_own_account=False
				)
				self.assertEqual(matching(self.rules, facts), [("net_wages", frozenset())])

	def test_a_reimbursement_to_the_same_person_is_no_salary(self):
		for text in ("Erstattung Auslagen 11/2026", "Reisekosten Oktober", "Kostenerstattung"):
			with self.subTest(text=text):
				facts = withdrawal(
					description=text, counterparty_iban=EMPLOYEE_IBAN, counterparty_is_own_account=False
				)
				self.assertEqual(matching(self.rules, facts), [])
		without_text = withdrawal(counterparty_iban=EMPLOYEE_IBAN, counterparty_is_own_account=False)
		self.assertEqual(matching(self.rules, without_text), [])
		evaluation = compiled(self.by_case["net_wages"]).evaluate(without_text)
		self.assertEqual((evaluation.truth, evaluation.unknown), (Truth.UNKNOWN, frozenset({"description"})))

	def test_social_security_from_another_account_by_its_creditor_id(self):
		facts = withdrawal(
			description="Beitrag 11/2026",
			counterparty_iban=STRANGER_IBAN,
			counterparty_is_own_account=False,
			creditor_id=CREDITOR_ID,
		)
		self.assertEqual(matching(self.rules, facts), [("social_security", frozenset())])
		unknown_id = withdrawal(
			description="Beitrag 11/2026", counterparty_iban=STRANGER_IBAN, counterparty_is_own_account=False
		)
		self.assertEqual(matching(self.rules, unknown_id), [])

	def test_without_creditor_ids_social_security_tests_the_iban_alone(self):
		rules, _missing = starter_rules(FULL, "ext")
		(social,) = [rule for rule in rules if rule.case == "social_security"]
		self.assertEqual({item.group for item in social.conditions}, {1})

	def test_a_rule_loaded_in_the_earlier_form_is_named_with_a_newer_starter_version(self):
		types = REGISTRY.fact_types(TRIGGER)
		earlier = {
			"net_wages": replace(
				self.by_case["net_wages"],
				conditions=tuple(
					item for item in self.by_case["net_wages"].conditions if item.fact != "description"
				),
				parameters={"remark": REMARKS["net_wages"]},
			),
			"social_security": replace(
				self.by_case["social_security"],
				conditions=tuple(
					item for item in self.by_case["social_security"].conditions if item.group == 1
				),
				parameters={"remark": REMARKS["social_security"]},
			),
		}
		for case, loaded_before in earlier.items():
			with self.subTest(case=case):
				now = starter_hashes(self.by_case[case], types, (REMARKS[case],))
				before = (KnownVersion(1, rule_hash(as_loaded(loaded_before))),)
				self.assertEqual(standing(now, before), Standing.NEWER)
				self.assertEqual(
					standing(now, (KnownVersion(1, rule_hash(as_loaded(self.by_case[case]))),)),
					Standing.UNCHANGED,
				)


class FeeNotOnReturnsTest(TestCase):
	def test_a_fee_rule_loaded_before_it_left_returns_alone_has_a_newer_starter_version(self):
		rules, _missing = starter_rules(FULL, "ext")
		fee = next(rule for rule in rules if rule.case == "fee")
		earlier = replace(
			fee, conditions=tuple(item for item in fee.conditions if item.fact != "direct_debit_return")
		)
		now = starter_hashes(fee, REGISTRY.fact_types(TRIGGER), (REMARKS["fee"],))
		self.assertEqual(standing(now, (KnownVersion(1, rule_hash(as_loaded(earlier))),)), Standing.NEWER)
		self.assertEqual(
			[
				(item.fact, item.operator, item.value)
				for item in fee.conditions
				if item.fact == "direct_debit_return"
			],
			[("direct_debit_return", "equals", "no")],
		)


class MissingSettingsTest(TestCase):
	def missing(self, settings) -> dict[str, tuple]:
		rules, missing = starter_rules(settings, "ext")
		self.assertEqual({rule.case for rule in rules} & {item.case for item in missing}, set())
		self.assertEqual(
			len(rules) + len(missing) + len(superseded(settings, "ext")), len(CASES) - len(OPTIONAL)
		)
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
				"tax_office": (("liabilities",), None),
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
		self.assertEqual(
			self.missing(no_account),
			{"wage_tax": (("liabilities",), "wage_tax"), "tax_office": (("liabilities",), None)},
		)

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


class StandingTest(TestCase):
	"""Whether a company has a starter rule as the pack ships it now, by content and not by name."""

	def setUp(self):
		rules, _missing = starter_rules(FULL, "ext")
		self.fee = next(rule for rule in rules if rule.case == "fee")
		self.types = REGISTRY.fact_types(TRIGGER)

	def hashes(self, *remarks: str) -> frozenset[str]:
		return starter_hashes(self.fee, self.types, remarks or (REMARKS["fee"],))

	def test_the_hash_is_that_of_the_rule_as_it_is_loaded_whatever_the_order_of_its_parameters(self):
		loaded = rule_hash(as_loaded(self.fee))
		self.assertEqual(self.hashes(), {loaded})
		turned = replace(self.fee, parameters=dict(reversed(list(self.fee.parameters.items()))))
		self.assertEqual(starter_hashes(turned, self.types, (REMARKS["fee"],)), {loaded})

	def test_one_hash_for_each_wording_of_the_remark(self):
		german = "Bankgebühr, Banktransaktion {bank_transaction}"
		found = self.hashes(REMARKS["fee"], german, german)
		self.assertEqual(len(found), 2)
		worded = replace(self.fee, parameters={**self.fee.parameters, "remark": german})
		self.assertIn(rule_hash(as_loaded(worded)), found)

	def test_a_rule_whose_conditions_do_not_compile_has_no_hash(self):
		broken = replace(self.fee, conditions=(replace(self.fee.conditions[0], fact="no_such_fact"),))
		self.assertEqual(starter_hashes(broken, self.types, (REMARKS["fee"],)), frozenset())
		unnamed = replace(self.fee, key="not a key")
		self.assertEqual(starter_hashes(unnamed, self.types, (REMARKS["fee"],)), frozenset())

	def test_a_key_without_a_version_is_new(self):
		self.assertEqual(standing(self.hashes(), ()), Standing.NEW)

	def test_a_key_with_a_version_of_the_same_content_is_unchanged(self):
		(current,) = self.hashes()
		versions = (KnownVersion(1, "other"), KnownVersion(2, current, state=RuleState.RETIRED))
		self.assertEqual(standing(self.hashes(), versions), Standing.UNCHANGED)

	def test_a_key_whose_versions_all_differ_has_a_newer_starter_version(self):
		versions = (KnownVersion(1, "other"), KnownVersion(2, None))
		self.assertEqual(standing(self.hashes(), versions), Standing.NEWER)
		self.assertEqual(standing(frozenset(), (KnownVersion(1, None),)), Standing.NEWER)

	def test_the_open_draft_of_a_key(self):
		self.assertIsNone(open_draft(()))
		self.assertIsNone(
			open_draft(
				(
					KnownVersion(1, "a", state=RuleState.RELEASED),
					KnownVersion(2, "b", state=RuleState.RETIRED),
				)
			)
		)
		self.assertEqual(
			open_draft(
				(KnownVersion(1, "a", state=RuleState.RELEASED), KnownVersion(2, "b", state=RuleState.DRAFT))
			),
			2,
		)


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


class RemarkTest(TestCase):
	def test_the_remark_of_a_voucher_names_the_row_and_the_app_but_no_key_of_a_rule(self):
		"""A bookkeeper reads the remark in the books; the voucher links the decision, which names the rule."""
		from automatisierungsbote.packs.accounting import plans

		for remark in (*starter.REMARKS.values(), plans.DEFAULT_REMARK):
			with self.subTest(remark=remark):
				self.assertNotIn("{rule_key}", remark)
				self.assertNotIn("{rule_version}", remark)
				self.assertIn("{bank_transaction}", remark)
				self.assertIn("Automatisierungsbote", remark)
