"""A stored decision as a person reads it: the presentation the form of a decision renders, and the summary a row of
the list of decisions shows.

`present` turns the fields and check rows of a decision into plain data in this order: the status, the headline in
two sentences (what the document is, what is proposed), the document, the proposal with its voucher or why there is
none and the reasons of the pack, the checks in groups (failed, not evaluated because nothing was proposed, passed),
what happened (mode and outcome, the shadow comparison, the execution, the review, the undo, a later evaluation, the
rule), and the parameters the action takes. Every text is plain and translated; each value is formatted by the
`Formatter` of the site. A pack describes its document, its proposal, its checks and its comparisons through its
declarations (`Trigger.describe`, `Action.describe`, `Check.title` and `Check.explain`, `Comparer.explain`); without
them, or when a pack fails or answers with something else, the decision is shown in a generic way from the
declared facts and the preview. Nothing here writes anything or changes what a check or the engine decided: a check
that could judge nothing because nothing was proposed is only shown apart."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from automatisierungsbote.core.display import (
	DocumentView,
	Formatter,
	Money,
	ProposalView,
	Row,
	Sentence,
	Summary,
	Term,
	VoucherView,
	cell,
	render,
	text,
)
from automatisierungsbote.core.registry import Registry, RegistryError, Trigger
from automatisierungsbote.records.values import StoredValueError, restore

CORE_REASONS: Mapping[str, str] = {
	"no_rule_matches": "No released rule matches the document.",
	"facts_unknown": "Facts the rules read are not known: {detail}.",
	"rule_not_evaluated": "A rule could not be evaluated for lack of facts ({detail}).",
	"several_rules_match": "Several rules match: {detail}. A person decides which applies.",
	"check_failed": "The check {detail} did not pass, so a person decides.",
	"confirmation_needed": "In the mode Automatic a person would confirm this, because the check {detail} did "
	"not pass.",
	"model_no_answer": "The model step gave no answer that can be used, so a person decides.",
	"shadow": "The rule runs in the mode Shadow: nothing is posted, and the decision is compared with what a "
	"person posts.",
	"mode_proposal": "The rule runs in the mode Proposal, so a person confirms.",
	"automatic_not_allowed": "The company does not allow automatic execution, so a person confirms.",
	"certain": "Every check passed, and the rule runs in the mode Automatic: executed without a person.",
	"preview_failed": "The action built no usable proposal.",
	"check_error": "The check could not be evaluated.",
	"fact_provider_failed": "The facts of the document could not all be read ({detail}).",
	"rule_invalid": "The rule {detail} no longer fits what the packs declare and was left out.",
	"model_step_yields": "The rule {detail} asks a model and yields to a rule that does not.",
	"model_choices_unknown": "The model step was not asked: the values it may choose from are not known.",
	"model_prompt_failed": "The model step was not asked: its question could not be put.",
	"model_adapter_missing": "The model step was not asked: this site has no way to ask a model.",
	"model_steps_not_allowed": "The model step was not asked: the settings of the company do not allow model "
	"steps.",
	"model_facts_missing": "The model step was not asked: facts it needs are not known ({detail}).",
	"model_call_failed": "The model could not be asked.",
	"model_answer_invalid": "The model's answer is none of the answers allowed.",
	"flow_missing": "The model step was not asked: this site has no Flow module.",
	"model_not_configured": "The model step was not asked: no model is set up for it.",
	"model_disabled": "The model step was not asked: the model is disabled.",
	"model_not_permitted": "The model step was not asked: the acting user may not use the model.",
	"model_timeout": "The model did not answer in time.",
	"model_provider_error": "The provider of the model reported an error.",
	"subject_handled": "Another decision about the document was executed already, so nothing was executed.",
	"execution_failed": "Executing the action failed, so nothing was posted and a person decides ({detail}).",
	"sweep_result_changed": "Evaluated again by the sweep because the result changed.",
}
"""The sentence of each reason code the core and the app give, with the detail of the reason as `{detail}`."""
CHECKS_FAILED = "The checks {detail} did not pass, so a person decides."
CANDIDATE_HEADLINE = "A rule could apply, but facts it reads are not known: {detail}."
NOTHING_PROPOSED = "Nothing is proposed."

CORE_CHECKS: Mapping[str, str] = {"engine.preview": "Proposal of the action"}
"""The plain title of each check the core gives itself."""

STATUS_UNDONE, STATUS_EXECUTED = "Undone", "Executed"
STATUS_SUPERSEDED, STATUS_OPEN = "Superseded", "Open Proposal"
STATUS_NONE, STATUS_SHADOW = "No rule applies", "Shadow: {agreement}"
AGREEMENT_COLORS = {"Agreed": "green", "Disagreed": "red"}

GENERIC_HEADLINE = "{doctype} {name}"
GENERIC_PROPOSAL = "Proposed: {action}"
GENERIC_VOUCHER = "Proposed action"
NOT_KNOWN = "Not known: {facts}"
PASSED_ONE, PASSED_MANY = "1 check passed", "{count} checks passed"

SHADOW_AGREED = "Shadow: nothing was posted. A person posted the same voucher, so the decision agrees:"
SHADOW_DISAGREED = (
	"Shadow: nothing was posted. A person posted another voucher, so the decision disagrees: {basis}"
)
SHADOW_PENDING = "Shadow: nothing was posted, and it is not compared yet: {basis}"
SHADOW_FRESH = "Shadow: nothing was posted, and it is not compared yet."
EXECUTED_BY_PERSON = "Executed, and it created:"
EXECUTED_ALONE = "Executed without a person, and it created:"
REVIEWS = {
	"Confirmed": "Confirmed by {person} on {moment}.",
	"Changed": "Changed by {person} on {moment}, with the own values {values}.",
	"Rejected": "Rejected by {person} on {moment}: {reason}",
}
UNDONE = "Undone by {person} on {moment}: {reason}"
SUPERSEDED = "A later evaluation of the document supersedes this decision:"
RULE_LABEL, RULE_LINK = "Rule:", "{title} ({key}, version {version})"
SUMMARY_SEPARATOR = " · "

DECISION, RULE = "Automation Decision", "Automation Rule"


@dataclass(frozen=True)
class Circumstances:
	"""What the site knows of a decision beyond its fields: the action of its rule, the rule's title, the names of
	the people who reviewed and undid it, and the later decision that supersedes it."""

	action: str | None = None
	rule_title: str | None = None
	reviewed_by: str | None = None
	undone_by: str | None = None
	superseded_by: str | None = None


def _stored(value: object) -> object:
	"""A JSON field as the core built it, or None when it does not read."""
	if not isinstance(value, str) or not value:
		return None
	try:
		return restore(json.loads(value))
	except ValueError, StoredValueError:
		return None


def _reasons(value: object) -> list[tuple[str, str]]:
	if not isinstance(value, list):
		return []
	return [
		(item["code"], item.get("detail") if isinstance(item.get("detail"), str) else "")
		for item in value
		if isinstance(item, Mapping) and isinstance(item.get("code"), str)
	]


def _attempt[T](call: Callable[[], object], kind: type[T]) -> T | None:
	"""What a pack's description gives, or None when it fails or gives something other than `kind`."""
	try:
		found = call()
	except Exception:
		return None
	return found if isinstance(found, kind) else None


class _Decision:
	"""What the presentation reads of one decision, gathered once."""

	def __init__(
		self,
		fields: Mapping[str, object],
		registry: Registry,
		formatter: Formatter,
		circumstances: Circumstances,
	) -> None:
		self.fields, self.registry, self.formatter, self.circumstances = (
			fields,
			registry,
			formatter,
			circumstances,
		)
		self.subject_type = str(fields.get("subject_type") or "")
		self.subject = str(fields.get("subject") or "")
		facts = _stored(fields.get("facts"))
		self.facts: Mapping[str, object] = facts if isinstance(facts, Mapping) else {}
		preview = _stored(fields.get("preview"))
		self.preview: Mapping[str, object] | None = preview if isinstance(preview, Mapping) else None
		self.reasons = _reasons(_stored(fields.get("reasons")))
		self.triggers: tuple[Trigger, ...] = registry.triggers_of(self.subject_type)
		self.action_name = circumstances.action or (self.preview or {}).get("action")
		self.labels = {fact.key: fact.label for fact in registry.facts()}
		self.document = self._document()
		self.proposal = self._proposal()

	def say(self, value: object) -> str:
		return text(value, self.formatter)

	def translated(self, source: str) -> str:
		return self.formatter.translate(source)

	def _document(self) -> DocumentView:
		for trigger in self.triggers:
			if trigger.describe is not None:
				view = _attempt(
					lambda trigger=trigger, facts=self.facts: trigger.describe(facts), DocumentView
				)
				if view is not None:
					return view
		declared = {
			fact.key: fact.label
			for trigger in self.triggers
			for provider in self.registry.fact_providers_for(trigger.name)
			for fact in provider.facts
		}
		rows = tuple(Row(label, self.facts[key]) for key, label in declared.items() if key in self.facts)
		rows += tuple(
			Row(key, _plain(value, self.formatter))
			for key, value in self.facts.items()
			if key not in declared
		)
		unknown = tuple(label for key, label in declared.items() if key not in self.facts)
		headline = Sentence(GENERIC_HEADLINE, {"doctype": Term(self.subject_type), "name": self.subject})
		return DocumentView(headline, rows, unknown, Summary(text=self.subject))

	def action(self):
		if not isinstance(self.action_name, str):
			return None
		try:
			return self.registry.action(self.action_name)
		except RegistryError:
			return None

	def _proposal(self) -> ProposalView | None:
		if self.preview is None:
			return None
		action, preview = self.action(), self.preview
		if action is not None and action.describe is not None:
			view = _attempt(lambda: action.describe(preview), ProposalView)
			if view is not None:
				return view
		name = self.action_name if isinstance(self.action_name, str) else None
		rows = tuple(Row(key, _plain(value, self.formatter)) for key, value in preview.items())
		return ProposalView(
			Sentence(GENERIC_PROPOSAL, {"action": name} if name else {}),
			VoucherView(Term(GENERIC_VOUCHER), rows),
		)

	def check(self, name: str):
		try:
			return self.registry.check(name)
		except RegistryError:
			return None

	def check_title(self, name: str) -> str:
		check = self.check(name)
		if check is not None and check.title:
			return self.translated(check.title)
		if name in CORE_CHECKS:
			return self.translated(CORE_CHECKS[name])
		return name

	def core_reason(self, code: str, detail: str) -> str:
		if code not in CORE_REASONS:
			return f"{code}: {detail}" if detail else code
		if code == "facts_unknown":
			value: object = self.fact_labels(detail)
		elif code in ("check_failed", "confirmation_needed"):
			value = self.check_title(detail)
		else:
			value = detail
		return render(Sentence(CORE_REASONS[code], {"detail": value}), self.formatter)

	def fact_labels(self, detail: str) -> tuple[object, ...]:
		keys = [key.strip() for key in detail.split(",") if key.strip()]
		return tuple(Term(self.labels[key]) if key in self.labels else key for key in keys)


def _plain(value: object, formatter: Formatter) -> object:
	"""A value of a preview or of facts that no pack describes, as something `text` shows."""
	if isinstance(value, Mapping):
		return "; ".join(f"{key}: {text(_plain(item, formatter), formatter)}" for key, item in value.items())
	if isinstance(value, list | tuple):
		return tuple(_plain(item, formatter) for item in value)
	return value


def _status(decision: _Decision) -> dict[str, str]:
	fields = decision.fields
	agreement = str(fields.get("shadow_agreement") or "Unknown")
	if fields.get("undone_at"):
		label, color = STATUS_UNDONE, "gray"
	elif fields.get("executed"):
		label, color = STATUS_EXECUTED, "green"
	elif fields.get("review"):
		label, color = str(fields["review"]), "blue"
	elif decision.circumstances.superseded_by:
		label, color = STATUS_SUPERSEDED, "gray"
	elif fields.get("mode") == "Shadow":
		shadow = Sentence(STATUS_SHADOW, {"agreement": Term(agreement)})
		return {"label": render(shadow, decision.formatter), "color": AGREEMENT_COLORS.get(agreement, "gray")}
	elif fields.get("outcome") == "None":
		label, color = STATUS_NONE, "gray"
	elif fields.get("mode") == "Proposal" and fields.get("outcome") in ("Proposal", "Candidate"):
		if fields["outcome"] == "Proposal":
			label, color = STATUS_OPEN, "orange"
		else:
			label, color = "Candidate", "orange"
	else:
		label, color = str(fields.get("outcome") or ""), "gray"
	return {"label": decision.translated(label), "color": color}


def _headline(decision: _Decision) -> list[str]:
	document = render(decision.document.headline, decision.formatter)
	if decision.proposal is not None:
		return [document, render(decision.proposal.headline, decision.formatter)]
	if (
		decision.fields.get("outcome") == "Candidate"
		and decision.reasons
		and decision.reasons[0][0] == "facts_unknown"
	):
		sentence = Sentence(CANDIDATE_HEADLINE, {"detail": decision.fact_labels(decision.reasons[0][1])})
		return [document, render(sentence, decision.formatter)]
	if decision.reasons:
		return [document, decision.core_reason(*decision.reasons[0])]
	return [document, decision.translated(NOTHING_PROPOSED)]


def _rows(decision: _Decision, rows: Sequence[Row]) -> list[dict[str, object]]:
	return [
		{"label": decision.translated(row.label), "value": cell(row.value, decision.formatter)}
		for row in rows
	]


def _document(decision: _Decision) -> dict[str, object]:
	view = decision.document
	unknown = ""
	if view.unknown:
		unknown = render(
			Sentence(NOT_KNOWN, {"facts": tuple(Term(label) for label in view.unknown)}), decision.formatter
		)
	return {
		"link": {"doctype": decision.subject_type, "name": decision.subject},
		"rows": _rows(decision, view.rows),
		"unknown": unknown,
	}


def _voucher(decision: _Decision, voucher: VoucherView) -> dict[str, object]:
	formatter = decision.formatter
	return {
		"title": decision.say(voucher.title),
		"rows": _rows(decision, voucher.rows),
		"lines": [
			{
				"account": cell(line.account, formatter),
				"debit": cell(line.debit, formatter),
				"credit": cell(line.credit, formatter),
				"party": cell(line.party, formatter),
			}
			for line in voucher.lines
		],
		"totals": None
		if voucher.totals is None
		else {"debit": cell(voucher.totals[0], formatter), "credit": cell(voucher.totals[1], formatter)},
		"remark": voucher.remark or "",
	}


def _proposal(decision: _Decision) -> dict[str, object]:
	view = decision.proposal
	if view is None:
		return {"voucher": None, "no_voucher": "", "why": []}
	return {
		"voucher": None if view.voucher is None else _voucher(decision, view.voucher),
		"no_voucher": "" if view.voucher is not None else render(view.headline, decision.formatter),
		"why": [render(item, decision.formatter) for item in view.why],
	}


def _check_text(decision: _Decision, name: str, code: str, detail: str) -> str:
	check = decision.check(name)
	if check is not None and check.explain is not None:
		sentence = _attempt(lambda: check.explain(code, detail), Sentence)
		if sentence is not None:
			return render(sentence, decision.formatter)
	if code in CORE_REASONS:
		return decision.core_reason(code, detail)
	return f"{code}: {detail}" if detail else code


def _not_evaluated(decision: _Decision) -> frozenset[str]:
	return decision.proposal.not_evaluated if decision.proposal is not None else frozenset()


def _checks(decision: _Decision, rows: Sequence[Mapping[str, object]]) -> dict[str, object]:
	groups: dict[str, list[dict[str, str]]] = {"failed": [], "not_evaluated": [], "passed": []}
	unchecked = _not_evaluated(decision)
	for row in rows:
		name = str(row.get("check_name") or "")
		item = {
			"name": name,
			"title": decision.check_title(name),
			"text": _check_text(
				decision, name, str(row.get("reason_code") or ""), str(row.get("detail") or "")
			),
		}
		group = "passed" if row.get("passed") else "not_evaluated" if name in unchecked else "failed"
		groups[group].append(item)
	count = len(groups["passed"])
	summary = ""
	if count:
		summary = (
			decision.translated(PASSED_ONE)
			if count == 1
			else render(Sentence(PASSED_MANY, {"count": count}), decision.formatter)
		)
	return groups | {"passed_summary": summary}


def _item(text: str, link: Mapping[str, object] | None = None) -> dict[str, object]:
	return {"text": text, "link": dict(link) if link else None}


def _link(doctype: object, name: object, label: str | None = None) -> dict[str, object] | None:
	if not isinstance(doctype, str) or not doctype or not isinstance(name, str) or not name:
		return None
	return {"doctype": doctype, "name": name, "label": label}


def _moment(value: object) -> object:
	return value if isinstance(value, datetime | date) else str(value or "")


def _reasons_happened(decision: _Decision) -> list[dict[str, object]]:
	unchecked = _not_evaluated(decision)
	items, failed = [], []
	for code, detail in decision.reasons:
		if code == "check_failed":
			if detail not in unchecked:
				failed.append(detail)
			continue
		items.append(_item(decision.core_reason(code, detail)))
	if len(failed) == 1:
		items.insert(0, _item(decision.core_reason("check_failed", failed[0])))
	elif failed:
		titles = tuple(decision.check_title(name) for name in failed)
		items.insert(0, _item(render(Sentence(CHECKS_FAILED, {"detail": titles}), decision.formatter)))
	return items


def _basis(decision: _Decision) -> object:
	"""The basis of a shadow comparison as the comparer of the trigger explains it, its code otherwise, or None."""
	basis_code = str(decision.fields.get("comparison_basis") or "")
	if not basis_code:
		return None
	basis: object = basis_code
	for trigger in decision.triggers:
		comparer = _attempt(lambda trigger=trigger: decision.registry.comparer_for(trigger.name), object)
		if comparer is not None and comparer.explain is not None:
			explained = _attempt(lambda comparer=comparer: comparer.explain(basis_code), Sentence)
			if explained is not None:
				basis = explained
	return basis


def _comparison(decision: _Decision) -> dict[str, object] | None:
	fields = decision.fields
	if fields.get("mode") != "Shadow":
		return None
	basis = _basis(decision)
	compared = _link(fields.get("compared_type"), fields.get("compared_document"))
	agreement = fields.get("shadow_agreement")
	formatter = decision.formatter
	if agreement == "Agreed":
		return _item(decision.translated(SHADOW_AGREED), compared)
	if agreement == "Disagreed":
		return _item(render(Sentence(SHADOW_DISAGREED, {"basis": basis}), formatter), compared)
	if basis is not None:
		return _item(render(Sentence(SHADOW_PENDING, {"basis": basis}), formatter))
	return _item(decision.translated(SHADOW_FRESH))


def _happened(decision: _Decision) -> list[dict[str, object]]:
	fields, circumstances, formatter = decision.fields, decision.circumstances, decision.formatter
	items = _reasons_happened(decision)
	comparison = _comparison(decision)
	if comparison is not None:
		items.append(comparison)
	if fields.get("executed"):
		created = EXECUTED_BY_PERSON if fields.get("review") else EXECUTED_ALONE
		items.append(
			_item(
				decision.translated(created), _link(fields.get("result_type"), fields.get("result_document"))
			)
		)
	review = fields.get("review")
	if review in REVIEWS:
		values = _stored(fields.get("review_values"))
		sentence = Sentence(
			REVIEWS[review],  # type: ignore[index]
			{
				"person": circumstances.reviewed_by or str(fields.get("reviewed_by") or ""),
				"moment": _moment(fields.get("reviewed_at")),
				"values": _plain(values, formatter) if isinstance(values, Mapping) else "",
				"reason": str(fields.get("review_reason") or ""),
			},
		)
		items.append(_item(render(sentence, formatter)))
	if fields.get("undone_at"):
		sentence = Sentence(
			UNDONE,
			{
				"person": circumstances.undone_by or str(fields.get("undone_by") or ""),
				"moment": _moment(fields.get("undone_at")),
				"reason": str(fields.get("undo_reason") or ""),
			},
		)
		items.append(_item(render(sentence, formatter)))
	if circumstances.superseded_by:
		items.append(_item(decision.translated(SUPERSEDED), _link(DECISION, circumstances.superseded_by)))
	rule = fields.get("rule")
	if isinstance(rule, str) and rule:
		label = render(
			Sentence(
				RULE_LINK,
				{
					"title": circumstances.rule_title or str(fields.get("rule_key") or rule),
					"key": str(fields.get("rule_key") or ""),
					"version": fields.get("rule_version"),
				},
			),
			formatter,
		)
		items.append(_item(decision.translated(RULE_LABEL), _link(RULE, rule, label)))
	return items


def _parameters(decision: _Decision) -> list[dict[str, str]]:
	action = decision.action()
	if action is None:
		return []
	return [
		{
			"name": parameter.key,
			"label": decision.translated(parameter.label),
			"text": decision.translated(parameter.help) if parameter.help else "",
		}
		for parameter in action.parameters
	]


def present(
	fields: Mapping[str, object],
	checks: Sequence[Mapping[str, object]],
	registry: Registry,
	formatter: Formatter,
	circumstances: Circumstances | None = None,
) -> dict[str, object]:
	"""The presentation of a stored decision for the person reading it."""
	decision = _Decision(fields, registry, formatter, circumstances or Circumstances())
	return {
		"status": _status(decision),
		"headline": _headline(decision),
		"document": _document(decision),
		"proposal": _proposal(decision),
		"checks": _checks(decision, checks),
		"happened": _happened(decision),
		"parameters": _parameters(decision),
	}


def summarise(
	fields: Mapping[str, object], registry: Registry, formatter: Formatter, rule_title: str | None
) -> dict[str, str]:
	"""What a row of the list of decisions shows: the date, the amount, the counterparty and a short text of the
	document, the title of the rule, and all of it in one line."""
	decision = _Decision(fields, registry, formatter, Circumstances())
	summary = decision.document.summary
	values = {"date": summary.day, "amount": summary.amount, "party": summary.party, "text": summary.text}
	parts = {key: decision.say(value) for key, value in values.items()}
	return {
		"name": str(fields.get("name") or ""),
		**parts,
		"rule": rule_title or str(fields.get("rule_key") or ""),
		"line": SUMMARY_SEPARATOR.join(part for part in parts.values() if part),
	}


def document_amount(fields: Mapping[str, object], registry: Registry) -> Money | None:
	"""The amount of the document a decision is about, with its currency, as the trigger describes it for the list of
	decisions (a withdrawal below zero), or None when the description names no amount."""
	amount = _Decision(fields, registry, Formatter(), Circumstances()).document.summary.amount
	if isinstance(amount, Money) and isinstance(amount.amount, Decimal) and amount.amount.is_finite():
		return amount
	if isinstance(amount, Decimal) and amount.is_finite():
		return Money(amount)
	return None


def proposal_headline(
	fields: Mapping[str, object], registry: Registry, formatter: Formatter, action: str | None = None
) -> str:
	"""What the action of a decision proposed, in one sentence, with the action of its rule where the site knows it;
	empty for a decision without a preview."""
	proposal = _Decision(fields, registry, formatter, Circumstances(action=action)).proposal
	return "" if proposal is None else render(proposal.headline, formatter)


def comparison_basis(fields: Mapping[str, object], registry: Registry, formatter: Formatter) -> str:
	"""The basis of the shadow comparison of a decision in the sentence the comparer gives, else its code; empty
	when it was not compared."""
	basis = _basis(_Decision(fields, registry, formatter, Circumstances()))
	return "" if basis is None else text(basis, formatter)


TEXTS = tuple(
	dict.fromkeys(
		(
			*CORE_REASONS.values(),
			CHECKS_FAILED,
			CANDIDATE_HEADLINE,
			NOTHING_PROPOSED,
			*CORE_CHECKS.values(),
			STATUS_UNDONE,
			STATUS_EXECUTED,
			STATUS_SUPERSEDED,
			STATUS_OPEN,
			STATUS_NONE,
			STATUS_SHADOW,
			GENERIC_HEADLINE,
			GENERIC_PROPOSAL,
			GENERIC_VOUCHER,
			NOT_KNOWN,
			PASSED_ONE,
			PASSED_MANY,
			SHADOW_AGREED,
			SHADOW_DISAGREED,
			SHADOW_PENDING,
			SHADOW_FRESH,
			EXECUTED_BY_PERSON,
			EXECUTED_ALONE,
			*REVIEWS.values(),
			UNDONE,
			SUPERSEDED,
			RULE_LABEL,
			RULE_LINK,
			"Yes",
			"No",
		)
	)
)
"""Every English text of the presentation, for the test of the translations. The words of the select fields it
shows (the outcome, the review, the agreement) are translated with the DocType."""
