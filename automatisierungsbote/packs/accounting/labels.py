"""The example of a model step in the accounting pack: the kind of a bank row, as a label on its proposal.

The prompt template `bank.row_kind` asks a model to classify a bank row into one of a fixed set of kinds from its
text, its counterparty name and its bank transaction code; nothing else of the row is sent, and without a text the
question is not asked. The action `bank.label` only shows the label and a reason in its preview, for the person who
handles the proposal in the review queue: it posts nothing, so executing it is refused, there is nothing to undo,
and it is declared as not compared, so that its shadow decisions are never judged against what a person posted. A rule with the template and the action is a fallback: a rule with a model step yields to every rule without
one that matches, so it labels only the rows that no deterministic rule takes.

Nothing uses the template until a manager releases such a rule for a company whose settings allow model steps."""

from collections.abc import Mapping

from automatisierungsbote.core.questions import Classification
from automatisierungsbote.core.registry import PromptTemplate

ROW_KIND = "bank.row_kind"
LABEL = "bank.label"
KINDS = ("transfer", "invoice_payment", "fee", "interest", "tax_or_social_security", "wages", "other")
MEANINGS = {
	"transfer": "a transfer between two accounts of the same company",
	"invoice_payment": "the payment of an invoice, paid or received",
	"fee": "a fee of the bank or of a payment service",
	"interest": "interest, paid or received",
	"tax_or_social_security": "a payment to or from a tax office or a social security fund",
	"wages": "wages or salary paid to an employee",
	"other": "anything else, or a row whose kind cannot be told",
}
SENT = ("description", "counterparty_name", "bank_transaction_code")


class LabelOnly(Exception):
	"""The action of a label posts nothing: a person handles the row and rejects the proposal."""


def render(facts: Mapping[str, object]) -> str:
	"""The prompt: what each kind means and the facts sent, as plain lines."""
	kinds = "\n".join(f"- {kind}: {MEANINGS[kind]}" for kind in KINDS)
	return "\n".join(
		(
			"Classify one row of a company's bank statement by the kind of transaction it is.",
			"The kinds:",
			kinds,
			"The row:",
			f"Text: {facts.get('description') or 'unknown'}",
			f"Counterparty: {facts.get('counterparty_name') or 'unknown'}",
			f"Bank transaction code: {facts.get('bank_transaction_code') or 'unknown'}",
		)
	)


TITLE = "Kind of a bank row"
ACTION_TITLE = "Label of the row kind"
SUMMARY = "Shows the kind of the row on its proposal and posts nothing."
"""The name a person picks the action of the label by, and what it produces, for the rule sheet."""
TEMPLATE = PromptTemplate(
	ROW_KIND, 1, SENT, render, answer=Classification(KINDS), required=("description",), title=TITLE
)


def build(facts: Mapping[str, object], parameters: Mapping[str, object]) -> dict[str, object]:
	"""The preview of a label: the row, the kind the model step answered under the name the rule gives its answer,
	and why; never a posting."""
	rule = parameters.get("rule")
	answer_as = rule.get("answer_as") if isinstance(rule, Mapping) else None
	label = facts.get(answer_as) if isinstance(answer_as, str) else None
	known = label in KINDS
	return {
		"bank_transaction": facts.get("bank_transaction"),
		"label": label if known else None,
		"reason": "row_kind_classified" if known else "row_kind_unknown",
		"posting": None,
	}


def execute(preview: Mapping[str, object]) -> object:
	raise LabelOnly("a label posts nothing; handle the row by hand and reject the proposal")


def undo(reference: object, reason: str) -> object:
	raise LabelOnly("a label posted nothing, so there is nothing to undo")
