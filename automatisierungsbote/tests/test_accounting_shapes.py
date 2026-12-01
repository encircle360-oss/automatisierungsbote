"""The starter rules on a realistic mix of bank rows: the regression test of the starter rules.

The rows are invented in the shapes of a year of bank rows of a small company: direct debits with a counterparty
IBAN, transfers, transfers between its own accounts, the periodic closing of the bank without any counterparty,
records of a payment service on its own Bank Account and the bank rows of its transfers, card payments, a returned direct debit, deposits
that name an invoice, payroll and interest. None of them carries a bank transaction code, because rows delivered
before the transport fills its structured fields have none.

Each row goes through the engine of the core with every starter rule released in the mode Shadow and with the
actions, previews and checks of the accounting pack, the way a site evaluates it, only that the context a site
reads (the other rows, the open invoices and liabilities) is given here. The company has set no maximum amount for
automatic execution yet. For each row the test says which rule decides it and with which outcome, and that no row is
a candidate of a rule whose case it plainly is not."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.decision import Subject
from automatisierungsbote.core.evaluation import Case, ReleasedRule, evaluate_case
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.recheck import differs
from automatisierungsbote.core.registry import Action, FactProvider, Registry, Trigger
from automatisierungsbote.core.rules import RuleRef, rule_hash
from automatisierungsbote.packs.accounting import reading
from automatisierungsbote.packs.accounting.actions import ACTIONS, BUILDERS, DECLARED, PARAMETERS
from automatisierungsbote.packs.accounting.actions.invoice_payment import (
	PARTY_TYPES,
	with_counterparty_parties,
)
from automatisierungsbote.packs.accounting.actions.party_payment import PARTY_PAYMENT, with_counterparty
from automatisierungsbote.packs.accounting.checks import ACTION_CHECKS, CHECKS
from automatisierungsbote.packs.accounting.liabilities import LiabilityPayee
from automatisierungsbote.packs.accounting.normalise import normalise_iban
from automatisierungsbote.packs.accounting.plans import Context, SiteInvoice, SiteState
from automatisierungsbote.packs.accounting.records import InvoiceKind, KnownParty, OpenInvoice, OpenLiability
from automatisierungsbote.packs.accounting.settings import (
	AccountInfo,
	BankPostingSettings,
	LiabilityAccount,
	OwnBank,
	named_counterparties,
)
from automatisierungsbote.packs.accounting.starter import starter_rules
from automatisierungsbote.records.conditions import ConditionRow, to_conditions
from automatisierungsbote.records.rules import rule_from_fields
from automatisierungsbote.tests.accounting_data import (
	BANK_IBAN,
	COMPANY,
	CUSTOMER_IBAN,
	EMPLOYEE_IBAN,
	GIRO,
	GIRO_IBAN,
	SAVINGS,
	SAVINGS_IBAN,
	SERVICE,
	SERVICE_IBAN,
	SUPPLIER_IBAN,
	TAX_OFFICE_IBAN,
)

TRIGGER = "bank.transaction_submitted"
FALLBACK = {action.name: action.fallback for action in DECLARED}
DECLINES = {action.name: action.declines for action in DECLARED}
TELECOM_IBAN = "DE81123456780000000013"
LANDLORD_IBAN = "DE54123456780000000014"
INSURER_IBAN = "DE27123456780000000015"
PAY_SERVICE = replace(SERVICE, iban=None, account_number="S-1")
ACCOUNTS = (GIRO, SAVINGS, PAY_SERVICE)
ACCOUNT_TYPES = {
	"Giro account": "Bank",
	"Savings account": "Bank",
	"Payment service": "Bank",
	"Bank charges": "Expense Account",
}
LINKED_ACCOUNTS = {"Bank charges": AccountInfo(COMPANY, "Expense", "Expense Account", False, False)}
DAY = date(2027, 1, 11)

WITH_SERVICE = BankPostingSettings(
	company=COMPANY,
	start_date=date(2026, 1, 1),
	transit_account="Transit",
	window_days=5,
	max_automatic_amount=None,
	sales_invoice_pattern=r"RE-\d{4}-\d{4}",
	purchase_invoice_pattern=r"INV-\d{4}-\d+",
	fee_expense_account="Bank charges",
	interest_income_account="Interest income",
	own_banks=(("giro", OwnBank(("Example Bank",), (BANK_IBAN,))),),
	service_bank_account="service",
	service_event_codes=("T0300", "T0400"),
	service_counterparty_ibans=(SERVICE_IBAN,),
	liability_accounts=(
		LiabilityAccount("wage_tax", "Wage tax"),
		LiabilityAccount("social_security", "Social security"),
		LiabilityAccount("net_wages", "Net wages"),
	),
	payees=(
		LiabilityPayee(("wage_tax",), (TAX_OFFICE_IBAN,)),
		LiabilityPayee(("social_security",), (INSURER_IBAN,)),
		LiabilityPayee(("net_wages",), (EMPLOYEE_IBAN,), (), "Example Employee"),
	),
)
"""A company with a payment service and every starter rule."""
WITHOUT_SERVICE = replace(
	WITH_SERVICE,
	service_bank_account=None,
	service_event_codes=(),
	service_counterparty_ibans=(),
	purchase_invoice_pattern=None,
	liability_accounts=(),
	payees=(),
)
"""A company without a payment service, whose settings allow the transfer, invoice, fee and interest rules."""

INVOICES = (
	SiteInvoice(
		OpenInvoice(
			"re-2027-0042",
			InvoiceKind.SALES,
			COMPANY,
			"Example Customer",
			Decimal("119.00"),
			"EUR",
			(CUSTOMER_IBAN,),
			posting_date=date(2027, 1, 2),
		),
		"RE-2027-0042",
	),
	SiteInvoice(
		OpenInvoice(
			"inv-2027-77",
			InvoiceKind.PURCHASE,
			COMPANY,
			"Example Supplies",
			Decimal("238.00"),
			"EUR",
			(SUPPLIER_IBAN,),
			posting_date=date(2027, 1, 4),
		),
		"ACC-PINV-2027-00077",
	),
)
LIABILITIES = (OpenLiability("wage_tax", COMPANY, Decimal("812.40"), "2026-12"),)
MASTER_DATA = tuple(
	{
		"party_type": party_type,
		"party": party,
		"iban": iban,
		"is_company_account": 0,
		"disabled": 0,
		"company": None,
		"party_found": True,
		"party_disabled": 0,
		"party_internal": 0,
	}
	for party_type, party, iban in (
		("Supplier", "Example Supplies", SUPPLIER_IBAN),
		("Supplier", "Example Telecom", TELECOM_IBAN),
		("Customer", "Example Customer", CUSTOMER_IBAN),
	)
)
"""The Bank Accounts of the company's parties: two suppliers and a customer carry their IBANs."""
TAX_OFFICE_ACCOUNTS = {"wage_tax_account": "Wage tax", "vat_prepayment_account": "VAT prepayment"}
"""The accounts a manager chooses for the rule of the tax office before its release."""


def transaction(
	name: str, account: str = "giro", *, deposit: str = "0", withdrawal: str = "0", **fields
) -> dict:
	"""A submitted Bank Transaction as the site returns it, without any structured field of the transport."""
	values = {
		"name": name,
		"docstatus": 1,
		"date": DAY,
		"bank_account": account,
		"company": COMPANY,
		"currency": "EUR",
		"deposit": float(deposit),
		"withdrawal": float(withdrawal),
		"description": None,
		"reference_number": None,
		"transaction_type": None,
		"bank_party_name": None,
		"bank_party_iban": None,
		"bank_party_account_number": None,
	}
	return values | fields


ROWS = (
	transaction(
		"direct-debit",
		withdrawal="49.90",
		bank_party_name="Example Telecom",
		bank_party_iban=TELECOM_IBAN,
		description="Lastschrift Mobilfunk Januar Kundennummer 4711",
		transaction_type="Lastschrift",
	),
	transaction(
		"direct-debit-invoice",
		withdrawal="238.00",
		bank_party_name="Example Supplies",
		bank_party_iban=SUPPLIER_IBAN,
		description="Lastschrift INV-2027-77",
		transaction_type="Lastschrift",
	),
	transaction(
		"rent",
		withdrawal="1200.00",
		bank_party_name="Example Estates",
		bank_party_iban=LANDLORD_IBAN,
		description="Miete Januar 2027",
		transaction_type="Überweisung",
	),
	transaction(
		"to-savings", withdrawal="500.00", bank_party_iban=SAVINGS_IBAN, description="Umbuchung Rücklage"
	),
	transaction(
		"from-giro",
		"savings",
		deposit="500.00",
		bank_party_iban=GIRO_IBAN,
		description="Umbuchung Rücklage",
	),
	transaction(
		"closing", withdrawal="12.35", transaction_type="Abschluss", description="Abschluss per 31.12.2026"
	),
	transaction(
		"closing-quarter",
		withdrawal="18.90",
		transaction_type="Abschluss",
		description="Rechnungsabschluss 4. Quartal 2026",
	),
	transaction(
		"closing-with-interest",
		withdrawal="21.75",
		transaction_type="Abschluss",
		description="Rechnungsabschluss Entgelte 9,90 Sollzinsen 11,85",
	),
	transaction("account-fee", withdrawal="9.90", description="Kontoführungsentgelt Januar"),
	transaction(
		"service-transfer",
		"service",
		withdrawal="300.00",
		transaction_type="T0400",
		description="Transfer to the bank\nBank reference: BR-2027-77",
	),
	transaction(
		"service-transfer-bank",
		deposit="300.00",
		bank_party_name="Example Payment Service",
		bank_party_iban=SERVICE_IBAN,
		description="Auszahlung BR-2027-77",
	),
	transaction(
		"service-payment",
		"service",
		deposit="59.00",
		transaction_type="T0006",
		bank_party_name="Example Buyer",
		description="Payment received",
	),
	transaction("service-fee", "service", withdrawal="2.10", transaction_type="T0006-fee", description="Fee"),
	transaction(
		"invoice-deposit",
		deposit="119.00",
		bank_party_name="Example Customer",
		bank_party_iban=CUSTOMER_IBAN,
		description="Zahlung RE-2027-0042",
	),
	transaction(
		"deposit-without-invoice",
		deposit="80.00",
		bank_party_name="Example Customer",
		bank_party_iban=CUSTOMER_IBAN,
		description="Erstattung Kaution",
	),
	transaction(
		"card-payment",
		withdrawal="23.40",
		bank_party_name="Example Store",
		description="Kartenzahlung Example Store",
	),
	transaction("cash", withdrawal="200.00", description="Auszahlung Geldautomat"),
	transaction(
		"direct-debit-return",
		withdrawal="47.63",
		bank_party_name="Example Customer",
		bank_party_iban=CUSTOMER_IBAN,
		transaction_type="Retoure",
		description="RETOURE SEPA-LASTSCHRIFT EREF+C-2027-0042 MREF+M-0042 OAMT+44,63 COAM+3,00 SVWZ+Rueckgabe MD06",
	),
	transaction(
		"wage-tax",
		withdrawal="812.40",
		bank_party_name="Example Tax Office",
		bank_party_iban=TAX_OFFICE_IBAN,
		description="StNr 000/000/00000 Lohnsteuer 12/2026 812,40",
	),
	transaction("interest", deposit="0.42", description="Habenzinsen 2026"),
)
NAMES = tuple(values["name"] for values in ROWS)
BY_NAME = {values["name"]: values for values in ROWS}


def provider(settings: BankPostingSettings):
	def provide(document: dict) -> dict:
		return reading.facts(
			document,
			service_account=settings.service_bank_account,
			own_ibans=[account.iban for account in ACCOUNTS if account.iban],
			stopped_ibans=settings.stopped_ibans,
			party_accounts=MASTER_DATA,
			named=named_counterparties(settings),
		)

	return provide


def builder(settings: BankPostingSettings, name: str):
	"""The build of an action on the context a site reads: the row, the other rows within the window, the open
	invoices and liabilities."""

	def build(facts, parameters):
		values = BY_NAME[facts["bank_transaction"]]
		row = reading.bank_row(values, service_account=settings.service_bank_account)
		others = tuple(
			reading.bank_row(item, service_account=settings.service_bank_account)
			for item in ROWS
			if item["name"] != values["name"] and item["bank_account"] != values["bank_account"]
		)
		amount = Decimal(str(values["deposit"] or values["withdrawal"]))
		identifier = reading.counterparty_identifier(values)
		parties = (
			tuple(KnownParty(*party) for party in reading.counted_parties(identifier, MASTER_DATA, COMPANY))
			if identifier
			else ()
		)
		context = Context(
			row,
			SiteState(True, COMPANY, True, amount, 0),
			settings,
			ACCOUNTS,
			candidates=others,
			invoices=INVOICES,
			liabilities=LIABILITIES,
			account_types=ACCOUNT_TYPES,
			root_types={"Wage tax": "Liability"},
			parties=parties,
			linked_accounts=LINKED_ACCOUNTS,
		)
		iban = normalise_iban(row.counterparty_iban)
		parties = {
			(PARTY_TYPES[InvoiceKind(item.record.kind)], item.record.party)
			for item in INVOICES
			if iban is not None and iban in {normalise_iban(known) for known in item.record.party_ibans}
		}
		preview = BUILDERS[name](context, parameters)
		if name == PARTY_PAYMENT:
			return with_counterparty(preview, facts)
		return with_counterparty_parties(preview, parties)

	return build


def registry(settings: BankPostingSettings) -> Registry:
	"""The declarations of the accounting pack with its facts read from the values of a row and its actions built
	from the context of the fixture instead of the site."""
	found = Registry()
	found.declare(
		Trigger(TRIGGER, "Bank Transaction", "on_submit", lambda document: True, date_field="date"), pack="t"
	)
	found.declare(FactProvider("bank.transaction", (TRIGGER,), reading.FACTS, provider(settings)), pack="t")
	for name in ACTIONS:
		found.declare(
			Action(
				name,
				builder(settings, name),
				lambda preview: None,
				lambda reference, reason: None,
				parameters=PARAMETERS[name],
				fallback=FALLBACK[name],
				declines=DECLINES[name],
			),
			pack="t",
		)
	for check in (*CHECKS, *ACTION_CHECKS):
		found.declare(check, pack="t")
	return found


def released(settings: BankPostingSettings, fact_types) -> tuple[ReleasedRule, ...]:
	"""The deterministic starter rules, released in the mode Shadow; the rules with a model step are tested apart
	(`test_accounting_choice_starter.py`)."""
	rules, _missing = starter_rules(settings, "ext")
	found = []
	for rule in rules:
		if rule.model_step is not None:
			continue
		if rule.case == "tax_office":
			rule = replace(rule, parameters={**rule.parameters, **TAX_OFFICE_ACCOUNTS})
		rows = [ConditionRow(item.group, item.fact, item.operator, item.value) for item in rule.conditions]
		fields = {
			"rule_key": rule.key,
			"version": 1,
			"trigger": rule.trigger,
			"action": rule.action,
			"parameters": json.dumps(rule.parameters),
			"checks": "\n".join(rule.checks),
		}
		core = rule_from_fields(fields, to_conditions(rows, fact_types))
		found.append(ReleasedRule(RuleRef(rule.key, 1, rule_hash(core)), Mode.SHADOW, core))
	return tuple(found)


def decide(
	settings: BankPostingSettings, names=NAMES
) -> dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]]:
	"""Per row: the outcome, the cases of the rules the decision rests on, and its reason codes."""
	found_registry = registry(settings)
	rules = released(settings, found_registry.fact_types(TRIGGER))
	(trigger,) = found_registry.triggers_of("Bank Transaction")
	found = {}
	for name in names:
		case = Case(
			Subject("Bank Transaction", name),
			1,
			(trigger,),
			BY_NAME[name],
			automatic_allowed=False,
			company=COMPANY,
		)
		decision = evaluate_case(case, found_registry, rules).decision
		cases = tuple(ref.key.split(".")[1] for ref in decision.rules)
		found[name] = (str(decision.outcome), cases, tuple(reason.code for reason in decision.reasons))
	return found


CERTAIN, PROPOSAL, NONE = "certain", "proposal", "none"
EXPECTED_WITH_SERVICE = {
	"direct-debit": (PROPOSAL, ("supplier_payment",)),
	"direct-debit-invoice": (CERTAIN, ("supplier_payment",)),
	"rent": (NONE, ()),
	"to-savings": (CERTAIN, ("transfer",)),
	"from-giro": (CERTAIN, ("transfer",)),
	"closing": (CERTAIN, ("fee",)),
	"closing-quarter": (CERTAIN, ("fee",)),
	"closing-with-interest": (PROPOSAL, ("fee",)),
	"account-fee": (CERTAIN, ("fee",)),
	"service-transfer": (CERTAIN, ("service_transfer",)),
	"service-transfer-bank": (CERTAIN, ("service_transfer_bank",)),
	"service-payment": (NONE, ()),
	"service-fee": (CERTAIN, ("service_fees",)),
	"invoice-deposit": (CERTAIN, ("customer_payment",)),
	"deposit-without-invoice": (PROPOSAL, ("customer_payment",)),
	"card-payment": (NONE, ()),
	"cash": (NONE, ()),
	"direct-debit-return": (PROPOSAL, ("direct_debit_return",)),
	"wage-tax": (CERTAIN, ("tax_office",)),
	"interest": (CERTAIN, ("interest",)),
}
"""Per row of the company with a payment service: the outcome in the mode Shadow and the rule that decides it."""
EXPECTED_WITHOUT_SERVICE = EXPECTED_WITH_SERVICE | {
	"service-transfer": (NONE, ()),
	"service-transfer-bank": (NONE, ()),
	"service-fee": (NONE, ()),
	"wage-tax": (NONE, ()),
}
"""The same rows in a company whose settings name no payment service, no pattern of purchase invoice numbers and no
payroll: the supplier's direct debit still pays its invoice, named by its whole number."""


class StarterRulesOnRealisticRowsTest(TestCase):
	def test_each_row_is_decided_by_the_rule_of_its_case(self):
		for settings, expected in (
			(WITH_SERVICE, EXPECTED_WITH_SERVICE),
			(WITHOUT_SERVICE, EXPECTED_WITHOUT_SERVICE),
		):
			decided = decide(settings)
			self.assertEqual(set(decided), set(expected))
			for name, (outcome, cases, _codes) in decided.items():
				with self.subTest(company=settings.service_bank_account, row=name):
					self.assertEqual((outcome, cases), expected[name])

	def test_no_row_is_a_candidate_of_a_rule_whose_case_it_is_not(self):
		for settings in (WITH_SERVICE, WITHOUT_SERVICE):
			for name, (outcome, cases, _codes) in decide(settings).items():
				with self.subTest(company=settings.service_bank_account, row=name):
					self.assertNotEqual(outcome, "candidate", cases)

	def test_a_row_that_no_rule_decides_names_the_rules_that_could_not_be_evaluated(self):
		"""Net wages are not among them: a text without the word of a salary tells that the row is none. The proposal
		from history, which has no earlier rows here, declined and says so after them."""
		decided = decide(WITH_SERVICE, ("card-payment", "closing", "rent"))
		declined = ("fallback_declined", "history_no_counterparty")
		self.assertEqual(
			decided["card-payment"][2],
			("no_rule_matches", *("rule_not_evaluated",) * 7, *declined),
		)
		self.assertNotIn("rule_not_evaluated", decided["closing"][2])
		self.assertEqual(decided["rent"][2], ("no_rule_matches", *declined))

	def test_a_shadow_decision_without_a_cap_says_that_a_person_would_confirm(self):
		decided = decide(WITH_SERVICE, ("account-fee", "interest", "closing-with-interest"))
		self.assertEqual(decided["account-fee"][2], ("shadow", "confirmation_needed"))
		self.assertEqual(decided["interest"][2], ("shadow", "confirmation_needed", "confirmation_needed"))
		self.assertEqual(set(decided["closing-with-interest"][2]), {"check_failed"})


class RecheckTest(TestCase):
	"""The sweep evaluates open decisions again, those with the outcome none included, and records only a change in
	substance: a second evaluation of the same row, whatever the order of the rules, is no change."""

	def test_a_second_evaluation_of_the_same_facts_is_no_change(self):
		found_registry = registry(WITH_SERVICE)
		rules = released(WITH_SERVICE, found_registry.fact_types(TRIGGER))
		(trigger,) = found_registry.triggers_of("Bank Transaction")
		for name in NAMES:
			with self.subTest(row=name):
				first, second = (
					evaluate_case(
						Case(
							Subject("Bank Transaction", name),
							generation,
							(trigger,),
							BY_NAME[name],
							False,
							company=COMPANY,
						),
						found_registry,
						ordered,
					).decision
					for generation, ordered in ((1, rules), (2, tuple(reversed(rules))))
				)
				self.assertIs(differs(first.canonical_json(), second), False)
