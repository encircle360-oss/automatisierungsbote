"""The settings of the accounting pack for one company. The checks are those of the pack
(`automatisierungsbote.packs.accounting.settings`); this controller reads the accounts and Bank Accounts they name
and shows each problem with the label of its field."""

import frappe
from frappe import _
from frappe.model.document import Document

from automatisierungsbote.packs.accounting import settings as pack_settings
from automatisierungsbote.packs.accounting.normalise import normalise_iban

ACCOUNT_FIELDS = ("transit_account", "fee_expense_account", "interest_income_account")


class BankPostingSettings(Document):
	def validate(self):
		for row in self.stopped_counterparties:
			row.iban = normalise_iban(row.iban) or row.iban
		values = self.as_dict()
		stop_rows = [row.as_dict() for row in self.stopped_counterparties]
		read = pack_settings.read_settings(values, stop_rows)
		found = [
			*pack_settings.problems(values, stop_rows),
			*pack_settings.account_problems(self.company, self._accounts(read)),
			*pack_settings.bank_account_problems(self.company, self._bank_accounts(read)),
		]
		if found:
			frappe.throw(
				"<br>".join(self._message(problem) for problem in found), title=_("Bank Posting Settings")
			)

	def _accounts(self, read):
		names = [(field, self.get(field)) for field in ACCOUNT_FIELDS if self.get(field)]
		names += [("liabilities", item.account) for item in read.liability_accounts]
		return [(field, _account(name)) for field, name in names]

	def _bank_accounts(self, read):
		names = [("own_banks", name) for name, _bank in read.own_banks]
		if self.service_bank_account:
			names.append(("service_bank_account", self.service_bank_account))
		found = []
		for field, name in names:
			owner = frappe.db.get_value("Bank Account", {"name": name, "is_company_account": 1}, "company")
			found.append((field, owner))
		return found

	def _message(self, problem):
		return _(problem.text.value).format(_(self.meta.get_label(problem.field)), problem.detail)


def _account(name):
	values = frappe.db.get_value(
		"Account", name, ["company", "root_type", "account_type", "is_group", "disabled"], as_dict=True
	)
	if not values:
		return None
	return pack_settings.AccountInfo(
		company=values.company,
		root_type=values.root_type or "",
		account_type=values.account_type or "",
		is_group=bool(values.is_group),
		disabled=bool(values.disabled),
	)
