"""The decision record of the core as the fields of the decision log (Automation Decision), and what is read back.

A decision is stored as it is: its facts, preview and reasons as canonical JSON, its checks as rows, its model call
as fields. The rule it rests on is named by key, version and hash when it rests on exactly one rule; a decision on
several rules (several match, or a candidate of several) names them in its reasons and links none.

What a person may still do with a decision follows from its fields alone: only an open proposal is confirmed,
changed or rejected, a candidate is only rejected, and only an executed decision that is not undone is undone. What
may be done with a proposal also depends on the other decisions about its document: only the latest evaluation is
handled, and nothing more is executed for a document while an executed decision about it stands.

A document is evaluated again in a new generation, one above the highest it has, and only while no executed
decision about it stands."""

from collections.abc import Iterable, Mapping
from datetime import datetime
from zoneinfo import ZoneInfo

from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.core.decision import Decision
from automatisierungsbote.core.gate import GateSubject, ShadowRecord
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.outcome import Outcome
from automatisierungsbote.records.values import ANSWERS, MODES, OUTCOMES, to_stored

PROPOSAL = OUTCOMES[Outcome.PROPOSAL]
CANDIDATE = OUTCOMES[Outcome.CANDIDATE]
PROPOSAL_MODE = MODES[Mode.PROPOSAL]


def decision_fields(decision: Decision) -> dict[str, object]:
	"""The fields of the decision log for a decision, without its company and its link to the rule document."""
	single = decision.rules[0] if len(decision.rules) == 1 else None
	call = decision.model_call
	return {
		"subject_type": decision.subject.document_type,
		"subject": decision.subject.name,
		"generation": decision.generation,
		"outcome": to_stored(OUTCOMES, decision.outcome),
		"mode": to_stored(MODES, decision.mode),
		"executed": int(decision.execute),
		"rule_key": single.key if single else None,
		"rule_version": single.version if single else None,
		"rule_hash": single.hash if single else None,
		"facts": canonical_json(decision.facts),
		"preview": None if decision.preview is None else canonical_json(decision.preview),
		"reasons": canonical_json(
			[{"code": reason.code, "detail": reason.detail} for reason in decision.reasons]
		),
		"prompt_template": call.template if call else None,
		"template_version": call.template_version if call else None,
		"model": call.model if call else None,
		"model_answer": to_stored(ANSWERS, call.answer) if call else None,
		"duration_ms": call.duration_ms if call else None,
		"facts_sent": canonical_json(call.facts_sent) if call else None,
		"raw_answer": call.raw_answer if call else None,
	}


def check_rows(decision: Decision) -> list[dict[str, object]]:
	"""One row of Automation Decision Check per check result, in the order of the decision."""
	return [
		{
			"check_name": result.check,
			"passed": int(result.passed),
			"reason_code": result.reason.code,
			"detail": result.reason.detail,
		}
		for result in decision.checks
	]


def document_reference(value: object) -> tuple[str, str]:
	"""The document type and name of what an action created, from the mapping {"doctype", "name"} or a pair that
	`execute` returns; raises ValueError for anything else."""
	if isinstance(value, Mapping):
		value = (value.get("doctype"), value.get("name"))
	if (
		isinstance(value, tuple)
		and len(value) == 2
		and all(isinstance(part, str) and part.strip() for part in value)
	):
		return value[0], value[1]
	raise ValueError("reference_invalid")


def shadow_record(
	row: Mapping[str, object], *, checks_passed: bool, timezone: str, agreed: bool | None = None
) -> ShadowRecord:
	"""The record the hit-rate gate reads of a shadow decision: the rule hash and the model step it rests on, and
	the time of its creation, which the site keeps in its own timezone."""
	template = row.get("prompt_template") or None
	subject = GateSubject(
		rule_hash=row["rule_hash"],  # type: ignore[arg-type]
		template=template,  # type: ignore[arg-type]
		template_version=row.get("template_version") if template else None,  # type: ignore[arg-type]
		model=row.get("model") if template else None,  # type: ignore[arg-type]
	)
	created: datetime = row["creation"]  # type: ignore[assignment]
	return ShadowRecord(
		subject, created.replace(tzinfo=ZoneInfo(timezone)), checks_passed=checks_passed, agreed=agreed
	)


def _open_problem(fields: Mapping[str, object], outcomes: tuple[str, ...]) -> str | None:
	if fields.get("outcome") not in outcomes or fields.get("mode") != PROPOSAL_MODE:
		return "not_a_proposal"
	if fields.get("review"):
		return "already_reviewed"
	if fields.get("executed"):
		return "already_executed"
	return None


def confirm_problem(fields: Mapping[str, object]) -> str | None:
	"""Why a person may not confirm or change a decision, or None: it must be an open proposal with a preview of
	its action and exactly one rule."""
	problem = _open_problem(fields, (PROPOSAL,))
	if problem:
		return problem
	if not fields.get("preview"):
		return "no_preview"
	if not fields.get("rule"):
		return "no_single_rule"
	return None


def reject_problem(fields: Mapping[str, object]) -> str | None:
	"""Why a person may not reject a decision, or None: it must be an open proposal or candidate."""
	return _open_problem(fields, (PROPOSAL, CANDIDATE))


def undo_problem(fields: Mapping[str, object]) -> str | None:
	"""Why a decision cannot be undone, or None: it must be executed, name what it created, and not be undone."""
	if not fields.get("executed"):
		return "not_executed"
	if not fields.get("result_document"):
		return "no_result"
	if fields.get("undone_at"):
		return "already_undone"
	return None


def _standing(row: Mapping[str, object]) -> bool:
	"""Whether a decision was executed and not undone."""
	return bool(row.get("executed")) and not row.get("undone_at")


def next_generation(rows: Iterable[Mapping[str, object]]) -> int:
	"""The generation of the next evaluation of a document: one above the highest of its decisions, 1 for the
	first."""
	return max((int(row["generation"]) for row in rows), default=0) + 1  # type: ignore[call-overload]


def reevaluation_problem(rows: Iterable[Mapping[str, object]]) -> str | None:
	"""Why a document may not be evaluated again, or None: an executed decision about it that is not undone."""
	return "executed_not_undone" if any(_standing(row) for row in rows) else None


def subject_problem(fields: Mapping[str, object], rows: Iterable[Mapping[str, object]]) -> str | None:
	"""Why a proposal may not be executed on account of the other decisions about its document (`rows`, which may
	hold the proposal itself), or None: a later evaluation supersedes it, or another decision was executed and is
	not undone."""
	others = [row for row in rows if row.get("name") != fields.get("name")]
	if any(int(row["generation"]) > int(fields["generation"]) for row in others):  # type: ignore[call-overload]
		return "superseded"
	if any(_standing(row) for row in others):
		return "subject_handled"
	return None
