"""The editors of the two JSON fields of the Bank Posting Settings: the stored value as rows of a form and back in
one written form, a summary with masked IBANs, and the problems of the validation of the settings named with the
row they are in. A value written by hand in the documented form still opens; one the editors cannot show is left to
be corrected as JSON."""

import json
from copy import deepcopy
from unittest import TestCase

from automatisierungsbote.packs.accounting import editors, settings, starter
from automatisierungsbote.packs.accounting.editors import (
	ACCOUNT,
	PAYEE,
	Located,
	add_payee_ibans,
	liabilities_rows,
	liabilities_summary,
	liabilities_value,
	liability_account_allowed,
	liability_problems,
	masked,
	own_bank_problems,
	own_banks_rows,
	own_banks_summary,
	own_banks_value,
	payee_ibans,
)
from automatisierungsbote.packs.accounting.settings import TEXTS, AccountInfo, Problem
from automatisierungsbote.tests.accounting_data import (
	BANK_IBAN,
	BROKEN_IBAN,
	COMPANY,
	EMPLOYEE_IBAN,
	OTHER_COMPANY,
	TAX_OFFICE_IBAN,
)

GIRO, SAVINGS, FOREIGN = "Giro - Example Bank", "Savings - Example Bank", "Giro - Other Bank"
CREDITOR_ID = "DE98ZZZ09999999999"
LIABILITIES = {
	"accounts": [
		{"role": "wage_tax", "account": "1741 - Wage tax - EXT", "period": "month"},
		{"role": "net_wages", "account": "1740 - Net wages - EXT"},
	],
	"payees": [
		{"roles": ["wage_tax"], "ibans": [TAX_OFFICE_IBAN]},
		{"roles": ["net_wages"], "ibans": [EMPLOYEE_IBAN], "creditor_ids": [], "party": "EMP-0001"},
	],
}


def ledger(**fields: object) -> AccountInfo:
	base = {
		"company": COMPANY,
		"root_type": "Liability",
		"account_type": "",
		"is_group": False,
		"disabled": False,
	}
	return AccountInfo(**(base | fields))


def account_row(role: str = "wage_tax", account: str = "1741", period: str = "month") -> dict:
	return {"role": role, "account": account, "period": period}


def payee_row(
	roles=("wage_tax",), ibans: str = TAX_OFFICE_IBAN, creditor_ids: str = "", party: str = ""
) -> dict:
	return {"roles": list(roles), "ibans": ibans, "creditor_ids": creditor_ids, "party": party}


class OwnBanksTest(TestCase):
	def test_every_bank_account_of_the_company_is_a_row_and_the_stored_entries_fill_them(self):
		stored = json.dumps({GIRO: {"names": ["Example Bank", "Example Bank AG"], "ibans": [BANK_IBAN]}})
		self.assertEqual(
			own_banks_rows(stored, (GIRO, SAVINGS)),
			[
				{
					"bank_account": GIRO,
					"names": "Example Bank\nExample Bank AG",
					"ibans": BANK_IBAN,
					"of_company": True,
				},
				{"bank_account": SAVINGS, "names": "", "ibans": "", "of_company": True},
			],
		)

	def test_an_entry_of_another_bank_account_is_kept_as_a_row_of_its_own(self):
		stored = {FOREIGN: {"ibans": [BANK_IBAN]}, GIRO: {"names": ["Example Bank"]}}
		self.assertEqual(
			own_banks_rows(stored, (GIRO,)),
			[
				{"bank_account": GIRO, "names": "Example Bank", "ibans": "", "of_company": True},
				{"bank_account": FOREIGN, "names": "", "ibans": BANK_IBAN, "of_company": False},
			],
		)

	def test_nothing_stored_gives_empty_rows_and_a_value_without_the_form_gives_none(self):
		for stored in (None, "", " ", "{}"):
			with self.subTest(stored=stored):
				self.assertEqual(
					own_banks_rows(stored, (GIRO,)),
					[{"bank_account": GIRO, "names": "", "ibans": "", "of_company": True}],
				)
		for stored in (
			"{",
			"[]",
			json.dumps({GIRO: {"colour": ["red"]}}),
			json.dumps({GIRO: {"names": "x"}}),
		):
			with self.subTest(stored=stored):
				self.assertIsNone(own_banks_rows(stored, (GIRO,)))

	def test_the_rows_are_written_with_sorted_keys_normalised_ibans_and_without_empty_lists(self):
		value = own_banks_value(
			[
				{"bank_account": SAVINGS, "names": "", "ibans": " de22 1234 5678 0000 0000 08 \n\n"},
				{
					"bank_account": GIRO,
					"names": " Example Bank \nExample Bank\n\nExample Bank AG",
					"ibans": "",
				},
				{"bank_account": FOREIGN, "names": "", "ibans": ""},
			]
		)
		self.assertEqual(
			value,
			"{\n"
			f'  "{GIRO}": {{\n    "names": [\n      "Example Bank",\n      "Example Bank AG"\n    ]\n  }},\n'
			f'  "{SAVINGS}": {{\n    "ibans": [\n      "{BANK_IBAN}"\n    ]\n  }}\n'
			"}",
		)
		self.assertEqual(settings.problems({"own_banks": value}, ()), ())

	def test_an_invalid_iban_is_kept_as_typed_for_the_validation_to_name_it(self):
		value = own_banks_value(
			[{"bank_account": GIRO, "names": ["Example Bank"], "ibans": [f" {BROKEN_IBAN} "]}]
		)
		self.assertEqual(json.loads(value), {GIRO: {"names": ["Example Bank"], "ibans": [BROKEN_IBAN]}})

	def test_no_entry_is_no_value_and_rows_of_one_bank_account_are_one_entry(self):
		self.assertIsNone(own_banks_value([]))
		self.assertIsNone(own_banks_value([{"bank_account": GIRO, "names": "\n", "ibans": None}]))
		value = own_banks_value(
			[
				{"bank_account": GIRO, "names": "Example Bank", "ibans": BANK_IBAN},
				{"bank_account": f" {GIRO} ", "names": "Example Bank\nExample Bank AG", "ibans": BANK_IBAN},
			]
		)
		self.assertEqual(
			json.loads(value), {GIRO: {"names": ["Example Bank", "Example Bank AG"], "ibans": [BANK_IBAN]}}
		)

	def test_a_value_written_by_hand_goes_through_the_editor_unchanged_in_content(self):
		stored = json.dumps({GIRO: {"names": ["Example Bank"], "ibans": [BANK_IBAN]}, SAVINGS: {"ibans": []}})
		value = own_banks_value(own_banks_rows(stored, (GIRO, SAVINGS)))
		self.assertEqual(
			settings.read_settings({"own_banks": value}, ()).own_banks,
			settings.read_settings({"own_banks": stored}, ()).own_banks[:1],
		)
		self.assertEqual(own_banks_value(own_banks_rows(value, (GIRO, SAVINGS))), value)

	def test_the_problems_are_named_with_their_bank_account(self):
		value = own_banks_value(
			[
				{"bank_account": GIRO, "names": "Example Bank", "ibans": f"{BANK_IBAN}\n{BROKEN_IBAN}"},
				{"bank_account": FOREIGN, "names": "Other Bank", "ibans": ""},
			]
		)
		owners = {GIRO: COMPANY, FOREIGN: OTHER_COMPANY}
		self.assertEqual(
			own_bank_problems(COMPANY, value, owners),
			[
				Located(GIRO, 0, Problem("own_banks", TEXTS.IBAN, BROKEN_IBAN)),
				Located(FOREIGN, 0, Problem("own_banks", TEXTS.BANK_ACCOUNT)),
			],
		)
		self.assertEqual(
			own_bank_problems(COMPANY, own_banks_value([{"bank_account": GIRO, "names": "B"}]), owners), []
		)
		self.assertEqual(own_bank_problems(COMPANY, None, {}), [])

	def test_the_summary_shows_the_names_and_masked_ibans_of_each_bank_account(self):
		stored = json.dumps({SAVINGS: {"ibans": [BANK_IBAN, "x"]}, GIRO: {"names": ["Example Bank"]}})
		self.assertEqual(
			own_banks_summary(stored),
			[
				{"bank_account": GIRO, "names": ["Example Bank"], "ibans": []},
				{"bank_account": SAVINGS, "names": [], "ibans": ["DE22…0008", "X"]},
			],
		)
		self.assertEqual(own_banks_summary(None), [])
		self.assertIsNone(own_banks_summary("{"))

	def test_an_iban_is_masked_to_its_first_and_last_four_characters(self):
		self.assertEqual(masked("de22 1234 5678 0000 0000 08"), "DE22…0008")
		self.assertEqual(masked("de22 1234 5"), "DE22…2345")
		self.assertEqual(masked("DE221234"), "DE221234")


class LiabilitiesRowsTest(TestCase):
	def test_the_accounts_and_payees_as_rows(self):
		self.assertEqual(
			liabilities_rows(json.dumps(LIABILITIES)),
			{
				"accounts": [
					account_row("wage_tax", "1741 - Wage tax - EXT", "month"),
					account_row("net_wages", "1740 - Net wages - EXT", "month"),
				],
				"payees": [
					payee_row(("wage_tax",), TAX_OFFICE_IBAN),
					payee_row(("net_wages",), EMPLOYEE_IBAN, "", "EMP-0001"),
				],
			},
		)

	def test_nothing_stored_is_no_rows(self):
		for stored in (None, "", "{}", {}):
			with self.subTest(stored=stored):
				self.assertEqual(liabilities_rows(stored), {"accounts": [], "payees": []})

	def test_a_value_that_breaks_a_rule_of_the_validation_still_opens(self):
		"""A missing account, a role twice or a payee of a role without an account is shown and corrected in the
		editor; only what does not fit its rows is left to the JSON."""
		stored = {
			"accounts": [{"role": "wage_tax"}, {"role": "wage_tax", "account": "A", "period": "week"}],
			"payees": [{"roles": ["vat"], "party": None}, {}],
		}
		self.assertEqual(
			liabilities_rows(stored),
			{
				"accounts": [account_row("wage_tax", "", "month"), account_row("wage_tax", "A", "week")],
				"payees": [payee_row(("vat",), ""), payee_row((), "")],
			},
		)

	def test_a_value_that_does_not_fit_the_rows_gives_none(self):
		for stored in (
			"{",
			"[]",
			{"other": []},
			{"accounts": {}},
			{"accounts": [1]},
			{"accounts": [{"role": 1}]},
			{"accounts": [{"colour": "red"}]},
			{"payees": {}},
			{"payees": [1]},
			{"payees": [{"roles": "wage_tax"}]},
			{"payees": [{"ibans": [1]}]},
			{"payees": [{"party": 1}]},
			{"payees": [{"colour": "red"}]},
		):
			with self.subTest(stored=stored):
				self.assertIsNone(liabilities_rows(stored if isinstance(stored, str) else json.dumps(stored)))


class LiabilitiesValueTest(TestCase):
	def test_the_rows_are_written_with_sorted_keys_and_the_period_of_each_account(self):
		value = liabilities_value(
			[
				account_row("wage_tax", " 1741 - Wage tax - EXT ", ""),
				account_row("social_security", "1742", "quarter"),
			],
			[
				payee_row(("wage_tax",), f" {TAX_OFFICE_IBAN.lower()} \n\n", "", " "),
				payee_row(("social_security",), "", f"{CREDITOR_ID}\n", ""),
			],
		)
		self.assertEqual(
			value,
			"{\n"
			'  "accounts": [\n'
			'    {\n      "account": "1741 - Wage tax - EXT",\n      "period": "month",\n      "role": "wage_tax"\n    },\n'
			'    {\n      "account": "1742",\n      "period": "quarter",\n      "role": "social_security"\n    }\n'
			"  ],\n"
			'  "payees": [\n'
			f'    {{\n      "ibans": [\n        "{TAX_OFFICE_IBAN}"\n      ],\n      "roles": [\n        "wage_tax"\n      ]\n    }},\n'
			f'    {{\n      "creditor_ids": [\n        "{CREDITOR_ID}"\n      ],\n      "roles": [\n        "social_security"\n      ]\n    }}\n'
			"  ]\n"
			"}",
		)
		self.assertEqual(settings.problems({"liabilities": value}, ()), ())

	def test_empty_rows_are_left_out_and_nothing_is_no_value(self):
		self.assertIsNone(liabilities_value([], []))
		self.assertIsNone(liabilities_value([account_row("", " ", "month")], [payee_row((), " ", "", "")]))
		self.assertEqual(json.loads(liabilities_value([account_row()], [])), {"accounts": [account_row()]})
		self.assertEqual(
			json.loads(liabilities_value([], [payee_row(party="EMP-0001")])),
			{"payees": [{"roles": ["wage_tax"], "ibans": [TAX_OFFICE_IBAN], "party": "EMP-0001"}]},
		)

	def test_the_roles_of_a_payee_come_as_a_list_or_one_per_line(self):
		self.assertEqual(
			json.loads(
				liabilities_value([], [{"roles": "wage_tax\n social_security ", "ibans": [TAX_OFFICE_IBAN]}])
			),
			{"payees": [{"roles": ["wage_tax", "social_security"], "ibans": [TAX_OFFICE_IBAN]}]},
		)

	def test_a_value_written_by_hand_goes_through_the_editor_unchanged_in_content(self):
		stored = json.dumps(LIABILITIES)
		rows = liabilities_rows(stored)
		value = liabilities_value(rows["accounts"], rows["payees"])
		self.assertEqual(
			settings.read_settings({"liabilities": value}, ()),
			settings.read_settings({"liabilities": stored}, ()),
		)
		again = liabilities_rows(value)
		self.assertEqual(liabilities_value(again["accounts"], again["payees"]), value)


class LiabilityProblemsTest(TestCase):
	def located(self, accounts, payees, infos=None) -> list[Located]:
		value = liabilities_value(accounts, payees)
		infos = (
			infos if infos is not None else {row["account"]: ledger() for row in accounts if row["account"]}
		)
		return liability_problems(COMPANY, value, infos)

	def test_valid_rows_have_none(self):
		self.assertEqual(self.located([account_row()], [payee_row()]), [])
		self.assertEqual(liability_problems(COMPANY, None, {}), [])

	def test_a_row_of_an_account_is_named_by_its_number(self):
		form = Problem("liabilities", TEXTS.FORM)
		self.assertEqual(
			self.located(
				[
					account_row(),
					account_row("Wage Tax", "1742"),
					account_row("net_wages", ""),
					account_row("wage_tax", "1743"),
				],
				[],
			),
			[Located(ACCOUNT, 2, form), Located(ACCOUNT, 3, form), Located(ACCOUNT, 4, form)],
		)
		self.assertEqual(self.located([account_row(period="week")], []), [Located(ACCOUNT, 1, form)])

	def test_a_payee_is_named_by_its_number(self):
		form = Problem("liabilities", TEXTS.FORM)
		self.assertEqual(
			self.located(
				[account_row()],
				[
					payee_row(),
					payee_row(("social_security",)),
					payee_row((), TAX_OFFICE_IBAN),
					payee_row(ibans=""),
					payee_row(ibans=f"{TAX_OFFICE_IBAN}\n{BROKEN_IBAN}"),
				],
			),
			[
				Located(PAYEE, 2, form),
				Located(PAYEE, 3, form),
				Located(PAYEE, 4, form),
				Located(PAYEE, 5, Problem("liabilities", TEXTS.IBAN, BROKEN_IBAN)),
			],
		)

	def test_a_payee_of_a_role_whose_account_row_is_wrong_is_named_too(self):
		form = Problem("liabilities", TEXTS.FORM)
		self.assertEqual(
			self.located([account_row(account="")], [payee_row()]),
			[Located(ACCOUNT, 1, form), Located(PAYEE, 1, form)],
		)

	def test_the_ledger_account_of_a_row_is_checked_as_the_settings_check_it(self):
		infos = {
			"1741": ledger(root_type="Expense"),
			"1742": None,
			"1743": ledger(company=OTHER_COMPANY, is_group=True),
		}
		found = self.located(
			[account_row(), account_row("social_security", "1742"), account_row("net_wages", "1743")],
			[],
			infos,
		)
		self.assertEqual(
			found,
			[
				Located(ACCOUNT, 1, Problem("liabilities", TEXTS.KIND)),
				Located(ACCOUNT, 2, Problem("liabilities", TEXTS.MISSING)),
				Located(ACCOUNT, 3, Problem("liabilities", TEXTS.COMPANY)),
				Located(ACCOUNT, 3, Problem("liabilities", TEXTS.GROUP)),
			],
		)

	def test_a_problem_of_the_whole_value_that_no_row_explains_is_named_without_a_row(self):
		self.assertEqual(
			liability_problems(COMPANY, json.dumps({"payees": [1]}), {}),
			[Located("", 0, Problem("liabilities", TEXTS.FORM))],
		)

	def test_an_account_is_offered_when_the_settings_would_take_it(self):
		self.assertTrue(liability_account_allowed(COMPANY, ledger()))
		for wrong in (
			ledger(root_type="Asset"),
			ledger(company=OTHER_COMPANY),
			ledger(disabled=True),
			ledger(is_group=True),
		):
			with self.subTest(account=wrong):
				self.assertFalse(liability_account_allowed(COMPANY, wrong))


class LiabilitiesSummaryTest(TestCase):
	def test_each_role_with_its_account_and_period_and_each_payee_with_its_counts(self):
		stored = json.dumps(
			LIABILITIES
			| {
				"payees": [
					*LIABILITIES["payees"],
					{"roles": ["wage_tax", "net_wages"], "creditor_ids": [CREDITOR_ID, "X"]},
				]
			}
		)
		self.assertEqual(
			liabilities_summary(stored),
			{
				"accounts": [
					{"role": "wage_tax", "account": "1741 - Wage tax - EXT", "period": "month"},
					{"role": "net_wages", "account": "1740 - Net wages - EXT", "period": "month"},
				],
				"payees": [
					{"roles": ["wage_tax"], "ibans": 1, "creditor_ids": 0, "party": ""},
					{"roles": ["net_wages"], "ibans": 1, "creditor_ids": 0, "party": "EMP-0001"},
					{"roles": ["wage_tax", "net_wages"], "ibans": 0, "creditor_ids": 2, "party": ""},
				],
			},
		)
		self.assertEqual(liabilities_summary(None), {"accounts": [], "payees": []})
		self.assertIsNone(liabilities_summary("["))


class RolesTest(TestCase):
	def test_the_roles_the_pack_knows_are_those_of_its_starter_rules_with_their_titles(self):
		self.assertEqual(editors.ROLES, ("wage_tax", "social_security", "net_wages"))
		self.assertEqual(
			editors.ROLE_LABELS,
			{
				"wage_tax": "Wage tax",
				"social_security": "Social security contributions",
				"net_wages": "Net wages",
			},
		)
		self.assertLessEqual(set(editors.ROLE_LABELS.values()), set(starter.TITLES.values()))
		self.assertEqual(editors.PERIODS, ("month", "quarter"))


ROLE_LABELS = {"wage_tax": "Lohnsteuer", "net_wages": "Nettolöhne"}


class RoleLabelsTest(TestCase):
	"""The table of liability accounts shows the label of a role the pack knows and takes any other role as typed."""

	def test_the_rows_show_the_label_of_a_known_role(self):
		rows = [{"role": "wage_tax", "account": "A", "period": "month"}, {"role": "vat", "account": "B"}]
		self.assertEqual(
			editors.labelled_roles(rows, ROLE_LABELS),
			[{"role": "Lohnsteuer", "account": "A", "period": "month"}, {"role": "vat", "account": "B"}],
		)
		self.assertEqual(rows[0]["role"], "wage_tax")

	def test_a_label_is_written_as_its_role_and_a_free_role_as_typed(self):
		rows = [{"role": " Lohnsteuer "}, {"role": "vat"}, {"role": ""}, {"account": "C"}]
		self.assertEqual(
			[row.get("role") for row in editors.stored_roles(rows, ROLE_LABELS)],
			["wage_tax", "vat", "", None],
		)


REFUND_IBAN = "DE86123456780000000020"
OTHER_OFFICE_IBAN = "DE59123456780000000021"


class PayeeIbansTest(TestCase):
	"""The IBANs of the payees of a role, and the IBANs a person chose added to the first payee of the role; nothing
	else of the value changes, and it is written as the editor writes it."""

	def test_the_ibans_of_every_payee_of_the_role_once(self):
		value = deepcopy(LIABILITIES)
		value["payees"].append(
			{"roles": ["net_wages", "wage_tax"], "ibans": [REFUND_IBAN, TAX_OFFICE_IBAN.lower()]}
		)
		self.assertEqual(payee_ibans(json.dumps(value), "wage_tax"), (TAX_OFFICE_IBAN, REFUND_IBAN))
		self.assertEqual(payee_ibans(json.dumps(LIABILITIES), "net_wages"), (EMPLOYEE_IBAN,))

	def test_no_payee_of_the_role_and_a_value_without_the_form_give_none(self):
		self.assertIsNone(payee_ibans(json.dumps(LIABILITIES), "social_security"))
		for stored in (None, "", "{", "[]"):
			with self.subTest(stored=stored):
				self.assertIsNone(payee_ibans(stored, "wage_tax"))

	def test_the_chosen_ibans_are_added_to_the_first_payee_of_the_role(self):
		value = deepcopy(LIABILITIES)
		value["payees"].append({"roles": ["wage_tax"], "ibans": [EMPLOYEE_IBAN]})
		chosen = [
			f"{REFUND_IBAN[:4]} {REFUND_IBAN[4:].lower()}",
			TAX_OFFICE_IBAN,
			EMPLOYEE_IBAN,
			OTHER_OFFICE_IBAN,
			REFUND_IBAN,
			BROKEN_IBAN,
		]
		written = json.loads(add_payee_ibans(json.dumps(value), "wage_tax", chosen))
		self.assertEqual(written["payees"][0]["ibans"], [TAX_OFFICE_IBAN, REFUND_IBAN, OTHER_OFFICE_IBAN])
		self.assertEqual(
			written["payees"][1:],
			[
				{"roles": ["net_wages"], "ibans": [EMPLOYEE_IBAN], "party": "EMP-0001"},
				{"roles": ["wage_tax"], "ibans": [EMPLOYEE_IBAN]},
			],
		)
		self.assertEqual(
			written["accounts"],
			[
				account_row(account="1741 - Wage tax - EXT"),
				account_row("net_wages", "1740 - Net wages - EXT"),
			],
		)

	def test_the_value_is_written_as_the_editor_writes_it(self):
		stored = json.dumps(LIABILITIES)
		self.assertEqual(
			add_payee_ibans(stored, "wage_tax", [REFUND_IBAN]),
			liabilities_value(
				liabilities_rows(stored)["accounts"],
				[
					payee_row(ibans=f"{TAX_OFFICE_IBAN}\n{REFUND_IBAN}"),
					*liabilities_rows(stored)["payees"][1:],
				],
			),
		)

	def test_no_payee_of_the_role_and_a_value_without_the_form_give_none_when_adding(self):
		self.assertIsNone(add_payee_ibans(json.dumps(LIABILITIES), "social_security", [REFUND_IBAN]))
		self.assertIsNone(add_payee_ibans("{", "wage_tax", [REFUND_IBAN]))
		self.assertIsNone(add_payee_ibans(None, "wage_tax", [REFUND_IBAN]))
