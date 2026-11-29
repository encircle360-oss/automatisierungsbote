"""The settings of the accounting pack for one company. The checks are those of the pack
(`automatisierungsbote.packs.accounting.settings`); this controller reads the accounts and Bank Accounts they name
and shows each problem with the label of its field.

`load_starter_rules` loads the starter rules of the pack (`automatisierungsbote.packs.accounting.starter`) into the
company as drafts in the mode Shadow, for the manager to review and release."""

import json

import frappe
from frappe import _
from frappe.model.document import Document

from automatisierungsbote import messages
from automatisierungsbote.core.lifecycle import MANAGER
from automatisierungsbote.packs.accounting import settings as pack_settings
from automatisierungsbote.packs.accounting import site, starter
from automatisierungsbote.packs.accounting.normalise import normalise_iban

ACCOUNT_FIELDS = ("transit_account", "fee_expense_account", "interest_income_account")
SETTINGS = "Bank Posting Settings"
RULE = "Automation Rule"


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


@frappe.whitelist(methods=["POST"])
def load_starter_rules(company: str) -> dict:
	"""Loads the starter rules the settings of the company allow as drafts in the mode Shadow, with their titles and
	remarks in the language of the manager. Nothing is released, and a key that exists, in any company and version,
	is left as it is, so a second load changes nothing. Returns the keys loaded and kept, and the rules not loaded
	with the settings they need."""
	frappe.only_for(MANAGER)
	if not isinstance(company, str) or not frappe.db.exists(SETTINGS, company):
		frappe.throw(_(messages.STARTER_NO_SETTINGS).format(company))
	suffix = starter.key_suffix(frappe.db.get_value("Company", company, "abbr"))
	if suffix is None:
		frappe.throw(_(messages.STARTER_NO_KEY).format(company))
	rules, missing = starter.starter_rules(site.load_settings(company), suffix)
	loaded, existing = [], []
	for rule in rules:
		if frappe.db.exists(RULE, {"rule_key": rule.key}):
			existing.append(rule.key)
			continue
		parameters = {**rule.parameters, "remark": _(rule.parameters["remark"])}
		frappe.get_doc(
			{
				"doctype": RULE,
				"rule_key": rule.key,
				"title": _(rule.title),
				"company": company,
				"rule_trigger": rule.trigger,
				"action": rule.action,
				"parameters": json.dumps(parameters, ensure_ascii=False, sort_keys=True),
				"checks": "\n".join(rule.checks),
				"conditions": [
					{
						"condition_group": item.group,
						"fact": item.fact,
						"operator": item.operator,
						"value": item.value,
					}
					for item in rule.conditions
				],
			}
		).insert()
		loaded.append(rule.key)
	meta = frappe.get_meta(SETTINGS)
	return {
		"loaded": loaded,
		"existing": existing,
		"missing": [
			{
				"key": item.key,
				"title": _(item.title),
				"settings": ", ".join(_setting(meta, field, item.role) for field in item.fields),
			}
			for item in missing
		],
	}


def _setting(meta, field: str, role: str | None) -> str:
	label = _(meta.get_label(field))
	return _(messages.STARTER_ROLE).format(label, role) if role else label
