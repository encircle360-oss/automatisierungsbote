"""The accounting pack: decisions on bank data, and the actions that post them in ERPNext.

The decisions, the previews and the checks are pure functions without Frappe; `site` reads and writes the site and
imports Frappe only inside its functions."""

from automatisierungsbote.core.registry import Action, Comparer, FactProvider, Registry, Trigger
from automatisierungsbote.packs.accounting import labels, site
from automatisierungsbote.packs.accounting.checks import CHECKS, INVOICE_CHECKS
from automatisierungsbote.packs.accounting.plans import ACTIONS, PARAMETERS
from automatisierungsbote.packs.accounting.reading import FACTS

NAME = "accounting"
TRIGGER = "bank.transaction_submitted"
COMPARER = "bank.reconciliation"


def is_submitted_transaction(document: object) -> bool:
	"""Whether a document is a submitted Bank Transaction; reads only the document."""
	return (
		getattr(document, "doctype", None) == "Bank Transaction" and getattr(document, "docstatus", None) == 1
	)


def register(registry: Registry) -> None:
	"""Adds the trigger on submitted Bank Transactions, their facts, the actions and the checks of the pack, the
	comparer of shadow decisions on the trigger, and the example of a model step: the template that classifies a row
	and the action that only shows its label."""
	registry.declare(
		Trigger(TRIGGER, "Bank Transaction", "on_submit", is_submitted_transaction, date_field="date"),
		pack=NAME,
	)
	registry.declare(FactProvider("bank.transaction", (TRIGGER,), FACTS, site.provide), pack=NAME)
	for name in ACTIONS:
		registry.declare(
			Action(name, site.Builder(name), site.execute, site.undo, parameters=PARAMETERS[name]), pack=NAME
		)
	for check in (*CHECKS, *INVOICE_CHECKS):
		registry.declare(check, pack=NAME)
	registry.declare(Comparer(COMPARER, TRIGGER, site.compare), pack=NAME)
	registry.declare(labels.TEMPLATE, pack=NAME)
	registry.declare(
		Action(labels.LABEL, labels.build, labels.execute, labels.undo, compared=False), pack=NAME
	)
