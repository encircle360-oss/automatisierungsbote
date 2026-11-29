"""A pack for the Frappe tests only, which no site gets: notes and bank transactions as subjects and a ToDo as what
an action creates.

It declares a trigger on Note, three facts of a note, the action that makes a ToDo and cancels it again, a check of
that action and a prompt template, so that a rule can be saved, released and confirmed on a real site and its ToDo
undone by an explicit cancel. For the engine it declares a trigger on the submit of a Bank Transaction with three
facts of the transaction, a comparer that agrees with a ToDo a person made about the transaction when it says
what the action would have said, and a prompt template that classifies the transaction by its description. Nothing of it touches the books: the transactions have no bank account and are
never reconciled."""

from decimal import Decimal

import frappe

from automatisierungsbote.core.questions import Classification
from automatisierungsbote.core.registry import (
	Action,
	Check,
	Comparer,
	Fact,
	FactProvider,
	FactType,
	PromptTemplate,
	Registry,
	Trigger,
)
from automatisierungsbote.core.results import Agreement, CheckResult, Comparison, Reason

NAME = "test_pack"
TRIGGER = "note.saved"
PROVIDER = "note.facts"
TITLE = "note.title"
PUBLIC = "note.public"
LENGTH = "note.length"
ACTION = "todo.create"
CHECK = "todo.described"
TEMPLATE = "note.summary"
TRANSACTION_TRIGGER = "transaction.submitted"
TRANSACTION_PROVIDER = "transaction.facts"
DESCRIPTION = "transaction.description"
AMOUNT = "transaction.amount"
REFERENCE = "transaction.reference"
COMPARER = "transaction.compared"
TRANSACTION_TEMPLATE = "transaction.kind"
NOTE_ACTION = "todo.note"
"""An action whose shadow decisions are not compared, as one that posts nothing declares it."""
KINDS = ("fee", "other")


def applies(document) -> bool:
	return document.doctype == "Note"


def provide(document) -> dict:
	return {
		TITLE: document.title,
		PUBLIC: bool(document.public),
		LENGTH: len(document.content or ""),
	}


def applies_to_transaction(document) -> bool:
	return document.doctype == "Bank Transaction" and document.docstatus == 1


def provide_transaction(document) -> dict:
	"""The description, the amount withdrawn or deposited, and the reference only when the transaction has one."""
	facts = {
		DESCRIPTION: document.description or "",
		AMOUNT: Decimal(str(document.withdrawal or document.deposit or 0)),
	}
	if document.reference_number:
		facts[REFERENCE] = document.reference_number
	return facts


def build(facts, parameters) -> dict:
	"""The ToDo to make; for a rule with a model step it names the answer, so that a check can read it."""
	preview = {
		"description": str(parameters.get("description") or ""),
		"note": str(facts.get(TITLE) or facts.get(DESCRIPTION) or ""),
		"priority": parameters.get("priority", "Medium"),
	}
	answer_as = parameters.get("rule", {}).get("answer_as")
	if answer_as:
		preview["kind"] = str(facts.get(answer_as) or "")
	return preview


def execute(preview) -> dict:
	todo = frappe.get_doc(
		{
			"doctype": "ToDo",
			"description": f"{preview['description']}: {preview['note']}",
			"priority": preview["priority"],
		}
	).insert()
	return {"doctype": "ToDo", "name": todo.name}


def undo(reference, reason: str) -> None:
	todo = frappe.get_doc(reference["doctype"], reference["name"])
	todo.status = "Cancelled"
	todo.save()


def described(facts, preview) -> CheckResult:
	"""Passes when the ToDo would say what to do and about which note."""
	if str(preview.get("description") or "").strip() and str(preview.get("note") or "").strip():
		return CheckResult(CHECK, True, Reason("description_given"))
	return CheckResult(CHECK, False, Reason("description_missing"))


def render(facts) -> str:
	return f"Summarise the note {facts.get(TITLE, '')}"


def render_transaction(facts) -> str:
	return f"What kind of bank transaction is this? {facts.get(DESCRIPTION, '')}"


def compare(document, preview) -> Comparison:
	"""Agrees when a person made a ToDo about the transaction that says what the action would have said."""
	todo = frappe.db.get_value(
		"ToDo",
		{"reference_type": document.doctype, "reference_name": document.name, "status": ["!=", "Cancelled"]},
		["name", "description"],
		as_dict=True,
	)
	if not todo:
		return Comparison(Agreement.PENDING, Reason("nothing_done_yet"))
	expected = f"{preview['description']}: {preview['note']}"
	agreement = Agreement.AGREED if todo.description == expected else Agreement.DISAGREED
	return Comparison(agreement, Reason("todo_compared"), ("ToDo", todo.name))


def register(registry: Registry, *, execute=execute) -> None:
	registry.declare(Trigger(TRIGGER, "Note", "on_update", applies), pack=NAME)
	registry.declare(
		FactProvider(
			PROVIDER,
			(TRIGGER,),
			(
				Fact(TITLE, FactType.TEXT, "Title of the Note"),
				Fact(PUBLIC, FactType.BOOLEAN, "Public Note"),
				Fact(LENGTH, FactType.NUMBER, "Length of the Note"),
			),
			provide,
		),
		pack=NAME,
	)
	registry.declare(Action(ACTION, build, execute, undo), pack=NAME)
	registry.declare(Check(CHECK, described, (ACTION,)), pack=NAME)
	registry.declare(
		PromptTemplate(TEMPLATE, 2, (TITLE,), render, answer=Classification(("invoice", "other"))), pack=NAME
	)


def register_transactions(
	registry: Registry,
	*,
	provide_transaction=provide_transaction,
	applies_to_transaction=applies_to_transaction,
	compare=compare,
) -> None:
	"""The trigger on submitted bank transactions, their facts and the comparer, beside the declarations of
	`register`."""
	registry.declare(
		Trigger(
			TRANSACTION_TRIGGER,
			"Bank Transaction",
			"on_submit",
			applies_to_transaction,
			company_field="company",
			date_field="date",
		),
		pack=NAME,
	)
	registry.declare(
		FactProvider(
			TRANSACTION_PROVIDER,
			(TRANSACTION_TRIGGER,),
			(
				Fact(DESCRIPTION, FactType.TEXT, "Description of the Transaction"),
				Fact(AMOUNT, FactType.NUMBER, "Amount of the Transaction"),
				Fact(REFERENCE, FactType.CODE, "Reference of the Transaction"),
			),
			provide_transaction,
		),
		pack=NAME,
	)
	registry.declare(Comparer(COMPARER, TRANSACTION_TRIGGER, compare), pack=NAME)
	registry.declare(Action(NOTE_ACTION, build, execute, undo, compared=False), pack=NAME)
	registry.declare(
		PromptTemplate(
			TRANSACTION_TEMPLATE,
			1,
			(DESCRIPTION,),
			render_transaction,
			answer=Classification(KINDS),
			required=(DESCRIPTION,),
		),
		pack=NAME,
	)


def registry(**replacements) -> Registry:
	"""The registry of the test pack; a test may replace the execute function of its action."""
	built = Registry()
	register(built, **replacements)
	return built


def engine_registry(*, execute=execute, **replacements) -> Registry:
	"""The registry of the test pack with the trigger on bank transactions; a test may replace the execute function
	of the action, the facts and the filter of the transactions, and the comparer."""
	built = registry(execute=execute)
	register_transactions(built, **replacements)
	return built
