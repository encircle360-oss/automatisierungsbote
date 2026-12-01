"""The setup of the model questions of a company on the site: what the dialog of the settings shows and applies, what
a save of the settings does to the version of a setup, which setups changed lately (for the lists), and the trial of a
setup on the latest cases.

The pure parts are `core.setups` (what is stored), `core.context` (what a setup is) and `core.trial` (asking a case
again and comparing); this module reads and writes the site. Only whoever may change the settings of the company edits
a setup or runs a trial; the dialog and the trial refuse anyone else, and the lists show nothing but the version, the
day and a count.

A trial is a background job on the long queue. It asks the model for each of the latest decided cases of a question
from the facts the decision stored, executes nothing and records no decision; its progress and result live in the
cache for a while, for the person who started it only. It costs one call for each case, reading and model."""

import json
import uuid
from collections.abc import Mapping

import frappe
from frappe import _
from frappe.utils import add_days, now_datetime

from automatisierungsbote import flow_adapter, messages, site_registry
from automatisierungsbote.core.jobs import LONG_QUEUE, job_limits, model_seconds
from automatisierungsbote.core.registry import ContextBlock, Kind, PromptTemplate, Registry
from automatisierungsbote.core.setups import (
	FORMAT,
	Entry,
	Parsed,
	SetupError,
	bump,
	dump,
	notice,
	parse,
	ticks,
	unknown,
)
from automatisierungsbote.core.trial import MAX_CASES, calls, clamp, run_case
from automatisierungsbote.records.trial import old_from_json

SETTINGS = "Automation Company Settings"
DECISION = "Automation Decision"
RULE = "Automation Rule"
JOB = "automatisierungsbote.model_setup.run_trial"
TRIAL_KEY = "automatisierungsbote:trial:{key}"
TRIAL_SECONDS = 86400
"""How long the progress and the result of a trial stay in the cache."""
RECENT_DAYS = 90
"""How long after its change a setup is shown as changed in the lists."""
READ_FACTOR = 4
"""How many more decisions than cases a trial reads, for the cases of which a later decision stands for the same
document."""


def questions(registry: Registry) -> dict[str, PromptTemplate]:
	"""The prompt templates whose setup the operator can change, by name."""
	return {
		name: registry.prompt_template(name)
		for name in registry.names(Kind.PROMPT_TEMPLATE)
		if registry.prompt_template(name).takes_setup
	}


def _blocks(registry: Registry, template: PromptTemplate) -> dict[str, ContextBlock]:
	return registry.blocks_of(template.name)


def _known(registry: Registry) -> dict[str, tuple[ContextBlock, ...]]:
	return {
		name: tuple(_blocks(registry, template).values()) for name, template in questions(registry).items()
	}


def _document(company: object):
	"""The settings document of the company, or a new one for it, so that the permissions on the company apply as when
	the form is saved."""
	if not isinstance(company, str) or not company.strip():
		raise frappe.PermissionError
	if frappe.db.exists(SETTINGS, company):
		return frappe.get_doc(SETTINGS, company)
	document = frappe.new_doc(SETTINGS)
	document.company = company
	return document


def require_writer(company: object) -> str:
	"""Refuses, without saying why, anyone who may not change the settings of the company."""
	if not frappe.has_permission(SETTINGS, "write", doc=_document(company)):
		raise frappe.PermissionError
	return company  # type: ignore[return-value]


def _stored(company: str) -> str | None:
	return frappe.db.get_value(SETTINGS, company, "model_setup")


def _models(company: str) -> int:
	from automatisierungsbote.automatisierungsbote.doctype.automation_company_settings.automation_company_settings import (
		second_model_of,
	)

	return 2 if second_model_of(company) else 1


def _problem(parsed: Parsed) -> str | None:
	if parsed.whole:
		return _(messages.MODEL_SETUP_UNREADABLE)
	if parsed.broken:
		return _(messages.MODEL_SETUP_ENTRY_INVALID).format(", ".join(sorted(parsed.broken)))
	return None


# The form of the settings


def prepare(doc) -> None:
	"""Called when the settings are validated: reads the value of Model Setup strictly, counts the version of each
	question whose setup changed, and writes the value back in its canonical form. The version and the date of a change are
	the server's; what the client says of them is not taken. What names a question or a block that the app no longer
	has is kept and reported, never an error."""
	value = doc.get("model_setup")
	if not value or not str(value).strip():
		doc.model_setup = None
		return
	after = parse(value)
	problem = _problem(after)
	if problem:
		frappe.throw(problem)
	before = parse(doc.get_doc_before_save().get("model_setup") if doc.get_doc_before_save() else None)
	doc.model_setup = dump(bump(before.entries, after.entries, str(now_datetime()))) or None
	gone = unknown(after.entries, _known(site_registry.registry()))
	if gone:
		frappe.msgprint(_(messages.MODEL_SETUP_GONE).format(", ".join(gone)), indicator="orange")


# The dialog


def _block_form(block: ContextBlock, on: bool) -> dict:
	return {
		"name": block.name,
		"title": _(block.title),
		"required": block.required,
		"default": block.default,
		"on": on,
	}


def automatic_rules(company: str, template: str) -> int:
	"""How many released rules of the company in the mode Automatic ask the question: a change of its setup applies
	to their next cases at once."""
	from automatisierungsbote.core.lifecycle import Mode, RuleState
	from automatisierungsbote.records.values import MODES, STATES

	return frappe.db.count(
		RULE,
		{
			"company": company,
			"prompt_template": template,
			"docstatus": 1,
			"state": STATES[RuleState.RELEASED],
			"mode": MODES[Mode.AUTOMATIC],
		},
	)


def _question_form(
	template: PromptTemplate, blocks: Mapping[str, ContextBlock], entry: Entry, company: str
) -> dict:
	resolved = entry.resolve(blocks.values())
	automatic = automatic_rules(company, template.name)
	return {
		"automatic": automatic,
		"notice": str(notice(automatic, entry)),
		"template": template.name,
		"title": _(template.title or template.name),
		"guidance": template.guidance,
		"text": entry.text,
		"mode": str(entry.mode),
		"version": entry.version,
		"changed_at": entry.changed_at,
		"blocks": [_block_form(block, block.name in resolved.setup.blocks) for block in blocks.values()],
		"ignored": list(resolved.ignored),
		"readings": len(template.effective_readings()),
	}


@frappe.whitelist()
def editor(company: str, model_setup: str | None = None) -> dict:
	"""What the dialog of Model Setup shows: for each question the shipped guidance, the text and mode of the operator,
	the blocks with what is on and what is required, the version, and what the stored value names that the app no
	longer has. `model_setup` is the value of the form as it stands, saved or not; without it the saved value."""
	require_writer(company)
	registry = site_registry.registry()
	parsed = parse(model_setup if model_setup is not None else _stored(company))
	problem = _problem(parsed)
	found = []
	for name, template in questions(registry).items():
		blocks = _blocks(registry, template)
		try:
			entry = parsed.entry(name)
		except SetupError:
			entry = Entry()
		found.append(_question_form(template, blocks, entry, company))
	return {
		"questions": found,
		"problem": problem,
		"gone": list(unknown(parsed.entries, _known(registry))),
		"models": _models(company),
		"maximum": MAX_CASES,
	}


def _entries(registry: Registry, current: Parsed, values: object) -> dict[str, Entry]:
	"""The entries the dialog made: for each question its text, its mode and the deviations its ticks make from the
	defaults. What a later package stores beside is kept from the current value; the version is not taken from the
	client."""
	rows = frappe.parse_json(values) if isinstance(values, str) else values
	if not isinstance(rows, list):
		frappe.throw(_(messages.MODEL_SETUP_UNREADABLE))
	known = questions(registry)
	entries = dict(current.entries)
	for row in rows:
		name = row.get("template") if isinstance(row, dict) else None
		if name not in known:
			frappe.throw(_(messages.MODEL_SETUP_NO_QUESTION).format(name))
		old = current.entries.get(name, Entry())
		entries[name] = _from_row(known[name], _blocks(registry, known[name]), row, old)
	return entries


def _from_row(template: PromptTemplate, blocks: Mapping[str, ContextBlock], row: dict, old: Entry) -> Entry:
	try:
		return Entry(
			text=row.get("text") or "",
			mode=row.get("mode") or "extend",
			blocks=ticks(blocks.values(), row.get("blocks") or []),
			version=old.version,
			changed_at=old.changed_at,
			extra=old.extra,
		)
	except SetupError as error:
		frappe.throw(_(messages.MODEL_SETUP_ENTRY_INVALID).format(f"{template.name}: {error}"))
	raise AssertionError  # pragma: no cover


@frappe.whitelist(methods=["POST"])
def apply(company: str, current: str | None, rows: str | list) -> dict:
	"""The value of the field Model Setup that the rows of the dialog make; it saves nothing, the form does, and
	counts the versions then."""
	require_writer(company)
	registry = site_registry.registry()
	parsed = parse(current)
	problem = _problem(parsed)
	if problem:
		frappe.throw(problem)
	entries = _entries(registry, parsed, rows)
	return {"value": dump(entries)}


# What changed lately, for the lists


@frappe.whitelist()
def recent_changes(company: str | None = None) -> list[dict]:
	"""The setups that changed lately in the companies whose settings the person may read: the question, the version,
	the day and how many decisions of the question were made since; never the text. Whoever may not read the settings
	sees nothing."""
	if not frappe.has_permission(SETTINGS, "read"):
		return []
	registry = site_registry.registry()
	titles = {name: template.title or name for name, template in questions(registry).items()}
	since = str(add_days(now_datetime(), -RECENT_DAYS))
	filters = {"company": company} if company else {}
	found = []
	for row in frappe.get_list(SETTINGS, filters=filters, fields=["company", "model_setup"], limit=0):
		parsed = parse(row.model_setup)
		for name, entry in sorted(parsed.entries.items()):
			if name not in titles or entry.version < 1 or not entry.changed_at or entry.changed_at < since:
				continue
			count = frappe.db.count(
				DECISION,
				{"company": row.company, "prompt_template": name, "creation": [">=", entry.changed_at]},
			)
			found.append(
				{
					"company": row.company,
					"template": name,
					"title": _(titles[name]),
					"version": entry.version,
					"changed_at": entry.changed_at,
					"since": count,
				}
			)
	return found


# The trial


def _booked(row, later: Mapping[str, str]) -> str:
	if row.result_document:
		return f"{row.result_type} {row.result_document}"
	if row.compared_document:
		return f"{row.compared_type} {row.compared_document}"
	return later.get(f"{row.subject_type}:{row.subject}", "")


def _latest(company: str, template: str, count: int) -> list:
	"""The latest decision of each of the latest documents that were asked the question, newest first."""
	rows = frappe.get_all(
		DECISION,
		filters={"company": company, "prompt_template": template},
		fields=[
			"name",
			"subject_type",
			"subject",
			"rule",
			"result_type",
			"result_document",
			"compared_type",
			"compared_document",
			"canonical_json",
		],
		order_by="creation desc",
		limit=count * READ_FACTOR,
	)
	seen: set[tuple[str, str]] = set()
	chosen = []
	for row in rows:
		key = (row.subject_type, row.subject)
		if key in seen:
			continue
		seen.add(key)
		chosen.append(row)
		if len(chosen) == count:
			break
	return chosen


def _later_results(rows: list) -> dict[str, str]:
	"""What a later decision about the document of a row booked, where the decision itself booked nothing."""
	found: dict[str, str] = {}
	for row in rows:
		if row.result_document or row.compared_document:
			continue
		later = frappe.get_all(
			DECISION,
			filters={
				"subject_type": row.subject_type,
				"subject": row.subject,
				"result_document": ["is", "set"],
				"undone_at": ["is", "not set"],
			},
			fields=["result_type", "result_document"],
			order_by="generation desc",
			limit=1,
		)
		if later:
			found[f"{row.subject_type}:{row.subject}"] = f"{later[0].result_type} {later[0].result_document}"
	return found


def _entry_of(registry: Registry, template: PromptTemplate, company: str, row: object) -> Entry:
	"""The entry that is tried: the one the dialog shows, as it stands."""
	current = parse(_stored(company))
	entries = _entries(registry, current, [row])
	return entries[template.name]


@frappe.whitelist(methods=["POST"])
def try_latest(company: str, row: str | dict, count: int | str | None = None) -> dict:
	"""Starts a trial of the setup of one question, as the dialog shows it, on the latest decided cases: a background
	job on the long queue, which asks the model and executes nothing. Returns the key to poll and the number of model
	calls it may make."""
	require_writer(company)
	values = frappe.parse_json(row) if isinstance(row, str) else row
	registry = site_registry.registry()
	known = questions(registry)
	name = values.get("template") if isinstance(values, dict) else None
	if name not in known:
		frappe.throw(_(messages.MODEL_SETUP_NO_QUESTION).format(name))
	template = known[name]
	entry = _entry_of(registry, template, company, values)
	from automatisierungsbote.automatisierungsbote.doctype.automation_company_settings.automation_company_settings import (
		model_of,
	)

	if not model_of(company):
		frappe.throw(_(messages.TRIAL_NO_MODEL))
	cases = clamp(count)
	models = _models(company)
	readings = len(template.effective_readings())
	key = uuid.uuid4().hex
	_keep(key, {"state": "queued", "user": frappe.session.user, "template": name, "rows": []})
	timeout = job_limits(model_seconds(template.timeout_seconds, readings * cases, models))[1]
	frappe.enqueue(
		JOB,
		queue=LONG_QUEUE,
		timeout=timeout,
		key=key,
		company=company,
		template=name,
		entry=json.dumps(entry.form()),
		cases=cases,
		user=frappe.session.user,
	)
	return {"key": key, "calls": calls(cases, readings, models), "cases": cases}


def _keep(key: str, value: dict) -> None:
	frappe.cache.set_value(TRIAL_KEY.format(key=key), value, expires_in_sec=TRIAL_SECONDS)


def _kept(key: str) -> dict | None:
	return frappe.cache.get_value(TRIAL_KEY.format(key=key), use_local_cache=False)


@frappe.whitelist()
def trial_result(key: str) -> dict:
	"""How far a trial is and what it found so far, for the person who started it only."""
	found = _kept(key) if isinstance(key, str) else None
	if not found or found.get("user") != frappe.session.user:
		frappe.throw(_(messages.TRIAL_NOT_FOUND))
	return found


def _line(result) -> dict:
	return {
		"decision": result.name,
		"old": result.old_answer,
		"new": result.new_answer,
		"reason": result.new_reason,
		"booked": result.booked,
		"unavailable": list(result.unavailable),
		"same": result.same,
		"old_version": result.old_setup_version,
		"calls": result.calls,
	}


def run_trial(key: str, company: str, template: str, entry: str, cases: int, user: str) -> None:
	"""The job of a trial: asks each of the latest decided cases of the question again with the setup that is tried and
	keeps the result of each case as it comes. It executes nothing and writes no decision; a failure is kept as the
	state of the trial, with its class and without anything of the cases."""
	state = _kept(key) or {"user": user, "template": template, "rows": []}
	try:
		registry = site_registry.registry()
		question = registry.prompt_template(template)
		blocks = _blocks(registry, question)
		found = parse(json.dumps({"format": FORMAT, "questions": {template: json.loads(entry)}}))
		setup = found.entry(template).resolve(blocks.values()).setup
		models = _asking(company)
		rows = _latest(company, template, cases)
		later = _later_results(rows)
		state.update(state="running", total=len(rows))
		_keep(key, state)
		for row in rows:
			answer_as = frappe.db.get_value(RULE, row.rule, "answer_as") if row.rule else None
			old = old_from_json(row.name, row.canonical_json, _booked(row, later))
			if old is None or not answer_as:
				state["rows"].append(_line_skipped(row.name))
			else:
				state["rows"].append(_line(run_case(question, blocks, setup, old, models, answer_as)))
			_keep(key, state)
		_mark_tried(company, template, entry)
		state["state"] = "done"
	except Exception as error:
		state.update(state="failed", error=type(error).__name__)
	_keep(key, state)


def _mark_tried(company: str, template: str, tried: str) -> None:
	"""Notes that a trial ran for the saved version of the question when the setup that was tried is the saved one;
	a trial of an edit that is not saved says nothing about the saved version. Written without touching the
	modification of the settings, and without counting a version."""
	stored = parse(_stored(company))
	try:
		saved = stored.entry(template)
	except SetupError:
		return
	probe = parse(json.dumps({"format": FORMAT, "questions": {template: json.loads(tried)}})).entry(template)
	if saved.version < 1 or not saved.same_content(probe):
		return
	entries = dict(stored.entries)
	entries[template] = Entry(
		saved.text, saved.mode, saved.blocks, saved.version, saved.changed_at, saved.extra, saved.version
	)
	frappe.db.set_value(SETTINGS, company, "model_setup", dump(entries), update_modified=False)


def _line_skipped(name: str) -> dict:
	return {
		"decision": name,
		"old": "",
		"new": "",
		"reason": "not_repeatable",
		"booked": "",
		"unavailable": [],
		"same": False,
		"old_version": None,
		"calls": 0,
	}


def _asking(company: str) -> list:
	"""The models of the company, each with the function that asks it as the acting user of the company."""
	from functools import partial

	from automatisierungsbote.automatisierungsbote.doctype.automation_company_settings.automation_company_settings import (
		acting_user,
		model_of,
		second_model_of,
	)

	user = acting_user(company)
	asking = []
	for model in (model_of(company), second_model_of(company)):
		if model:
			asking.append((flow_adapter.identity(model), partial(flow_adapter.ask, model, user)))
	return asking
