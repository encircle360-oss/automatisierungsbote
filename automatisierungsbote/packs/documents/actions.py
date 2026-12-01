"""What the documents pack declares of its actions: the three actions, their checks and the comparer. The previews and
the checks are pure (`plans.py`, `checks.py`, `comparison.py`); what the actions do on a site is `actions_site.py`.

- `documents.draft_invoice` makes a draft purchase invoice from the settled record and the lines that were assigned,
  with the original and the record attached, and submits it only in the mode Automatic when every check passed.
- `documents.attach_to_invoice` attaches a document seen before to the invoice that exists, or proposes the tax case
  of a credit note of the tax alone at the invoice it names; it changes no invoice.
- `documents.file_away` moves what is no invoice out of the intake with its reason and books nothing.

The comparer tells the engine what a person did with the file: a draft submitted as proposed agrees, one corrected
disagrees with every field that differs."""

from automatisierungsbote.core.registry import Action, Comparer, Draft, Parameter, ParameterType
from automatisierungsbote.packs.documents import actions_site, checks, comparison, intake, plans, views

COMPARER = "documents.compared"
TITLES = {
	plans.DRAFT_INVOICE: "Draft a purchase invoice from a document",
	plans.ATTACH_TO_INVOICE: "Attach a document to an invoice that exists",
	plans.FILE_AWAY: "File a document away",
}
PARAMETERS = (
	Parameter(
		"post_on_receipt",
		ParameterType.CHECK,
		"Post on the day the document arrived",
		"Otherwise the posting date is the date of the document.",
	),
	Parameter(
		"proposal_only",
		ParameterType.CHECK,
		"Only propose",
		"A person always confirms what the rule makes: the rule never acts on its own, whatever its mode.",
	),
	Parameter(
		"reverse_charge_rate",
		ParameterType.NUMBER,
		"Rate of the reverse charge",
		"The German rate in percent at which a reverse charge adds and deducts the tax; the document prints none. 19 if empty.",
	),
	Parameter(
		"uom",
		ParameterType.TEXT,
		"Unit of measure",
		"The unit of measure of every item of the invoice, where the document gives none; Nos if empty.",
	),
)
TEXTS = (*TITLES.values(), *(text for item in PARAMETERS for text in (item.label, item.help)))


def declarations() -> tuple[object, ...]:
	"""The actions, the checks and the comparer."""
	return (
		Action(
			plans.DRAFT_INVOICE,
			plans.invoice,
			actions_site.draft_invoice,
			actions_site.undo_invoice,
			parameters=PARAMETERS,
			title=TITLES[plans.DRAFT_INVOICE],
			describe=views.describe_invoice,
			draft=Draft(actions_site.prepare, actions_site.submit, actions_site.discard),
		),
		Action(
			plans.ATTACH_TO_INVOICE,
			plans.attachment,
			actions_site.attach_to_invoice,
			actions_site.undo_attachment,
			title=TITLES[plans.ATTACH_TO_INVOICE],
			describe=views.describe_attachment,
		),
		Action(
			plans.FILE_AWAY,
			plans.filing,
			actions_site.file_away,
			actions_site.undo_filing,
			title=TITLES[plans.FILE_AWAY],
			describe=views.describe_filing,
		),
		*checks.declarations(),
		Comparer(
			COMPARER,
			intake.TRIGGER,
			actions_site.compare,
			explain=comparison.explain,
			compare_draft=actions_site.compare_draft,
		),
	)
