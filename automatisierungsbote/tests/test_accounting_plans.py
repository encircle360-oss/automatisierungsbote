"""The previews of the actions of the accounting pack: the decision with its reasons, the voucher with every account
resolved by the settings, and the guards on the row, from a context gathered on a site."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.packs.accounting.actions import ACTIONS, BUILDERS
from automatisierungsbote.packs.accounting.actions import PARAMETERS as PLAN_PARAMETERS
from automatisierungsbote.packs.accounting.actions.fee import build_fee
from automatisierungsbote.packs.accounting.actions.interest import build_interest
from automatisierungsbote.packs.accounting.actions.invoice_payment import build_invoice_payment
from automatisierungsbote.packs.accounting.actions.liability_payment import build_liability_payment
from automatisierungsbote.packs.accounting.actions.transfer_leg import build_transfer_leg
from automatisierungsbote.packs.accounting.checks import CHECKS, no_tax_line
from automatisierungsbote.packs.accounting.liabilities import LiabilityPayee
from automatisierungsbote.packs.accounting.plans import (
	DEFAULT_REMARK,
	MAX_REMARK,
	Context,
	SiteInvoice,
	SiteState,
	guard_results,
	remark,
)
from automatisierungsbote.packs.accounting.records import InvoiceKind, OpenInvoice, OpenLiability
from automatisierungsbote.packs.accounting.settings import BankPostingSettings, LiabilityAccount, OwnBank
from automatisierungsbote.tests.accounting_data import (
	BANK_IBAN,
	COMPANY,
	CUSTOMER_IBAN,
	DAY,
	EMPLOYEE_IBAN,
	GIRO,
	GIRO_IBAN,
	HOLDING,
	HOLDING_IBAN,
	OTHER_COMPANY,
	SAVINGS,
	SAVINGS_IBAN,
	SERVICE,
	SERVICE_IBAN,
	STRANGER_IBAN,
	SUPPLIER_IBAN,
	TAX_OFFICE_IBAN,
	row,
)

PAY_SERVICE = replace(SERVICE, iban=None, account_number="S-1")
ACCOUNTS = (GIRO, SAVINGS, PAY_SERVICE, HOLDING)
SETTINGS = BankPostingSettings(
	company=COMPANY,
	start_date=date(2027, 1, 1),
	transit_account="Transit",
	window_days=5,
	max_automatic_amount=Decimal(5000),
	sales_invoice_pattern=r"RE-\d{4}-\d{4}",
	fee_expense_account="Bank charges",
	interest_income_account="Interest income",
	own_banks=(("giro", OwnBank(("Example Bank",), (BANK_IBAN,))),),
	service_bank_account="service",
	service_event_codes=("T0300", "T0400"),
	service_counterparty_ibans=(SERVICE_IBAN,),
	liability_accounts=(LiabilityAccount("wage_tax", "Wage tax"), LiabilityAccount("net_wages", "Net wages")),
	payees=(
		LiabilityPayee(("wage_tax",), (TAX_OFFICE_IBAN,)),
		LiabilityPayee(("net_wages",), (EMPLOYEE_IBAN,), (), "Example Employee"),
	),
	stopped_ibans=(HOLDING_IBAN,),
)
SITE = SiteState(True, COMPANY, True, Decimal("100.00"), 0)
RULE = {"key": "bank.transfers", "version": 2, "company": COMPANY}
PARAMETERS = {"rule": RULE}


def context(bank_row=None, **changes) -> Context:
	base = Context(
		bank_row or row(counterparty_iban=SAVINGS_IBAN),
		SITE,
		SETTINGS,
		ACCOUNTS,
		account_types={"Giro account": "Bank", "Savings account": "Bank", "Payment service": "Bank"},
	)
	return replace(base, **changes)


def passed(preview) -> dict:
	return {name: result["passed"] for name, result in preview["checks"].items()}


class TransferLegTest(TestCase):
	def test_a_paired_bank_to_bank_leg(self):
		mirror = row(
			"row-2", account="savings", amount=Decimal("100.00"), booking_date=DAY + timedelta(days=2)
		)
		preview = build_transfer_leg(context(candidates=(mirror,)), PARAMETERS)
		self.assertEqual(preview["status"], "certain")
		self.assertEqual(
			[item["code"] for item in preview["reasons"]][:2],
			["counterparty_is_own_account", "transfer_paired"],
		)
		self.assertEqual(
			(preview["action"], preview["rule"], preview["company"]), ("bank.transfer_leg", RULE, COMPANY)
		)
		voucher = preview["voucher"]
		self.assertEqual(
			{
				key: voucher[key]
				for key in ("doctype", "voucher_type", "posting_date", "cheque_no", "cheque_date")
			},
			{
				"doctype": "Journal Entry",
				"voucher_type": "Bank Entry",
				"posting_date": DAY,
				"cheque_no": "row-1",
				"cheque_date": DAY,
			},
		)
		self.assertEqual(
			voucher["user_remark"], "Automatisierungsbote bank.transfers v2, Bank Transaction row-1"
		)
		self.assertEqual(
			(voucher["mirror"], voucher["amount"], voucher["currency"]), ("row-2", Decimal("100.00"), "EUR")
		)
		self.assertEqual(
			[
				(line["role"], line["account"], line["debit"], line["credit"], line["bank_account"])
				for line in voucher["lines"]
			],
			[
				("bank", "Giro account", Decimal(0), Decimal("100.00"), "giro"),
				("transit", "Transit", Decimal("100.00"), Decimal(0), None),
			],
		)
		self.assertEqual(voucher["lines"][0]["account_type"], "Bank")
		self.assertTrue(all(passed(preview).values()))
		canonical_json(preview)

	def test_the_other_leg_posts_on_its_own_date(self):
		leg = row("row-1", counterparty_iban=SAVINGS_IBAN)
		mirror = row(
			"row-2",
			account="savings",
			amount=Decimal("100.00"),
			booking_date=DAY + timedelta(days=2),
			counterparty_iban=GIRO_IBAN,
		)
		voucher = build_transfer_leg(context(mirror, candidates=(leg,)), PARAMETERS)["voucher"]
		self.assertEqual((voucher["posting_date"], voucher["mirror"]), (DAY + timedelta(days=2), "row-1"))
		self.assertEqual(
			[(line["account"], line["debit"], line["credit"]) for line in voucher["lines"]],
			[("Savings account", Decimal("100.00"), Decimal(0)), ("Transit", Decimal(0), Decimal("100.00"))],
		)

	def test_a_leg_alone(self):
		voucher = build_transfer_leg(context(), PARAMETERS)["voucher"]
		self.assertIsNone(voucher["mirror"])

	def test_a_payment_service_record_and_its_bank_row(self):
		record = row(
			"pay-1",
			account="service",
			amount=Decimal("-100.00"),
			source_event_code="T0400",
			source_bank_reference="7XK29QF",
		)
		bank = row(
			"bank-1", amount=Decimal("100.00"), text="Transfer 7XK29QF", counterparty_iban=SERVICE_IBAN
		)
		preview = build_transfer_leg(context(record, candidates=(bank,)), PARAMETERS)
		self.assertEqual(preview["status"], "certain")
		self.assertEqual(preview["voucher"]["lines"][0]["account"], "Payment service")
		preview = build_transfer_leg(context(bank, candidates=(record,)), PARAMETERS)
		self.assertEqual((preview["status"], preview["voucher"]["mirror"]), ("certain", "pay-1"))

	def test_a_bank_row_of_the_service_waits_for_its_record(self):
		bank = row(
			"bank-1", amount=Decimal("100.00"), text="Transfer 7XK29QF", counterparty_iban=SERVICE_IBAN
		)
		preview = build_transfer_leg(context(bank), PARAMETERS)
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertEqual(preview["reasons"][-1]["code"], "counterpart_missing")

	def test_no_transfer(self):
		preview = build_transfer_leg(
			context(row(counterparty_iban=STRANGER_IBAN, text="Invoice 4711")), PARAMETERS
		)
		self.assertEqual((preview["status"], preview["voucher"]), ("not applicable", None))
		preview = build_transfer_leg(
			context(
				row(counterparty_iban=STRANGER_IBAN), settings=replace(SETTINGS, service_bank_account=None)
			),
			PARAMETERS,
		)
		self.assertEqual(preview["reasons"][-1]["code"], "counterparty_not_own_account")

	def test_a_leg_without_a_booking_date_has_no_posting(self):
		preview = build_transfer_leg(
			context(row(counterparty_iban=SAVINGS_IBAN, booking_date=None)), PARAMETERS
		)
		self.assertEqual(preview["status"], "not certain")
		self.assertEqual(
			preview["reasons"][-1], {"code": "field_unknown", "params": {"field": "booking_date"}}
		)

	def test_accounts_the_settings_do_not_resolve(self):
		for changes, setting in (
			({"settings": replace(SETTINGS, transit_account=None)}, "transit_account"),
			({"own_accounts": (replace(GIRO, ledger_account=None), SAVINGS)}, "bank_account"),
		):
			with self.subTest(setting=setting):
				preview = build_transfer_leg(context(**changes), PARAMETERS)
				self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
				self.assertEqual(
					preview["reasons"][-1], {"code": "setting_invalid", "params": {"setting": setting}}
				)

	def test_without_the_rule_nothing_is_decided(self):
		for parameters in ({}, {"rule": {"key": "bank.x", "version": 0, "company": COMPANY}}, {"rule": "x"}):
			with self.subTest(parameters=parameters):
				preview = build_transfer_leg(context(), parameters)
				self.assertEqual(
					(preview["status"], preview["voucher"], preview["rule"]), ("not certain", None, None)
				)
				self.assertEqual(
					preview["reasons"], [{"code": "setting_invalid", "params": {"setting": "rule"}}]
				)
				self.assertFalse(preview["checks"]["bank.company_of_rule"]["passed"])

	def test_a_remark_template_that_cannot_be_used(self):
		preview = build_transfer_leg(context(), PARAMETERS | {"remark": "{name}"})
		self.assertEqual(preview["reasons"][-1], {"code": "setting_invalid", "params": {"setting": "remark"}})


SALES = SiteInvoice(
	OpenInvoice(
		"RE-2027-0001",
		InvoiceKind.SALES,
		COMPANY,
		"Example Customer",
		Decimal("1190.00"),
		"EUR",
		(CUSTOMER_IBAN,),
	),
	"RE-2027-0001",
)
PURCHASE = SiteInvoice(
	OpenInvoice(
		"INV-77",
		InvoiceKind.PURCHASE,
		COMPANY,
		"Example Supplies Ltd",
		Decimal("119.00"),
		"EUR",
		(SUPPLIER_IBAN,),
	),
	"PI-0001",
)


class InvoicePaymentTest(TestCase):
	def test_a_sales_invoice(self):
		deposit = row(amount=Decimal("1190.00"), text="Payment RE-2027-0001", counterparty_iban=CUSTOMER_IBAN)
		preview = build_invoice_payment(
			context(deposit, invoices=(SALES, PURCHASE)),
			PARAMETERS | {"remark": "{rule_key} {invoice} {posting_date}"},
		)
		self.assertEqual(preview["status"], "certain")
		self.assertEqual(
			preview["voucher"],
			{
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"company": COMPANY,
				"posting_date": DAY,
				"reference_no": "row-1",
				"reference_date": DAY,
				"remarks": "bank.transfers RE-2027-0001 2027-01-11",
				"bank_transaction": "row-1",
				"bank_account": "giro",
				"bank_ledger_account": "Giro account",
				"account_type": "Bank",
				"party_type": "Customer",
				"party": "Example Customer",
				"invoice_doctype": "Sales Invoice",
				"invoice": "RE-2027-0001",
				"currency": "EUR",
				"amount": Decimal("1190.00"),
				"paid_amount": Decimal("1190.00"),
				"outstanding": Decimal("1190.00"),
				"allocated_amount": Decimal("1190.00"),
			},
		)

	def test_a_purchase_invoice_by_the_suppliers_number(self):
		withdrawal = row(amount=Decimal("-119.00"), text="INV-77", counterparty_iban=SUPPLIER_IBAN)
		voucher = build_invoice_payment(context(withdrawal, invoices=(SALES, PURCHASE)), PARAMETERS)[
			"voucher"
		]
		self.assertEqual(
			(voucher["payment_type"], voucher["party_type"], voucher["invoice_doctype"], voucher["invoice"]),
			("Pay", "Supplier", "Purchase Invoice", "PI-0001"),
		)

	def test_a_partial_payment_is_no_voucher(self):
		deposit = row(amount=Decimal("1000.00"), text="RE-2027-0001")
		preview = build_invoice_payment(context(deposit, invoices=(SALES,)), PARAMETERS)
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertEqual(preview["reasons"][-1]["code"], "partial_payment")

	def test_the_bank_ledger_and_the_remark_must_resolve(self):
		deposit = row(amount=Decimal("1190.00"), text="RE-2027-0001")
		preview = build_invoice_payment(
			context(deposit, invoices=(SALES,), own_accounts=(replace(GIRO, ledger_account=None),)),
			PARAMETERS,
		)
		self.assertEqual(preview["reasons"][-1]["params"], {"setting": "bank_account"})
		preview = build_invoice_payment(context(deposit, invoices=(SALES,)), PARAMETERS | {"remark": ""})
		self.assertEqual(preview["reasons"][-1]["params"], {"setting": "remark"})


FEE_PARAMETERS = PARAMETERS | {"codes": ["805"], "phrases": ["account fee"], "max_amount": Decimal(50)}


class ChargeTest(TestCase):
	def test_a_fee(self):
		fee = row(amount=Decimal("-7.50"), bank_transaction_code="805", counterparty_iban=BANK_IBAN)
		preview = build_fee(context(fee), FEE_PARAMETERS)
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", False))
		self.assertEqual(
			[(line["account"], line["debit"], line["credit"]) for line in preview["voucher"]["lines"]],
			[("Bank charges", Decimal("7.50"), Decimal(0)), ("Giro account", Decimal(0), Decimal("7.50"))],
		)

	def test_a_row_that_also_names_the_other_kind_is_not_certain(self):
		closing = row(amount=Decimal("-21.75"), text="Rechnungsabschluss Entgelte Sollzinsen")
		fee = FEE_PARAMETERS | {
			"phrases": ["Entgelte"],
			"other_phrases": ["Sollzinsen"],
			"accept_unknown_counterparty": True,
		}
		preview = build_fee(context(closing), fee)
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertEqual([item["code"] for item in preview["reasons"]], ["fee_and_interest"])
		self.assertEqual(build_fee(context(closing), fee | {"other_phrases": []})["status"], "certain")
		interest = row(amount=Decimal("0.42"), text="Habenzinsen abzüglich Entgelt")
		parameters = fee | {"phrases": ["Habenzinsen"], "other_phrases": ["Entgelt"]}
		self.assertEqual(
			build_interest(context(interest), parameters)["reasons"][0]["code"], "fee_and_interest"
		)

	def test_the_charges_declare_the_phrases_of_the_other_kind(self):
		for action in ("bank.fee", "bank.interest"):
			with self.subTest(action=action):
				self.assertIn("other_phrases", {item.key for item in PLAN_PARAMETERS[action]})

	def test_a_fee_without_a_counterparty(self):
		fee = row(amount=Decimal("-7.50"), text="Account fee January")
		self.assertEqual(build_fee(context(fee), FEE_PARAMETERS)["status"], "not certain")
		preview = build_fee(context(fee), FEE_PARAMETERS | {"accept_unknown_counterparty": True})
		self.assertEqual(preview["status"], "certain")

	def test_interest_is_only_proposed(self):
		interest = row(amount=Decimal("3.20"), text="Interest credit", counterparty_name="Example Bank")
		parameters = PARAMETERS | {"phrases": ["interest credit"], "max_amount": "20.00"}
		preview = build_interest(context(interest), parameters)
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", True))
		self.assertEqual(
			[(line["account"], line["debit"], line["credit"]) for line in preview["voucher"]["lines"]],
			[("Giro account", Decimal("3.20"), Decimal(0)), ("Interest income", Decimal(0), Decimal("3.20"))],
		)

	def test_the_kind_must_be_the_actions(self):
		fee = row(amount=Decimal("-7.50"), bank_transaction_code="805", counterparty_iban=BANK_IBAN)
		preview = build_interest(
			context(fee), PARAMETERS | {"phrases": ["interest credit"], "max_amount": 20}
		)
		self.assertEqual(preview["status"], "not applicable")

	def test_without_a_bound_or_an_account(self):
		fee = row(amount=Decimal("-7.50"), bank_transaction_code="805", counterparty_iban=BANK_IBAN)
		preview = build_fee(context(fee), PARAMETERS | {"codes": ("805",), "phrases": "x"})
		self.assertEqual(
			preview["reasons"][-1], {"code": "setting_invalid", "params": {"setting": "max_fee"}}
		)
		preview = build_fee(context(fee, settings=replace(SETTINGS, fee_expense_account="")), FEE_PARAMETERS)
		self.assertEqual(preview["reasons"][-1]["params"], {"setting": "fee_expense_account"})
		interest = row(amount=Decimal("3.20"), text="Interest credit", counterparty_name="Example Bank")
		preview = build_interest(
			context(interest, settings=replace(SETTINGS, interest_income_account=None)),
			PARAMETERS | {"phrases": ["interest credit"], "max_amount": 20},
		)
		self.assertEqual(preview["reasons"][-1]["params"], {"setting": "interest_income_account"})


class LiabilityPaymentTest(TestCase):
	def test_a_liability_without_a_party(self):
		payment = row(amount=Decimal("-500.00"), counterparty_iban=TAX_OFFICE_IBAN, text="Wage tax 12/2026")
		liabilities = (OpenLiability("wage_tax", COMPANY, Decimal("500.00"), "2026-12"),)
		preview = build_liability_payment(context(payment, liabilities=liabilities), PARAMETERS)
		self.assertEqual(preview["status"], "certain")
		self.assertEqual(
			[
				(line["account"], line["debit"], line["credit"], line["party_type"], line["party"])
				for line in preview["voucher"]["lines"]
			],
			[
				("Wage tax", Decimal("500.00"), Decimal(0), None, None),
				("Giro account", Decimal(0), Decimal("500.00"), None, None),
			],
		)

	def test_a_liability_with_a_party(self):
		payment = row(amount=Decimal("-2000.00"), counterparty_iban=EMPLOYEE_IBAN)
		liabilities = (
			OpenLiability("net_wages", COMPANY, Decimal("2000.00"), "2026-12", "Example Employee"),
		)
		preview = build_liability_payment(
			context(
				payment,
				liabilities=liabilities,
				party_types={("net_wages", "Example Employee"): "Employee"},
			),
			PARAMETERS,
		)
		line = preview["voucher"]["lines"][0]
		self.assertEqual(
			(line["account"], line["party_type"], line["party"]),
			("Net wages", "Employee", "Example Employee"),
		)
		preview = build_liability_payment(context(payment, liabilities=liabilities), PARAMETERS)
		self.assertEqual(preview["reasons"][-1]["params"], {"setting": "party_type"})

	def test_a_role_without_an_account(self):
		payment = row(amount=Decimal("-500.00"), counterparty_iban=TAX_OFFICE_IBAN)
		liabilities = (OpenLiability("wage_tax", COMPANY, Decimal("500.00"), "2026-12"),)
		preview = build_liability_payment(
			context(payment, liabilities=liabilities, settings=replace(SETTINGS, liability_accounts=())),
			PARAMETERS,
		)
		self.assertEqual(preview["reasons"][-1]["params"], {"setting": "liabilities"})

	def test_no_liability_of_that_amount(self):
		payment = row(amount=Decimal("-400.00"), counterparty_iban=TAX_OFFICE_IBAN)
		preview = build_liability_payment(context(payment), PARAMETERS)
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))

	def test_the_liability_accounts_of_the_settings_go_into_the_preview(self):
		payment = row(amount=Decimal("-400.00"), counterparty_iban=TAX_OFFICE_IBAN)
		built = context(payment, root_types={"Wage tax": "Liability", "Net wages": "Asset"})
		self.assertEqual(build_liability_payment(built, PARAMETERS)["liability_accounts"], ["Wage tax"])
		self.assertEqual(build_liability_payment(context(payment), PARAMETERS)["liability_accounts"], [])
		self.assertNotIn("liability_accounts", build_fee(built, FEE_PARAMETERS))

	def test_a_wage_tax_liability_on_an_account_of_type_tax_passes_every_check(self):
		payment = row(amount=Decimal("-500.00"), counterparty_iban=TAX_OFFICE_IBAN, text="Wage tax 12/2026")
		liabilities = (OpenLiability("wage_tax", COMPANY, Decimal("500.00"), "2026-12"),)
		types = {"Giro account": "Bank", "Wage tax": "Tax"}
		built = context(
			payment,
			site=replace(SITE, unallocated=Decimal("500.00")),
			liabilities=liabilities,
			account_types=types,
			root_types={"Wage tax": "Liability"},
		)
		preview = build_liability_payment(built, PARAMETERS)
		self.assertEqual(preview["voucher"]["lines"][0]["account_type"], "Tax")
		results = {check.name: check.evaluate({}, preview) for check in CHECKS}
		self.assertEqual([name for name, result in results.items() if not result.passed], [])
		self.assertEqual(results["bank.no_tax_line"].reason.code, "tax_liability_debited")
		canonical_json(preview)
		preview = build_liability_payment(replace(built, root_types={}), PARAMETERS)
		self.assertEqual(no_tax_line({}, preview).reason.code, "tax_line")


CREDITOR_ID = "DE98ZZZ09999999999"
WAGES = OpenLiability("net_wages", COMPANY, Decimal("2500.00"), "2026-12", "Example Employee")
EMPLOYEE_TYPES = {("net_wages", "Example Employee"): "Employee"}


class NearestLiabilityPaymentTest(TestCase):
	"""The parameters a newer version of the starter rules of net wages and social security sets."""

	def test_the_action_declares_the_parameters(self):
		self.assertEqual(
			[item.key for item in PLAN_PARAMETERS["bank.liability_payment"]],
			["propose_nearest", "creditor_id_from_description", "remark"],
		)

	def test_a_payout_that_differs_from_the_liability_is_proposed_and_never_automatic(self):
		payout = row(amount=Decimal("-2480.00"), counterparty_iban=EMPLOYEE_IBAN, text="Gehalt 12/2026")
		built = context(
			payout,
			site=replace(SITE, unallocated=Decimal("2480.00")),
			liabilities=(WAGES,),
			party_types=EMPLOYEE_TYPES,
		)
		preview = build_liability_payment(built, PARAMETERS | {"propose_nearest": True})
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", True))
		self.assertEqual(preview["reasons"][0]["code"], "nearest_liability")
		self.assertEqual(
			[
				(line["account"], line["debit"], line["credit"], line["party"])
				for line in preview["voucher"]["lines"]
			],
			[
				("Net wages", Decimal("2480.00"), Decimal(0), "Example Employee"),
				("Giro account", Decimal(0), Decimal("2480.00"), None),
			],
		)
		results = {check.name: check.evaluate({}, preview) for check in CHECKS}
		self.assertEqual(
			[name for name, result in results.items() if not result.passed], ["bank.automatic_allowed"]
		)
		self.assertEqual(results["bank.automatic_allowed"].reason.code, "proposed_nearest_liability")
		canonical_json(preview)
		for parameters in (PARAMETERS, PARAMETERS | {"propose_nearest": "yes"}):
			with self.subTest(parameters=parameters):
				preview = build_liability_payment(built, parameters)
				self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
				self.assertFalse(preview["proposal_only"])

	def test_an_exact_payout_stays_automatic(self):
		payout = row(amount=Decimal("-2500.00"), counterparty_iban=EMPLOYEE_IBAN, text="Gehalt 12/2026")
		built = context(payout, liabilities=(WAGES,), party_types=EMPLOYEE_TYPES)
		preview = build_liability_payment(built, PARAMETERS | {"propose_nearest": True})
		self.assertEqual((preview["status"], preview["proposal_only"]), ("certain", False))

	def test_the_managing_director_on_the_stop_list_is_only_proposed(self):
		"""The IBAN of a managing director stays on the stop list: the salary is proposed, never posted alone."""
		payout = row(amount=Decimal("-2500.00"), counterparty_iban=EMPLOYEE_IBAN, text="Gehalt 12/2026")
		built = context(
			payout,
			settings=replace(SETTINGS, stopped_ibans=(EMPLOYEE_IBAN,)),
			site=replace(SITE, unallocated=Decimal("2500.00")),
			liabilities=(WAGES,),
			party_types=EMPLOYEE_TYPES,
		)
		preview = build_liability_payment(built, PARAMETERS | {"propose_nearest": True})
		self.assertEqual(preview["status"], "certain")
		results = {check.name: check.evaluate({}, preview) for check in CHECKS}
		self.assertEqual([name for name, result in results.items() if not result.passed], ["bank.stop_list"])

	def test_the_creditor_id_from_the_description(self):
		"""A fund that collects from changing accounts is known by its creditor id, which older rows carry only in
		their description."""
		settings = replace(
			SETTINGS,
			liability_accounts=(*SETTINGS.liability_accounts, LiabilityAccount("social_security", "Social")),
			payees=(*SETTINGS.payees, LiabilityPayee(("social_security",), (), (CREDITOR_ID,))),
		)
		social = OpenLiability("social_security", COMPANY, Decimal("980.40"), "2026-12")
		collected = row(
			amount=Decimal("-980.40"),
			counterparty_iban=STRANGER_IBAN,
			text=f"Beitrag 12/2026 MREF+M-1 CRED+{CREDITOR_ID}",
		)
		built = context(collected, settings=settings, liabilities=(social,))
		preview = build_liability_payment(built, PARAMETERS | {"creditor_id_from_description": True})
		self.assertEqual(preview["status"], "certain")
		self.assertEqual(preview["voucher"]["lines"][0]["account"], "Social")
		for parameters in (PARAMETERS, PARAMETERS | {"creditor_id_from_description": 1}):
			with self.subTest(parameters=parameters):
				preview = build_liability_payment(built, parameters)
				self.assertEqual(
					(preview["status"], preview["reasons"][0]["code"]),
					("not applicable", "counterparty_not_a_payee"),
				)
		structured = replace(collected, creditor_id="DE11ZZZ00000000001")
		preview = build_liability_payment(
			replace(built, row=structured), PARAMETERS | {"creditor_id_from_description": True}
		)
		self.assertEqual(preview["reasons"][0]["code"], "counterparty_not_a_payee")
		unreadable = replace(collected, text="Beitrag 12/2026 CRED+DE00ZZZ09999999999")
		preview = build_liability_payment(
			replace(built, row=unreadable), PARAMETERS | {"creditor_id_from_description": True}
		)
		self.assertEqual(preview["reasons"][0]["code"], "counterparty_not_a_payee")


class GuardResultsTest(TestCase):
	def codes(self, built: Context, rule=RULE) -> dict:
		return {
			name: (result["passed"], result["code"]) for name, result in guard_results(built, rule).items()
		}

	def test_every_guard_passes(self):
		self.assertEqual(
			self.codes(context()),
			{
				"bank.stop_list": (True, "counterparty_not_stopped"),
				"bank.amount_cap": (True, "amount_within_cap"),
				"bank.start_date": (True, "date_on_or_after_start"),
				"bank.period_open": (True, "period_open"),
				"bank.not_allocated": (True, "row_not_allocated"),
				"bank.account_currency": (True, "currency_of_account"),
				"bank.transaction_submitted": (True, "transaction_submitted"),
				"bank.company_of_rule": (True, "company_of_rule"),
				"bank.not_reconciled_elsewhere": (True, "not_reconciled_elsewhere"),
			},
		)

	def test_every_guard_fails(self):
		built = context(
			row(
				counterparty_iban=HOLDING_IBAN,
				amount=Decimal("-6000.00"),
				booking_date=date(2026, 12, 31),
				currency="USD",
			),
			site=SiteState(False, OTHER_COMPANY, False, Decimal("10.00"), 1, True),
		)
		self.assertEqual(
			self.codes(built),
			{
				"bank.stop_list": (False, "counterparty_stopped"),
				"bank.amount_cap": (False, "amount_above_cap"),
				"bank.start_date": (False, "date_before_start"),
				"bank.period_open": (False, "period_closed"),
				"bank.not_allocated": (False, "row_already_allocated"),
				"bank.account_currency": (False, "currency_mismatch"),
				"bank.transaction_submitted": (False, "transaction_not_submitted"),
				"bank.company_of_rule": (False, "company_mismatch"),
				"bank.not_reconciled_elsewhere": (False, "reconciled_elsewhere"),
			},
		)

	def test_what_the_site_cannot_tell_fails(self):
		built = context(site=SiteState(True, COMPANY, None, None, 0, None))
		found = self.codes(built)
		self.assertEqual(found["bank.period_open"], (False, "field_unknown"))
		self.assertEqual(found["bank.not_allocated"], (False, "field_unknown"))
		self.assertEqual(found["bank.not_reconciled_elsewhere"], (True, "not_reconciled_elsewhere"))
		self.assertEqual(
			self.codes(context(settings=replace(SETTINGS, max_automatic_amount=None)))["bank.amount_cap"],
			(False, "amount_cap_not_set"),
		)
		self.assertEqual(
			self.codes(context(), rule={"company": OTHER_COMPANY})["bank.company_of_rule"],
			(False, "company_mismatch"),
		)
		self.assertEqual(
			self.codes(context(row(amount=None)))["bank.not_allocated"], (False, "field_unknown")
		)


class RemarkTest(TestCase):
	def test_placeholders(self):
		values = {"rule_key": "bank.fees", "rule_version": 3, "bank_transaction": "BT-1", "posting_date": DAY}
		self.assertEqual(
			remark(DEFAULT_REMARK, values), "Automatisierungsbote bank.fees v3, Bank Transaction BT-1"
		)
		self.assertEqual(remark("{posting_date} {invoice}", values), "2027-01-11")

	def test_what_is_no_remark(self):
		for template in (None, " ", 3, "{rule_key.__class__}", "{", "a } b", "{}", "x" * (MAX_REMARK + 1)):
			with self.subTest(template=template):
				self.assertIsNone(remark(template, {}))


class BuildersTest(TestCase):
	def test_one_builder_per_action(self):
		self.assertEqual(tuple(BUILDERS), ACTIONS)
		self.assertEqual(
			ACTIONS,
			(
				"bank.transfer_leg",
				"bank.party_payment",
				"bank.invoice_payment",
				"bank.fee",
				"bank.interest",
				"bank.liability_payment",
				"bank.account_posting",
				"bank.direct_debit_return",
				"bank.tax_payment",
				"bank.history_proposal",
				"bank.candidate_choice",
			),
		)
