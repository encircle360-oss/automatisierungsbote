"""A pack for the Frappe tests only, which no site gets: notes as subjects and a ToDo as what an action creates.

It declares a trigger on Note, three facts of a note, the action that makes a ToDo and cancels it again, a check of
that action and a prompt template, so that a rule can be saved, released and confirmed on a real site and its ToDo
undone by an explicit cancel. Nothing of it touches the books."""

import frappe

from automatisierungsbote.core.registry import (
	Action,
	Check,
	Fact,
	FactProvider,
	FactType,
	PromptTemplate,
	Registry,
	Trigger,
)
from automatisierungsbote.core.results import CheckResult, Reason

NAME = "test_pack"
TRIGGER = "note.saved"
PROVIDER = "note.facts"
TITLE = "note.title"
PUBLIC = "note.public"
LENGTH = "note.length"
ACTION = "todo.create"
CHECK = "todo.described"
TEMPLATE = "note.summary"


def applies(document) -> bool:
	return document.doctype == "Note"


def provide(document) -> dict:
	return {
		TITLE: document.title,
		PUBLIC: bool(document.public),
		LENGTH: len(document.content or ""),
	}


def build(facts, parameters) -> dict:
	return {
		"description": str(parameters.get("description") or ""),
		"note": str(facts.get(TITLE) or ""),
		"priority": parameters.get("priority", "Medium"),
	}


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
	registry.declare(PromptTemplate(TEMPLATE, 2, (TITLE,), render), pack=NAME)


def registry(**replacements) -> Registry:
	"""The registry of the test pack; a test may replace the execute function of its action."""
	built = Registry()
	register(built, **replacements)
	return built
