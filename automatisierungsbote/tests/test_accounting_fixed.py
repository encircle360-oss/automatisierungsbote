"""Postings to a fixed account and returned direct debits: the directions a rule posts, the accounts it may post to,
its bound, the posting and its preview, the checks the action brings, how the views read them, how the shadow
comparison judges a voucher a person posted, and the rule a voucher posted by hand to one account suggests."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.display import Reference
from automatisierungsbote.core.registry import Suggestion, build
from automatisierungsbote.core.results import Agreement
from automatisierungsbote.packs import accounting
from automatisierungsbote.packs.accounting import views
from automatisierungsbote.packs.accounting.actions.account_posting import (
	ACCOUNT_ALLOWED,
	ACCOUNT_POSTING,
	AMOUNT_BOUND,
	build_account_posting,
)
from automatisierungsbote.packs.accounting.actions.direct_debit_return import (
	DIRECT_DEBIT_RETURN,
	build_direct_debit_return,
)
from automatisierungsbote.packs.accounting.actions.tax_payment import TAX_PAYMENT
from automatisierungsbote.packs.accounting.checks import CHECKS, REQUIRED_TO_EXECUTE
from automatisierungsbote.packs.accounting.comparison import (
	Settlement,
	Voucher,
	VoucherLine,
	compare_settlement,
)
from automatisierungsbote.packs.accounting.fixed import (
	FORBIDDEN_ACCOUNT_TYPES,
	account_allowed,
	amount_within_bound,
	classify_fixed_posting,
	directions,
)
from automatisierungsbote.packs.accounting.plans import Unresolved, ledger
from automatisierungsbote.packs.accounting.results import Code, Role, Side, Status
from automatisierungsbote.packs.accounting.returns import (
	ReturnAmounts,
	classify_return,
	return_amounts,
	tagged_amount,
)
from automatisierungsbote.packs.accounting.settings import AccountInfo
from automatisierungsbote.packs.accounting.suggestions import suggested_action, suggestion
from automatisierungsbote.tests.accounting_data import COMPANY, DAY, row
from automatisierungsbote.tests.test_accounting_plans import PARAMETERS, SETTINGS, SITE, context

BANK = "Giro account"
FEES = "Bank charges"
PASSED = "Items passed through"


def info(**changes) -> AccountInfo:
	base = AccountInfo(COMPANY, "Expense", "Expense Account", False, False)
	return replace(base, **changes)


LINKED = {FEES: info(), PASSED: info(root_type="Liability", account_type=""), "VAT": info(account_type="Tax")}
BOTH = frozenset({"deposit", "withdrawal"})
POSTING = PARAMETERS | {"account": FEES, "deposits": True, "withdrawals": True, "max_amount": 100}
RETURN_TEXT = "RETOURE SEPA-LASTSCHRIFT EREF+C-0042 MREF+M-0042 OAMT+44,63 COAM+3,00 SVWZ+Rueckgabe MD06"
GERMAN_RETURN_TEXT = (
	"Retoure SEPA Lastschrift vom 02.11.2026, Rueckgabegrund: AC04 Konto erloschen SVWZ: RETURN/REFUND, "
	"Beitrag Muster vom 01.11.2026 ENTG: 3,00 EUR Ruecklastschrift\nORG.BETR.:\n44,63 EUR IBAN: "
	"DE02123456780000000001\nBIC: TESTDEFFXXX"
)


def codes(result) -> list[str]:
	return [item.code.value for item in result.reasons]


def lines(preview) -> list[tuple]:
	return [(line["account"], line["debit"], line["credit"]) for line in preview["voucher"]["lines"]]


def preview_codes(preview) -> list[str]:
	return [item["code"] for item in preview["reasons"]]


class DirectionsTest(TestCase):
	def test_only_a_check_that_is_set_counts(self):
		self.assertEqual(directions(True, True), BOTH)
		self.assertEqual(directions(True, False), {"deposit"})
		self.assertEqual(directions(None, True), {"withdrawal"})
		self.assertEqual(directions("yes", 1), frozenset())


class AccountAllowedTest(TestCase):
	def test_an_account_of_the_company_that_is_no_group_active_and_of_an_allowed_type(self):
		for account_info in (info(), info(root_type="Liability", account_type=""), info(root_type="Equity")):
			with self.subTest(info=account_info):
				result = account_allowed(FEES, account_info, COMPANY, BANK)
				self.assertEqual((result.certain, codes(result)), (True, ["account_allowed"]))

	def test_what_the_rule_may_not_post_to(self):
		cases = {
			"missing": (None, COMPANY, None),
			"company": (info(company="Example Holding GmbH"), COMPANY, None),
			"group": (info(is_group=True), COMPANY, None),
			"disabled": (info(disabled=True), COMPANY, None),
			"bank_ledger": (info(account_type=""), COMPANY, FEES),
		}
		for why, (account_info, company, bank_ledger) in cases.items():
			with self.subTest(why=why):
				result = account_allowed(FEES, account_info, company, bank_ledger)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertEqual(result.reasons[0].param("why"), why)

	def test_the_forbidden_kinds_of_accounts(self):
		self.assertLessEqual(
			{"Bank", "Cash", "Receivable", "Payable", "Tax", "Stock"}, set(FORBIDDEN_ACCOUNT_TYPES)
		)
		for account_type in FORBIDDEN_ACCOUNT_TYPES:
			with self.subTest(account_type=account_type):
				result = account_allowed(FEES, info(account_type=account_type), COMPANY)
				self.assertEqual(codes(result), ["account_not_allowed"])
				self.assertEqual(
					dict(result.reasons[0].params),
					{"account": FEES, "why": "type", "account_type": account_type},
				)

	def test_no_account_named(self):
		for account in (None, "", "  ", 7):
			with self.subTest(account=account):
				result = account_allowed(account, info(), COMPANY)
				self.assertEqual(result.reasons[0].param("setting"), "fixed_account")


class AmountBoundTest(TestCase):
	def test_the_amount_without_its_sign_against_the_bound(self):
		for amount, bound, expected in (
			("-100.00", 100, "amount_within_bound"),
			("100.00", "100.00", "amount_within_bound"),
			("-100.01", Decimal(100), "amount_above_bound"),
		):
			with self.subTest(amount=amount, bound=bound):
				result = amount_within_bound(row(amount=Decimal(amount)), bound)
				self.assertEqual(codes(result), [expected])

	def test_without_a_positive_exact_bound_nothing_is_within_it(self):
		for bound in (None, 0, -5, 1.5, "ten", True):
			with self.subTest(bound=bound):
				result = amount_within_bound(row(), bound)
				self.assertEqual(result.reasons[0].param("setting"), "max_amount")
		self.assertEqual(codes(amount_within_bound(row(amount=None), 10)), ["field_unknown"])


class FixedPostingTest(TestCase):
	def test_a_withdrawal_debits_the_account_and_a_deposit_credits_it(self):
		out = classify_fixed_posting(row(amount=Decimal("-2.10")), FEES, LINKED, COMPANY, BOTH, BANK)
		self.assertEqual(codes(out), ["fixed_account_posting", "account_allowed"])
		self.assertEqual(
			[(line.role, line.side, line.amount, line.qualifier) for line in out.value.lines],
			[
				(Role.ACCOUNT, Side.DEBIT, Decimal("2.10"), FEES),
				(Role.BANK, Side.CREDIT, Decimal("2.10"), "giro"),
			],
		)
		self.assertEqual(
			(out.value.posting_date, out.value.currency, out.value.proposal_only), (DAY, "EUR", False)
		)
		back = classify_fixed_posting(row(amount=Decimal("1.50")), FEES, LINKED, COMPANY, BOTH, BANK)
		self.assertEqual(
			[(line.role, line.side) for line in back.value.lines],
			[(Role.ACCOUNT, Side.CREDIT), (Role.BANK, Side.DEBIT)],
		)
		self.assertEqual(back.reasons[0].param("direction"), "deposit")

	def test_only_the_directions_the_rule_posts(self):
		for amount, allowed, direction in (
			("-2.10", frozenset({"deposit"}), "withdrawal"),
			("2.10", frozenset({"withdrawal"}), "deposit"),
		):
			with self.subTest(direction=direction):
				result = classify_fixed_posting(row(amount=Decimal(amount)), FEES, LINKED, COMPANY, allowed)
				self.assertEqual(codes(result), ["direction_not_allowed"])
				self.assertEqual(result.reasons[0].param("direction"), direction)
		none = classify_fixed_posting(row(), FEES, LINKED, COMPANY, frozenset())
		self.assertEqual(none.reasons[0].param("setting"), "directions")

	def test_an_account_the_rule_may_not_post_to_is_not_certain(self):
		for account in ("VAT", "Unknown", None):
			with self.subTest(account=account):
				result = classify_fixed_posting(row(), account, LINKED, COMPANY, BOTH)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertIsNone(result.value)

	def test_a_row_without_amount_currency_or_date(self):
		for changes, field in (
			({"amount": None}, "amount"),
			({"currency": None}, "currency"),
			({"booking_date": None}, "booking_date"),
		):
			with self.subTest(field=field):
				result = classify_fixed_posting(row(**changes), FEES, LINKED, COMPANY, BOTH)
				self.assertEqual(result.status, Status.NOT_CERTAIN)
				self.assertIn(field, result.reasons[0].param("field") or "amount")


class LedgerTest(TestCase):
	def test_a_line_of_the_role_account_names_its_account(self):
		self.assertEqual(ledger(context(), Role.ACCOUNT, FEES), FEES)
		with self.assertRaises(Unresolved) as raised:
			ledger(context(), Role.ACCOUNT, None)
		self.assertEqual(raised.exception.setting, "fixed_account")


class AccountPostingPreviewTest(TestCase):
	def build(self, bank_row=None, **parameters):
		site = replace(SITE, unallocated=Decimal("2.10"))
		return build_account_posting(
			context(bank_row or row(amount=Decimal("-2.10")), site=site, linked_accounts=LINKED),
			POSTING | parameters,
		)

	def test_a_bank_entry_without_tax_lines_and_the_checks_it_brings(self):
		preview = self.build()
		self.assertEqual(
			(preview["action"], preview["status"], preview["proposal_only"]),
			(ACCOUNT_POSTING, "certain", False),
		)
		self.assertEqual(
			lines(preview), [(FEES, Decimal("2.10"), Decimal(0)), (BANK, Decimal(0), Decimal("2.10"))]
		)
		self.assertEqual(preview["voucher"]["voucher_type"], "Bank Entry")
		self.assertEqual(preview["voucher"]["cheque_no"], "row-1")
		self.assertEqual(
			{line["party"] for line in preview["voucher"]["lines"]}
			| {line["party_type"] for line in preview["voucher"]["lines"]},
			{None},
		)
		self.assertEqual(preview["checks"][ACCOUNT_ALLOWED]["code"], "account_allowed")
		self.assertEqual(preview["checks"][AMOUNT_BOUND]["code"], "amount_within_bound")
		failed = [check.name for check in self.checks() if not check.evaluate({}, preview).passed]
		self.assertEqual(failed, [])

	def checks(self):
		registry = build([accounting])
		return registry.checks_for(ACCOUNT_POSTING)

	def test_the_bound_only_asks_a_person_and_the_account_says_whether_the_voucher_is_right(self):
		by_name = {check.name: check for check in self.checks()}
		self.assertTrue(by_name[AMOUNT_BOUND].confirmation_only)
		self.assertFalse(by_name[ACCOUNT_ALLOWED].confirmation_only)
		above = self.build(max_amount=2)
		self.assertEqual(above["status"], "certain")
		result = by_name[AMOUNT_BOUND].evaluate({}, above)
		self.assertEqual((result.passed, result.reason.code), (False, "amount_above_bound"))
		empty = self.build(max_amount=None)
		self.assertFalse(by_name[AMOUNT_BOUND].evaluate({}, empty).passed)
		self.assertEqual(empty["status"], "certain")

	def test_an_account_the_rule_may_not_post_to_proposes_no_voucher(self):
		preview = self.build(account="VAT")
		self.assertEqual((preview["status"], preview["voucher"]), ("not certain", None))
		self.assertEqual(preview_codes(preview), ["account_not_allowed"])
		by_name = {check.name: check for check in self.checks()}
		self.assertFalse(by_name[ACCOUNT_ALLOWED].evaluate({}, preview).passed)
		self.assertFalse(by_name["bank.decision_certain"].evaluate({}, preview).passed)
		self.assertIn("bank.decision_certain", REQUIRED_TO_EXECUTE)
		unknown = self.build(account=7)
		self.assertEqual(unknown["checks"][ACCOUNT_ALLOWED]["params"], {"setting": "fixed_account"})

	def test_the_bank_ledger_unknown_to_the_settings(self):
		preview = build_account_posting(
			context(row(account="unknown", amount=Decimal("-2.10")), linked_accounts=LINKED), POSTING
		)
		self.assertEqual(preview["status"], "not certain")
		self.assertEqual(preview["reasons"][-1]["params"], {"setting": "bank_account"})

	def test_a_check_whose_result_is_missing_fails(self):
		by_name = {check.name: check for check in self.checks()}
		preview = self.build()
		del preview["checks"][AMOUNT_BOUND]
		self.assertEqual(by_name[AMOUNT_BOUND].evaluate({}, preview).reason.code, "field_unknown")

	def test_a_tax_line_is_refused_also_when_the_account_type_changed_since(self):
		preview = build_account_posting(
			context(row(amount=Decimal("-2.10")), linked_accounts=LINKED, account_types={FEES: "Tax"}),
			POSTING,
		)
		(no_tax,) = [check for check in CHECKS if check.name == "bank.no_tax_line"]
		self.assertFalse(no_tax.evaluate({}, preview).passed)


class ReturnAmountsTest(TestCase):
	def test_the_original_amount_and_the_compensation(self):
		self.assertEqual(return_amounts(RETURN_TEXT), ReturnAmounts(Decimal("44.63"), Decimal("3.00")))
		self.assertEqual(return_amounts("OAMT:12.5"), ReturnAmounts(Decimal("12.5"), Decimal(0)))
		self.assertEqual(
			return_amounts("Retoure OAMT+ 12,50 COAM+0,00"), ReturnAmounts(Decimal("12.50"), Decimal(0))
		)

	def test_the_german_tags_of_the_original_amount_and_the_fee(self):
		self.assertEqual(return_amounts(GERMAN_RETURN_TEXT), ReturnAmounts(Decimal("44.63"), Decimal("3.00")))
		self.assertEqual(return_amounts("ORG.BETR.: 12,50 EUR"), ReturnAmounts(Decimal("12.50"), Decimal(0)))
		self.assertEqual(
			return_amounts("OAMT+12,50 ORG.BETR.: 12,50 EUR COAM+1,00 ENTG: 1,00 EUR"),
			ReturnAmounts(Decimal("12.50"), Decimal("1.00")),
		)
		for text in (
			"OAMT+12,50 ORG.BETR.: 13,00 EUR",
			"ORG.BETR.: 12,50 COAM+1,00 ENTG: 2,00 EUR",
			"ORG.BETR.: 1.234,56 EUR",
			"ENTG: 3,00 EUR",
			"ORG.BETR.: 12,50 ENTG:",
			"XORG.BETR.: 12,50",
		):
			with self.subTest(text=text):
				self.assertIsNone(return_amounts(text))

	def test_what_cannot_be_read_is_no_amount(self):
		for text in (
			None,
			"Retoure",
			"OAMT+1.234,56",
			"OAMT+12,50EUR",
			"OAMT+12,50 OAMT+13,00",
			"OAMT+12,50 COAM+",
			"OAMT+12,50 COAM+3,0,0",
			"XOAMT+12,50",
		):
			with self.subTest(text=text):
				self.assertIsNone(return_amounts(text))
		self.assertEqual(tagged_amount("OAMT", "OAMT+12,50 OAMT+12.50"), Decimal("12.50"))
		self.assertIsNone(tagged_amount("OAMT", 7))


class ReturnTest(TestCase):
	def classify(self, text=RETURN_TEXT, amount="-47.63", account=PASSED, **changes):
		return classify_return(
			row(amount=Decimal(amount), text=text, **changes), account, LINKED, COMPANY, BANK
		)

	def test_the_collection_to_the_clearing_account_and_the_fee_as_a_bank_fee_only_proposed(self):
		result = self.classify()
		self.assertEqual(codes(result), ["direct_debit_return", "account_allowed", "proposal_only"])
		self.assertEqual(dict(result.reasons[0].params), {"original": "44.63", "fee": "3.00"})
		self.assertTrue(result.value.proposal_only)
		self.assertEqual(
			[(line.role, line.side, line.amount) for line in result.value.lines],
			[
				(Role.ACCOUNT, Side.DEBIT, Decimal("44.63")),
				(Role.FEE_EXPENSE, Side.DEBIT, Decimal("3.00")),
				(Role.BANK, Side.CREDIT, Decimal("47.63")),
			],
		)
		alone = self.classify(text="Retoure OAMT+44,63", amount="-44.63")
		self.assertEqual([line.role for line in alone.value.lines], [Role.ACCOUNT, Role.BANK])

	def test_what_leaves_a_return_to_a_person(self):
		cases = {
			"return_amounts_unknown": {"text": "Ruecklastschrift MD06"},
			"return_amounts_differ": {"amount": "-50.00"},
			"return_account_not_set": {"account": None},
			"account_not_allowed": {"account": "VAT"},
			"direction_does_not_fit": {"amount": "47.63"},
			"field_unknown": {"currency": None},
		}
		for code, changes in cases.items():
			with self.subTest(code=code):
				result = self.classify(**changes)
				self.assertEqual(
					(result.status, codes(result)[0], codes(result)[-1]),
					(Status.NOT_CERTAIN, "direct_debit_return", code),
				)
		german = self.classify(text=GERMAN_RETURN_TEXT)
		self.assertEqual(codes(german), ["direct_debit_return", "account_allowed", "proposal_only"])
		zero = self.classify(text="OAMT+0,00 COAM+47,63")
		self.assertEqual(codes(zero)[-1], "return_amounts_differ")

	def test_the_preview_is_always_only_a_proposal(self):
		parameters = PARAMETERS | {"account": PASSED}
		bank_row = row(amount=Decimal("-47.63"), text=RETURN_TEXT)
		preview = build_direct_debit_return(context(bank_row, linked_accounts=LINKED), parameters)
		self.assertEqual(
			(preview["action"], preview["status"], preview["proposal_only"]),
			(DIRECT_DEBIT_RETURN, "certain", True),
		)
		self.assertEqual(
			lines(preview),
			[
				(PASSED, Decimal("44.63"), Decimal(0)),
				(FEES, Decimal("3.00"), Decimal(0)),
				(BANK, Decimal(0), Decimal("47.63")),
			],
		)
		(automatic,) = [check for check in CHECKS if check.name == "bank.automatic_allowed"]
		self.assertEqual(automatic.evaluate({}, preview).reason.code, "proposed_return")
		without = build_direct_debit_return(context(bank_row, linked_accounts=LINKED), PARAMETERS)
		self.assertEqual(
			(without["status"], without["voucher"], without["proposal_only"]), ("not certain", None, True)
		)
		self.assertEqual(preview_codes(without)[-1], "return_account_not_set")
		elsewhere = build_direct_debit_return(
			context(replace(bank_row, account="unknown"), linked_accounts=LINKED), parameters
		)
		self.assertEqual(elsewhere["reasons"][-1]["params"], {"setting": "bank_account"})


class ViewsTest(TestCase):
	def test_every_new_reason_reads_as_a_sentence(self):
		for code in (
			Code.FIXED_ACCOUNT_POSTING,
			Code.DIRECTION_NOT_ALLOWED,
			Code.ACCOUNT_ALLOWED,
			Code.ACCOUNT_NOT_ALLOWED,
			Code.AMOUNT_WITHIN_BOUND,
			Code.DIRECT_DEBIT_RETURN,
			Code.RETURN_AMOUNTS_UNKNOWN,
			Code.RETURN_AMOUNTS_DIFFER,
			Code.RETURN_ACCOUNT_NOT_SET,
		):
			with self.subTest(code=code):
				self.assertIn(code, views.PHRASES)

	def test_the_account_of_the_rule_links_to_it(self):
		found = views.sentence("account_not_allowed", {"account": FEES, "why": "type", "account_type": "Tax"})
		self.assertEqual(found.text, views.VARIANTS[(Code.ACCOUNT_NOT_ALLOWED, "why", "type")])
		self.assertEqual(found.values["account"], Reference(FEES, (("Account", "name"),)))
		posted = views.sentence("fixed_account_posting", {"account": FEES, "direction": "withdrawal"})
		self.assertIn("debit", posted.text)
		self.assertEqual(views.sentence("account_allowed", {}).values, {})
		other = views.sentence("own_account_unknown", {"account": "giro"})
		self.assertEqual(other.values["account"], "giro")

	def test_a_return_names_its_amounts(self):
		found = views.sentence("direct_debit_return", {"original": "44.63", "fee": "3.00"})
		self.assertIn("{original}", found.text)
		self.assertEqual(found.values["original"].amount, Decimal("44.63"))
		self.assertEqual(
			views.sentence("direct_debit_return", {}).text, views.PHRASES[Code.DIRECT_DEBIT_RETURN]
		)

	def test_the_proposal_names_what_it_posts(self):
		preview = build_account_posting(
			context(row(amount=Decimal("-2.10")), linked_accounts=LINKED), POSTING
		)
		view = views.describe_proposal(preview)
		self.assertEqual(view.what.text, "posting to a fixed account, {debit} against {credit}")
		self.assertEqual(view.what.values, {"debit": (FEES,), "credit": (BANK,)})
		self.assertEqual(views.NAMES["fixed_account"], "Account of the rule")


class ShadowComparisonTest(TestCase):
	def test_a_bank_entry_a_person_posted_to_the_account_agrees_and_to_another_disagrees(self):
		preview = build_account_posting(
			context(row(amount=Decimal("-2.10")), linked_accounts=LINKED), POSTING
		)

		def posted(account):
			return Settlement(
				"row-1",
				False,
				Decimal(0),
				(
					Voucher(
						"Journal Entry",
						"JE-1",
						DAY,
						lines=(
							VoucherLine(account, Decimal("2.10"), Decimal(0)),
							VoucherLine(BANK, Decimal(0), Decimal("2.10")),
						),
					),
				),
			)

		self.assertEqual(compare_settlement(preview, posted(FEES)).agreement, Agreement.AGREED)
		other = compare_settlement(preview, posted("Office costs"))
		self.assertEqual((other.agreement, other.reason.code), (Agreement.DISAGREED, "other_accounts"))


def journal(*lines, party=None):
	return {
		"doctype": "Journal Entry",
		"lines": [
			{
				"account": account,
				"debit": Decimal(debit),
				"credit": Decimal(credit),
				"party": party if account != BANK else None,
			}
			for account, debit, credit in lines
		],
	}


class SuggestionTest(TestCase):
	def test_one_other_account_suggests_the_posting_to_it_with_the_direction(self):
		out = suggestion(journal(("Office costs", 5, 0), (BANK, 0, 5)), SETTINGS, BANK)
		self.assertEqual(
			out,
			Suggestion(ACCOUNT_POSTING, {"account": "Office costs", "deposits": False, "withdrawals": True}),
		)
		back = suggestion(journal((BANK, 5, 0), ("Office costs", 0, 5)), SETTINGS, BANK)
		self.assertEqual(back.parameters, {"account": "Office costs", "deposits": True, "withdrawals": False})
		self.assertEqual(
			suggested_action(journal(("Office costs", 5, 0), (BANK, 0, 5)), SETTINGS, BANK), ACCOUNT_POSTING
		)

	def test_the_accounts_of_the_settings_suggest_their_own_actions_first(self):
		fee = suggestion(journal((FEES, 5, 0), (BANK, 0, 5)), SETTINGS, BANK)
		self.assertEqual(fee, Suggestion("bank.fee", {}))

	def test_a_line_with_a_party_or_two_other_lines_suggest_nothing(self):
		self.assertIsNone(
			suggestion(journal(("Debtors", 5, 0), (BANK, 0, 5), party="Example Customer"), SETTINGS, BANK)
		)
		expenses = {name: info() for name in ("Office costs", "Travel")}
		split = journal(("Office costs", 3, 0), ("Travel", 2, 0), (BANK, 0, 5)) | {"account_infos": expenses}
		self.assertEqual(suggestion(split, SETTINGS, BANK).action, TAX_PAYMENT)
		self.assertIsNone(suggestion("not a voucher", SETTINGS, BANK))
