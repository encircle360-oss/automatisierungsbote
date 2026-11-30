"""Who may handle decisions and who may manage rules and settings, checked against the person asking: the one place
the desk methods, the engine's methods and the provider for Bankbote ask. The roles and what each may do are named in
`core.lifecycle` (`may_review`, `may_manage`); a refusal names the roles that are needed, in the language of the
person."""

import frappe

from automatisierungsbote.core.lifecycle import MANAGER, REVIEWING, may_manage, may_review


def reviewing() -> bool:
	"""Whether the person asking handles decisions."""
	return may_review(frappe.get_roles())


def managing() -> bool:
	"""Whether the person asking manages rules and settings."""
	return may_manage(frappe.get_roles())


def only_reviewers() -> None:
	"""Refuses a person who handles no decisions, with a sentence that names the roles that do."""
	frappe.only_for(list(REVIEWING), message=True)


def only_managers() -> None:
	"""Refuses a person who is no manager of the app, with a sentence that names the role."""
	frappe.only_for(MANAGER, message=True)
