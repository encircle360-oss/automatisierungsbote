"""The settings of the accounting pack for one company. The checks are those of the pack
(`automatisierungsbote.packs.accounting.settings`); this controller reads the accounts and Bank Accounts they name
and shows each problem with the label of its field.

`load_starter_rules` loads the starter rules of the pack (`automatisierungsbote.packs.accounting.starter`) into the
company as drafts in the mode Shadow, for the manager to review and release.

The editors of the own banks and the liabilities (`automatisierungsbote.packs.accounting.editors`) ask
`editor_summary`, `own_banks_editor`, `liabilities_editor` and `liability_accounts` for what they show, and
`apply_own_banks` and `apply_liabilities` for the value of the field and its problems; none of them saves, so the
validation of the settings on save stays the one that decides."""

import json

import frappe
from frappe import _
from frappe.model.document import Document

from automatisierungsbote import messages
from automatisierungsbote.core.lifecycle import MANAGER
from automatisierungsbote.packs.accounting import editors, site, starter
from automatisierungsbote.packs.accounting import settings as pack_settings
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


ACCOUNT_INFO = ("company", "root_type", "account_type", "is_group", "disabled")


def _account(name):
	values = frappe.db.get_value("Account", name, list(ACCOUNT_INFO), as_dict=True)
	return _info(values) if values else None


def _info(values):
	return pack_settings.AccountInfo(
		company=values.company,
		root_type=values.root_type or "",
		account_type=values.account_type or "",
		is_group=bool(values.is_group),
		disabled=bool(values.disabled),
	)


def _require_settings_of(company: object) -> str:
	"""Refuses, without saying why, a user who may not write the Bank Posting Settings of the company: the
	permission is that of its settings document, or of a new one for the company when it has none yet, so that the
	User Permissions on Company apply as when the form is saved."""
	if not isinstance(company, str) or not company.strip():
		raise frappe.PermissionError
	if frappe.db.exists(SETTINGS, company):
		document = frappe.get_doc(SETTINGS, company)
	else:
		document = frappe.new_doc(SETTINGS)
		document.company = company
	if not frappe.has_permission(SETTINGS, "write", doc=document):
		raise frappe.PermissionError
	return company


def _role(role: str) -> str:
	label = editors.ROLE_LABELS.get(role)
	return _(label) if label else role


def _role_labels() -> dict[str, str]:
	"""The label of each role the pack knows, in the language of the user."""
	return {role: _role(role) for role in editors.ROLES}


def _rows(value) -> list:
	rows = frappe.parse_json(value) if isinstance(value, str) else value
	if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
		frappe.throw(_(messages.SETTING_UNREADABLE).format(_("Bank Posting Settings")))
	return rows


def _located(meta, item: editors.Located) -> str:
	problem = item.problem
	text = _(problem.text.value).format(_(meta.get_label(problem.field)), problem.detail)
	if item.place == editors.ACCOUNT and item.row:
		return _(messages.LIABILITY_ACCOUNT_PLACE).format(item.row, text)
	if item.place == editors.PAYEE and item.row:
		return _(messages.PAYEE_PLACE).format(item.row, text)
	if item.place:
		return _(messages.OWN_BANK_PLACE).format(item.place, text)
	return text


@frappe.whitelist()
def editor_summary(own_banks: str | None = None, liabilities: str | None = None) -> dict:
	"""What the form shows of the two JSON fields: per Bank Account its names and masked IBANs, and the liability
	accounts and payees with the labels of their roles; None for a field that does not have the documented form. It
	reads nothing of the site but what the caller sends, so it needs no company."""
	frappe.has_permission(SETTINGS, "read", throw=True)
	summary = editors.liabilities_summary(liabilities)
	for item in (summary or {}).get("accounts", []):
		item["role_label"] = _role(item["role"])
	for item in (summary or {}).get("payees", []):
		item["role_labels"] = [_role(role) for role in item["roles"]]
	return {"own_banks": editors.own_banks_summary(own_banks), "liabilities": summary}


@frappe.whitelist()
def own_banks_editor(company: str, own_banks: str | None = None) -> dict:
	"""A row for each enabled company Bank Account of the company, the ones the pack reads, and for each other Bank
	Account the field names; no rows when the field does not have the documented form."""
	_require_settings_of(company)
	accounts = frappe.get_all(
		"Bank Account",
		filters={"company": company, "is_company_account": 1, "disabled": 0},
		pluck="name",
		order_by="name asc",
	)
	return {"rows": editors.own_banks_rows(own_banks, accounts)}


@frappe.whitelist(methods=["POST"])
def apply_own_banks(company: str, rows: str | list) -> dict:
	"""The value of the field Own Banks from the rows of the editor, and its problems in the language of the user,
	each with its Bank Account."""
	_require_settings_of(company)
	value = editors.own_banks_value(_rows(rows))
	owners = {
		name: frappe.db.get_value("Bank Account", {"name": name, "is_company_account": 1}, "company")
		for name in json.loads(value or "{}")
	}
	meta = frappe.get_meta(SETTINGS)
	return {
		"value": value,
		"problems": [_located(meta, item) for item in editors.own_bank_problems(company, value, owners)],
	}


@frappe.whitelist()
def liabilities_editor(liabilities: str | None = None) -> dict:
	"""The liability accounts and payees as rows, each account with the label of its role, no rows when the field does
	not fit them, and the roles to offer: those the pack knows, then the others the field names. It reads nothing of the site but what the caller sends, so
	it needs no company."""
	frappe.has_permission(SETTINGS, "write", throw=True)
	rows = editors.liabilities_rows(liabilities)
	named = [row["role"] for row in (rows or {}).get("accounts", []) if row["role"]]
	roles = dict.fromkeys([*editors.ROLES, *named])
	if rows is not None:
		rows["accounts"] = editors.labelled_roles(rows["accounts"], _role_labels())
	return {
		"rows": rows,
		"roles": [{"value": role, "label": _role(role)} for role in roles],
		"periods": list(editors.PERIODS),
	}


@frappe.whitelist(methods=["POST"])
def apply_liabilities(company: str, accounts: str | list, payees: str | list) -> dict:
	"""The value of the field Liability Accounts and Payees from the rows of the editor, where a role may be given by
	its label, and its problems in the language of the user, each with its row."""
	_require_settings_of(company)
	value = editors.liabilities_value(editors.stored_roles(_rows(accounts), _role_labels()), _rows(payees))
	named = {row["account"] for row in json.loads(value or "{}").get("accounts", []) if row["account"]}
	infos = {name: _account(name) for name in named}
	meta = frappe.get_meta(SETTINGS)
	return {
		"value": value,
		"problems": [_located(meta, item) for item in editors.liability_problems(company, value, infos)],
	}


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def liability_accounts(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | str | None = None
) -> list:
	"""The search of the field Account of a liability account: the ledger accounts of the company the settings take
	as one, by name, as far as the user may read them."""
	filters = frappe.parse_json(filters) if isinstance(filters, str) else filters or {}
	company = _require_settings_of(filters.get("company") if isinstance(filters, dict) else None)
	found = frappe.get_list(
		"Account",
		filters={
			"company": company,
			"is_group": 0,
			"disabled": 0,
			"root_type": ["in", list(pack_settings.ACCOUNT_FIELDS["liabilities"])],
		},
		or_filters=[["name", "like", f"%{txt}%"], ["account_name", "like", f"%{txt}%"]],
		fields=["name", "account_name", *ACCOUNT_INFO],
		order_by="name asc",
	)
	allowed = [row for row in found if editors.liability_account_allowed(company, _info(row))]
	return [(row.name, row.account_name) for row in allowed[start : start + page_len]]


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
