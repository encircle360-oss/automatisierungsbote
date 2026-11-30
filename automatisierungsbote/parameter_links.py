"""The link parameters of a rule on the site (`ParameterType.LINK` and `LINKS`): the filters the dialog applies, and
the check of each document a rule names against the site, which saving, releasing and executing a rule ask.

A document fits when it exists under exactly the name the rule stores, is not disabled where its type can be, and
meets every filter its parameter declares, with the company of the rule in place of `RULE_COMPANY`. The check reads
the documents without asking for the permissions of the person: it only says whether a name fits, and its sentences
name nothing but what the rule already holds. The dialog itself searches with the person's permissions; for a person
who may not read the document type, `unreadable` says so and names the roles that may."""

from collections.abc import Iterable, Mapping

import frappe
from frappe import _
from frappe.model import default_fields
from frappe.permissions import get_doctype_roles
from frappe.utils import escape_html

from automatisierungsbote import messages
from automatisierungsbote.core.registry import LINK_TYPES, RULE_COMPANY, Parameter
from automatisierungsbote.records.parameters import (
	DISABLED,
	OTHER,
	ParameterProblem,
	link_problems,
)
from automatisierungsbote.records.values import StoredValueError, parse_object

RULE = "Automation Rule"


def lookup(doctype: str, name: str, fields: tuple[str, ...]) -> dict | None:
	"""The values of those of the fields that the document type has, for the document of exactly this name; None when
	there is none."""
	if not frappe.db.exists("DocType", doctype):
		return None
	meta = frappe.get_meta(doctype)
	known = [field for field in fields if field in default_fields or meta.has_field(field)]
	row = frappe.db.get_value(doctype, name, ["name", *known], as_dict=True)
	if not row or row.name != name:
		return None
	return {field: row.get(field) for field in known}


def dialog_filters(parameter: Parameter, company: str | None) -> list[list]:
	"""The filters of a link control for the parameter, as the desk's link search takes them: not disabled where the
	document type can be, and each filter of the parameter with the company of the rule put in."""
	doctype = parameter.document_type
	found = []
	if frappe.db.exists("DocType", doctype) and frappe.get_meta(doctype).has_field(DISABLED):
		found.append([doctype, DISABLED, "=", 0])
	for item in parameter.filters:
		value = (company or "") if item.value is RULE_COMPANY else item.value
		found.append([doctype, item.field, item.operator, list(value) if isinstance(value, tuple) else value])
	return found


def unreadable(parameter: Parameter) -> str:
	"""Why the link control of the parameter can offer nothing to the person, who may not read its document type, with
	the roles that may; nothing when the person may read it. No permission is granted."""
	doctype = parameter.document_type
	if not frappe.db.exists("DocType", doctype) or frappe.has_permission(doctype, "read"):
		return ""
	roles = sorted({_(role) for role in get_doctype_roles(doctype, "read")} - {_("Administrator")})
	return _(messages.LINK_UNREADABLE).format(_(doctype), ", ".join(roles))


def problem_text(declared: Iterable[Parameter], problem: ParameterProblem) -> str:
	"""One problem of the parameters in the language of the user."""
	labels = {item.key: _(item.label) for item in declared}
	label = _(messages.OTHER_PARAMETERS) if problem.key == OTHER else labels.get(problem.key, problem.key)
	detail = labels.get(problem.detail, problem.detail) if problem.code == "other_repeats" else problem.detail
	requirement = _(problem.requirement) if problem.requirement else ""
	return _(messages.PARAMETER_PROBLEMS[problem.code]).format(label, detail, requirement)


def problems(
	declared: Iterable[Parameter], parameters: Mapping[str, object], company: str | None
) -> list[str]:
	"""What is wrong with the documents the link parameters name, in the language of the user."""
	declared = tuple(declared)
	if not any(item.type in LINK_TYPES for item in declared):
		return []
	return [problem_text(declared, item) for item in link_problems(declared, parameters, company, lookup)]


def refuse(
	declared: Iterable[Parameter],
	parameters: Mapping[str, object],
	company: str | None,
	frame: str | None = None,
) -> None:
	"""Throws with every problem of the documents the link parameters name, each on a line of its own; `frame`, when
	given, is a message with {0} for the problems."""
	found = problems(declared, parameters, company)
	if not found:
		return
	text = "<br>".join(escape_html(item) for item in found)
	frappe.throw(_(frame).format(text) if frame else text)


def refuse_execution(
	declared: Iterable[Parameter], rule: str, company: str, own: Mapping[str, object] | None = None
) -> None:
	"""Before an action runs for a rule: refuses when a document its link parameters name, with the person's own
	values in place of the rule's, no longer exists, is disabled or no longer fits."""
	declared = tuple(declared)
	if not any(item.type in LINK_TYPES for item in declared):
		return
	try:
		parameters = parse_object(frappe.db.get_value(RULE, rule, "parameters"))
	except StoredValueError:
		frappe.throw(_(messages.PARAMETERS_UNREADABLE))
	refuse(declared, parameters | dict(own or {}), company, messages.LINKS_AT_EXECUTION)
