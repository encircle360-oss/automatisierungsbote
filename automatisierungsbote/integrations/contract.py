"""Interface 1 to the reconciliation workbench of Bankbote, as values: the description of the provider, a refusal, the
names of the rows a call asks for, what a person may do with a proposal, the rule version it rests on, a proposal as
the workbench reads it, taken from the presentation of the decision (`records.presentation.present`), and the answer
for a proposal that cannot be shown. Without Frappe; the provider
(`integrations.bankbote`) reads the site and translates. The contract is described in docs/en/bankbote-interface.md:
within interface 1 a result only ever gains keys."""

from collections.abc import Mapping, Sequence

APP = "automatisierungsbote"
INTERFACE = 1
FUNCTIONS = ("confirm", "describe", "proposals", "record_manual", "record_undo", "reject", "rule_draft")
"""The functions the provider offers. Within interface 1 a function may be added; `describe` lists them, so that a
consumer knows without probing."""
ROW_LIMIT = 200
"""The most rows one call of `proposals` asks for."""
GROUPS = ("failed", "not_evaluated", "passed")
"""The groups of the checks of a proposal."""
PROPOSAL_KEYS = (
	"decision",
	"bank_transaction",
	"generation",
	"rule",
	"preview_digest",
	"shown",
	"headline",
	"voucher",
	"no_voucher",
	"reasons",
	"reason_items",
	"notes",
	"checks",
	"actions",
)
"""The keys of a proposal in the answer of `proposals`, also of one that cannot be shown."""
NOT_SHOWN = "proposal_not_shown"
"""The reason code of the actions of a proposal that cannot be shown."""
REASONS = frozenset(
	{
		"invalid_input",
		"too_many_rows",
		"role_missing",
		"decision_not_found",
		"not_a_proposal",
		"already_reviewed",
		"already_executed",
		"no_preview",
		"no_single_rule",
		"superseded",
		"subject_handled",
		"preview_changed",
		"rule_not_released",
		"confirmation_failed",
		"reason_missing",
		"row_not_found",
		"row_not_writable",
		"result_invalid",
		"voucher_not_found",
		"voucher_not_on_row",
		"shown_invalid",
		"voucher_still_on_row",
		"not_recorded_by_hand",
		"recorded_meanwhile",
		"rule_draft_refused",
		"no_trigger",
		"no_action",
		"rule_not_permitted",
		"draft_invalid",
		NOT_SHOWN,
	}
)
"""Every reason code a refusal of interface 1 carries."""


def description(version: str) -> dict[str, object]:
	"""What `describe` answers: the app, its version, the interface it speaks and the functions it offers."""
	return {"app": APP, "version": version, "interface": INTERFACE, "functions": list(FUNCTIONS)}


def refusal(reason: str, message: str) -> dict[str, object]:
	"""A refusal: its code and the sentence that says what is wrong and what to do."""
	return {"ok": False, "reason": reason, "message": message}


def row_names(value: object) -> tuple[list[str], str | None]:
	"""The names of the rows a call asks for, once each in their order, and None; or no names and the reason code
	when the call asks for more than ROW_LIMIT or gives anything but a list of names."""
	if not isinstance(value, list | tuple) or not all(
		isinstance(name, str) and name.strip() for name in value
	):
		return [], "invalid_input"
	if len(value) > ROW_LIMIT:
		return [], "too_many_rows"
	return list(dict.fromkeys(name.strip() for name in value)), None


def permission(reason: str | None, message: str | None) -> dict[str, object]:
	"""Whether a person may do something with a proposal, and if not, the reason code and its sentence."""
	return {"allowed": reason is None, "reason": reason, "message": message}


def confirm_reason(*, reviewing: bool, problem: str | None, released: bool) -> str | None:
	"""Why the person may not confirm an open proposal, or None: without a role that handles proposals; for what the
	decision itself lacks (`problem`, such as `no_single_rule`); or because its rule is no longer released."""
	if not reviewing:
		return "role_missing"
	return problem or (None if released else "rule_not_released")


def _string(value: object) -> str:
	return value if isinstance(value, str) else ""


def rule_view(rule: Mapping[str, object] | None) -> dict[str, object]:
	"""The rule version a proposal rests on: the name of its document, its key, version and title. Empty, with the
	version 0, for a proposal on which several rules match; where the document of the rule is gone, what the decision
	stored of it."""
	rule = rule or {}
	version = rule.get("version")
	return {
		"name": _string(rule.get("name")),
		"key": _string(rule.get("key")),
		"version": version if isinstance(version, int) and not isinstance(version, bool) else 0,
		"title": _string(rule.get("title")),
	}


def not_shown(decision: str, bank_transaction: str, message: str) -> dict[str, object]:
	"""The answer for an open proposal that cannot be shown, in the shape of a proposal: `shown` false, the sentence
	`message` as its headline and as why there is no voucher, nothing else to read, and both actions closed with the
	reason `proposal_not_shown`, since a person decides only on what was shown."""
	closed = permission(NOT_SHOWN, message)
	return {
		"decision": decision,
		"bank_transaction": bank_transaction,
		"generation": 0,
		"rule": rule_view(None),
		"preview_digest": None,
		"shown": False,
		"headline": [message, ""],
		"voucher": None,
		"no_voucher": message,
		"reasons": [],
		"reason_items": [],
		"notes": [],
		"checks": {group: [] for group in GROUPS},
		"actions": {"confirm": closed, "reject": dict(closed)},
	}


def _text(cell: object) -> str:
	if isinstance(cell, Mapping) and isinstance(cell.get("text"), str):
		return cell["text"]
	return ""


def _voucher(view: Mapping[str, object] | None) -> dict[str, object] | None:
	if view is None:
		return None
	totals = view.get("totals")
	return {
		"title": view["title"],
		"rows": [{"label": row["label"], "value": _text(row["value"])} for row in view["rows"]],  # type: ignore[attr-defined]
		"lines": [
			{part: _text(line[part]) for part in ("account", "debit", "credit", "party")}
			for line in view["lines"]  # type: ignore[attr-defined]
		],
		"totals": None
		if not isinstance(totals, Mapping)
		else {"debit": _text(totals["debit"]), "credit": _text(totals["credit"])},
		"remark": view.get("remark") or "",
	}


def _checks(groups: Mapping[str, Sequence[Mapping[str, object]]]) -> dict[str, list[dict[str, object]]]:
	return {
		group: [
			{"name": item["name"], "title": item["title"], "text": item["text"]} for item in groups[group]
		]
		for group in GROUPS
	}


def _reason_items(proposal: Mapping) -> list[dict[str, str]]:
	"""Each reason with whether it speaks for the proposal (`passed`), against it (`failed`) or is a note (`info`)."""
	states = list(proposal.get("why_states") or ())
	return [
		{"text": text, "state": states[index] if index < len(states) else "info"}
		for index, text in enumerate(proposal["why"])
	]


def proposal_view(presented: Mapping[str, object]) -> dict[str, object]:
	"""A proposal as the workbench reads it, in the language of the person: the headline in two sentences, the
	voucher with its rows and its lines in debit and credit or None with the sentence why there is none, the reasons
	of the rule, as sentences and again each with its state, the notes why a person decides, and the checks in
	groups."""
	proposal: Mapping = presented["proposal"]  # type: ignore[assignment]
	happened: Sequence[Mapping] = presented["happened"]  # type: ignore[assignment]
	return {
		"headline": list(presented["headline"]),  # type: ignore[call-overload]
		"voucher": _voucher(proposal["voucher"]),
		"no_voucher": proposal["no_voucher"],
		"reasons": list(proposal["why"]),
		"reason_items": _reason_items(proposal),
		"notes": [item["text"] for item in happened if item.get("link") is None],
		"checks": _checks(presented["checks"]),  # type: ignore[arg-type]
	}
