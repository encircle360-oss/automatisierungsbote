"""A rule made from a decision: the fields of a new draft of an Automation Rule, prefilled from what the decision
stored, for the form to open; nothing is saved and nothing is released.

The draft belongs to the decision's company, starts on the decision's trigger in the mode Shadow and has no title.
Its conditions test, with equality, the facts the trigger declares as identifying a case (`registry.Identity`) that
the decision knows: those it always tests, and the first known of those of which one is tested. A fact that is only
a suggestion, such as the text of a row, is no condition: a note names it for the person to review. The action is
the one the document a person posted suggests, or none, with the parameters it suggests, such as the account a person
posted to, for the person to review; a note says so. The key is the first group of the
trigger's name, a readable part from the facts that name a case, else the action, and the company's suffix, with a
number when it is taken. Pure: the site reads the decision, the suggestion and the keys taken."""

from collections.abc import Collection, Mapping, Sequence

from automatisierungsbote.core.conditions import Operator
from automatisierungsbote.core.display import Sentence, Term, shorten
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.names import is_name, slug
from automatisierungsbote.core.registry import Fact, Trigger
from automatisierungsbote.records.conditions import OPERATORS
from automatisierungsbote.records.parameters import parameters_text
from automatisierungsbote.records.values import MODES

MAX_SUGGESTED = 80
"""The most characters of a suggested text in the note."""
FALLBACK = "rule"
SUGGESTED = "Not a condition: {fact} reads “{value}”. Add a condition on it only if words of it identify every such case."
NO_ACTION = "No action is chosen: choose the action the rule takes, and its parameters."
NO_CONDITION = "No fact identifies the case: add the conditions that do yourself."
PARAMETERS_SUGGESTED = (
	"The parameters are taken from the voucher posted by hand: review them, and fill in what is empty."
)
TEXTS = (SUGGESTED, NO_ACTION, NO_CONDITION, PARAMETERS_SUGGESTED)
"""Every English text of a draft's notes, for the test of the translations."""


def _value(value: object) -> str | None:
	"""A fact as the value of an equality condition, or None for one that is unknown, empty or not stable."""
	if isinstance(value, bool):
		return "yes" if value else "no"
	if isinstance(value, str) and value.strip():
		return value.strip()
	return None


def _row(fact: str, value: str) -> dict[str, object]:
	return {"condition_group": 1, "fact": fact, "operator": OPERATORS[Operator.EQUALS], "value": value}


def _key(trigger: Trigger, facts: Mapping[str, object], action: str | None, suffix: str | None, taken) -> str:
	prefix = trigger.name.split(".")[0]
	names = trigger.identity.name_from if trigger.identity else ()
	part = next((found for key in names if (found := slug(facts.get(key)))), None)
	if part is None and is_name(action):
		part = str(action).split(".")[-1]
	part = part or FALLBACK
	tail = f".{suffix}" if suffix else ""
	number = 1
	key = f"{prefix}.{part}{tail}"
	while key in taken:
		number += 1
		key = f"{prefix}.{part}_{number}{tail}"
	return key


def draft_rule(
	*,
	company: str,
	trigger: Trigger,
	facts: Mapping[str, object],
	facts_declared: Sequence[Fact],
	action: str | None,
	suffix: str | None,
	taken: Collection[str],
	parameters: Mapping[str, object] | None = None,
) -> dict[str, object]:
	"""The fields, the condition rows and the notes of a draft made from a decision with these facts."""
	identity = trigger.identity
	conditions = []
	notes: list[Sentence] = []
	if identity is not None:
		for key in identity.always:
			if (value := _value(facts.get(key))) is not None:
				conditions.append(_row(key, value))
		first = next(
			((key, value) for key in identity.first_of if (value := _value(facts.get(key))) is not None), None
		)
		if first is not None:
			conditions.append(_row(*first))
		labels = {fact.key: fact.label for fact in facts_declared}
		for key in identity.suggested:
			if isinstance(text := facts.get(key), str) and text.strip():
				fact = Term(labels[key]) if key in labels else key
				notes.append(Sentence(SUGGESTED, {"fact": fact, "value": shorten(text, MAX_SUGGESTED)}))
	if not conditions:
		notes.insert(0, Sentence(NO_CONDITION))
	if not action:
		notes.append(Sentence(NO_ACTION))
	suggested = (
		{key: value for key, value in (parameters or {}).items() if value is not None and value is not False}
		if action
		else {}
	)
	if suggested:
		notes.append(Sentence(PARAMETERS_SUGGESTED))
	fields = {
		"company": company,
		"rule_trigger": trigger.name,
		"mode": MODES[Mode.SHADOW],
		"rule_key": _key(trigger, facts, action, suffix, taken),
		"title": "",
		"action": action or "",
		"parameters": parameters_text(suggested),
	}
	return {"fields": fields, "conditions": conditions, "notes": notes}
