"""The decision record of the core as the fields of the decision log (Automation Decision), and what is read back.

A decision is stored as it is: its facts, preview and reasons as canonical JSON, its checks as rows, its model call
as fields. The rule it rests on is named by key, version and hash when it rests on exactly one rule; a decision on
several rules (several match, or a candidate of several) names them in its reasons and links none.

The canonical JSON of the core and its digest are stored with the decision, and they hold every rule it rests on;
`verify_stored` checks the digest and that every field the decision was made with still says what the canonical
form says. What a person or the app did with the decision afterwards (executed, reviewed, undone, compared) is not
part of it.

What a person may still do with a decision follows from its fields alone: only an open proposal is confirmed,
changed or rejected, a candidate is only rejected, and only an executed decision that is not undone is undone.
A shadow decision that was not executed gets one comparison with what was done; another result later is refused
unless the document it was compared with is gone (cancelled or deleted). What may be done with a proposal also
depends on the other decisions about its document: only the latest evaluation is handled, and nothing more is
executed for a document while an executed decision about it stands.

A document is evaluated again in a new generation, one above the highest it has, and only while no executed
decision about it stands. The sweep evaluates it again by itself only while its latest decision is open: nothing was
ever executed for the document, no person handled the decision, it is not certain, and it has no model step."""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from automatisierungsbote.core.canonical import canonical_json
from automatisierungsbote.core.decision import Decision
from automatisierungsbote.core.gate import GateSubject, ShadowRecord
from automatisierungsbote.core.lifecycle import Mode
from automatisierungsbote.core.outcome import Outcome
from automatisierungsbote.records.values import AGREEMENTS, ANSWERS, MODES, OUTCOMES, to_stored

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
		"canonical_json": decision.canonical_json(),
		"digest": decision.digest(),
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
	"""The record the hit-rate gate reads of a shadow decision: the rule key and hash and the model step it rests on, and
	the time of its creation, which the site keeps in its own timezone."""
	template = row.get("prompt_template") or None
	subject = GateSubject(
		rule_key=row["rule_key"],  # type: ignore[arg-type]
		rule_hash=row["rule_hash"],  # type: ignore[arg-type]
		template=template,  # type: ignore[arg-type]
		template_version=row.get("template_version") if template else None,  # type: ignore[arg-type]
		model=row.get("model") if template else None,  # type: ignore[arg-type]
	)
	created: datetime = row["creation"]  # type: ignore[assignment]
	if agreed is None:
		agreed = {stored: value for value, stored in AGREEMENTS.items()}.get(row.get("shadow_agreement"))  # type: ignore[arg-type]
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


def recheck_problem(fields: Mapping[str, object], rows: Iterable[Mapping[str, object]]) -> str | None:
	"""Why the sweep does not evaluate the document of a decision again, or None when the decision is open: the
	latest of its document (`rows`, which may hold the decision itself), nothing executed for the document, also
	nothing undone since, not handled by a person, not certain, without a model step, and not a proposal left by an
	execution that failed, which is never tried again."""
	others = [row for row in rows if row.get("name") != fields.get("name")]
	if any(int(row["generation"]) > int(fields["generation"]) for row in others):  # type: ignore[call-overload]
		return "superseded"
	if fields.get("executed") or any(row.get("executed") for row in others):
		return "subject_executed"
	if fields.get("review"):
		return "reviewed"
	if fields.get("outcome") == OUTCOMES[Outcome.CERTAIN]:
		return "certain"
	if fields.get("prompt_template"):
		return "model_step"
	if "execution_failed" in _reason_codes(fields.get("reasons")):
		return "execution_failed"
	return None


def _reason_codes(value: object) -> set[str]:
	"""The codes of the reasons of a decision as the log stores them; none for a value of another form."""
	try:
		items = json.loads(value) if isinstance(value, str) else None
	except ValueError:
		return set()
	if not isinstance(items, list):
		return set()
	return {item.get("code") for item in items if isinstance(item, Mapping)}  # type: ignore[misc]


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


@dataclass(frozen=True)
class IntegrityProblem:
	"""What does not hold of a stored decision: a code the desk translates and the field it is about."""

	code: str
	field: str = ""


# The fields a decision is made with, in the order they are checked; what happens to it later is not among them.
MADE_WITH = (
	"subject_type",
	"subject",
	"generation",
	"outcome",
	"mode",
	"rule_key",
	"rule_version",
	"rule_hash",
	"facts",
	"preview",
	"reasons",
	"prompt_template",
	"template_version",
	"model",
	"model_answer",
	"duration_ms",
	"facts_sent",
	"raw_answer",
)


def _dump(value: object) -> str:
	return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _expected(content: Mapping) -> tuple[dict[str, object], list[dict[str, object]]]:
	"""The fields and check rows a decision with this canonical content is stored with."""
	rules = content["rules"]
	single = rules[0] if len(rules) == 1 else None
	call = content["model_call"]
	fields = {
		"subject_type": content["subject"]["document_type"],
		"subject": content["subject"]["name"],
		"generation": content["generation"],
		"outcome": to_stored(OUTCOMES, content["outcome"]),
		"mode": to_stored(MODES, content["mode"]),
		"rule_key": single["key"] if single else None,
		"rule_version": single["version"] if single else None,
		"rule_hash": single["hash"] if single else None,
		"facts": _dump(content["facts"]),
		"preview": None if content["preview"] is None else _dump(content["preview"]),
		"reasons": _dump(content["reasons"]),
		"prompt_template": call["template"] if call else None,
		"template_version": call["template_version"] if call else None,
		"model": call["model"] if call else None,
		"model_answer": to_stored(ANSWERS, call["answer"]) if call else None,
		"duration_ms": call["duration_ms"] if call else None,
		"facts_sent": _dump(call["facts_sent"]) if call else None,
		"raw_answer": call["raw_answer"] if call else None,
	}
	rows = [
		{
			"check_name": item["check"],
			"passed": int(item["passed"]),
			"reason_code": item["code"],
			"detail": item["detail"],
		}
		for item in content["checks"]
	]
	return fields, rows


def _same(stored: object, expected: object) -> bool:
	"""An empty field reads back as nothing, a number field without a value as 0."""
	if expected is None:
		return stored in (None, "", 0)
	return stored == expected


def verify_stored(
	fields: Mapping[str, object], rows: Sequence[Mapping[str, object]]
) -> tuple[IntegrityProblem, ...]:
	"""Whether a stored decision is as it was made: its digest is the SHA-256 of its canonical JSON, and every field
	and check row it was made with says what the canonical form says. Empty when it holds."""
	text, digest = fields.get("canonical_json"), fields.get("digest")
	if not isinstance(text, str) or not text or not isinstance(digest, str) or not digest:
		return (IntegrityProblem("canonical_missing"),)
	problems = []
	if hashlib.sha256(text.encode("utf-8")).hexdigest() != digest:
		problems.append(IntegrityProblem("digest_mismatch"))
	try:
		expected, expected_rows = _expected(json.loads(text))
	except ValueError, TypeError, KeyError, IndexError:
		return (*problems, IntegrityProblem("canonical_invalid"))
	problems += [
		IntegrityProblem("field_differs", name)
		for name in MADE_WITH
		if not _same(fields.get(name), expected[name])
	]
	found_rows = [
		{key: row.get(key) for key in ("check_name", "passed", "reason_code", "detail")} for row in rows
	]
	if [{key: row[key] or "" for key in row} for row in found_rows] != [
		{key: row[key] or "" for key in row} for row in expected_rows
	]:
		problems.append(IntegrityProblem("field_differs", "checks"))
	return tuple(problems)


def comparison_problem(
	fields: Mapping[str, object],
	agreed: bool,
	basis: str,
	compared: tuple[str, str] | None,
	*,
	previous_gone: bool = False,
) -> str | None:
	"""Why a shadow comparison cannot be recorded on a decision, "unchanged" when it is the one recorded already, or
	None. A decision is compared when it was made in shadow and not executed, once: another result is refused unless
	the document it was compared with is gone (`previous_gone`)."""
	if fields.get("mode") != MODES[Mode.SHADOW]:
		return "not_in_shadow"
	if fields.get("executed"):
		return "already_executed"
	current = fields.get("shadow_agreement")
	if current in (None, "", AGREEMENTS[None]):
		return None
	recorded = (
		current,
		fields.get("comparison_basis"),
		fields.get("compared_type"),
		fields.get("compared_document"),
	)
	asked = (AGREEMENTS[agreed], basis, *(compared or (None, None)))
	if recorded == asked:
		return "unchanged"
	return None if previous_gone else "already_compared"


def withdrawal_problem(fields: Mapping[str, object], *, previous_gone: bool) -> str | None:
	"""Why the comparison of a shadow decision cannot be withdrawn, "unchanged" when it has none, or None. It is
	withdrawn, so that the decision is compared again, only once the document it was compared with is gone."""
	if fields.get("mode") != MODES[Mode.SHADOW]:
		return "not_in_shadow"
	if fields.get("executed"):
		return "already_executed"
	if fields.get("shadow_agreement") in (None, "", AGREEMENTS[None]):
		return "unchanged"
	return None if previous_gone else "already_compared"


def latest_after(rows: Iterable[Mapping[str, object]], generation: int) -> str | None:
	"""The name of the latest evaluation of a document after the given one, or None while there is none."""
	later = [
		row
		for row in rows
		if isinstance(row.get("generation"), int) and row["generation"] > generation  # type: ignore[operator]
	]
	return str(max(later, key=lambda row: row["generation"])["name"]) if later else None  # type: ignore[arg-type,return-value]
