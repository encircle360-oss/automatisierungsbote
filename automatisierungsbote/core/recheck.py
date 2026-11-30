"""What the sweep does with an open decision once it has evaluated its document again without writing: whether the
new result differs in substance from the stored decision, and the reason a decision the sweep records names.

The substance of a decision is the part of its canonical content a person acts on:

- the outcome, the effective mode and whether it is executed;
- the rules it rests on, each with key, version and hash;
- the preview of the action as a whole, so the voucher with its accounts, amounts, sides, party, invoice and date,
  and whatever else the pack proposes;
- every check with its name, whether it passed, its reason code and detail;
- the reasons with code and detail, without the reason of the sweep itself;
- for a model step, the template, its version, whether the answer was valid and the facts it added.

Not part of it: the format, the document, the generation, the facts, and of a model step the model, the facts sent,
the question, the raw answer and the duration. So facts that change without changing the result, a stored
decision the sweep recorded, and the same amount written otherwise (`7.50` and `7.5`) are no change.

Both sides are compared in their canonical JSON, so that what is stored and what was just evaluated are read the
same way."""

import json
from collections.abc import Mapping
from dataclasses import replace

from automatisierungsbote.core.decision import Decision
from automatisierungsbote.core.results import Reason

SWEEP_REASON = "sweep_result_changed"
"""The reason a decision names when the sweep recorded it because the result of its document changed."""


def substance(content: Mapping[str, object]) -> dict[str, object]:
	"""The substance of the canonical content of a decision, read as JSON; raises KeyError or TypeError for a
	content that is not of that form."""
	call = content["model_call"]
	return {
		"outcome": content["outcome"],
		"mode": content["mode"],
		"execute": content["execute"],
		"rules": [
			{"key": ref["key"], "version": ref["version"], "hash": ref["hash"]} for ref in content["rules"]
		],  # type: ignore[attr-defined]
		"preview": content["preview"],
		"checks": [
			{"check": item["check"], "passed": item["passed"], "code": item["code"], "detail": item["detail"]}
			for item in content["checks"]  # type: ignore[attr-defined]
		],
		"reasons": [
			{"code": item["code"], "detail": item["detail"]}
			for item in content["reasons"]  # type: ignore[attr-defined]
			if item["code"] != SWEEP_REASON
		],
		"model_step": None
		if call is None
		else {
			"template": call["template"],  # type: ignore[index]
			"template_version": call["template_version"],  # type: ignore[index]
			"answer": call["answer"],  # type: ignore[index]
			"answer_facts": call["answer_facts"],  # type: ignore[index]
		},
	}


def differs(stored: object, fresh: Decision) -> bool | None:
	"""Whether a fresh evaluation differs in substance from the stored decision, given as its canonical JSON; None
	when the stored form cannot be read, which leaves the decision as it is for a person."""
	try:
		before = substance(json.loads(stored))  # type: ignore[arg-type]
	except TypeError, ValueError, KeyError:
		return None
	return before != substance(json.loads(fresh.canonical_json()))


def rechecked(decision: Decision) -> Decision:
	"""The decision as the sweep records it: the same, with the reason that the sweep evaluated it again because
	the result changed."""
	if any(reason.code == SWEEP_REASON for reason in decision.reasons):
		return decision
	return replace(decision, reasons=(*decision.reasons, Reason("sweep_result_changed")))
