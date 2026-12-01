"""The documents pack: the chain from a file that arrives in the incoming folder to a purchase invoice.

The modules of the pack are values and functions without Frappe, except the adapters to the site (`intake_site`,
`documents_site`), which import Frappe inside their functions only. What the pack registers is declared in one
function per part of the chain and gathered in `declarations`, so that a part is added by naming its function there.
That is the intake (`intake`, `intake_site`): the trigger on a File that is inserted into the incoming folder and
the facts of the file and its bundle, and the questions about the document (`chain`, `chain_site`): its facts, the
template that reads its structure, which is followed by the template that assigns an account to each line, and the
blocks of both."""

from automatisierungsbote.core.registry import FactProvider, Registry, Trigger
from automatisierungsbote.packs.documents import (
	actions,
	chain,
	chain_site,
	document_facts,
	intake,
	intake_site,
	line_accounts,
	structure_templates,
	views,
)

NAME = "documents"
TITLE = intake.TITLE
TRIGGER = intake.TRIGGER
INTAKE_PROVIDER = "documents.intake"
DOCUMENT_PROVIDER = "documents.document"


def intake_declarations() -> tuple[object, ...]:
	"""The trigger on the insert of a File, whose company and date are computed, and the facts of the file and its
	bundle."""
	return (
		Trigger(
			TRIGGER,
			"File",
			"after_insert",
			intake_site.applies,
			company_of=intake_site.company_of,
			date_of=intake_site.date_of,
			missed=intake_site.missed,
			reroute=intake_site.routed_company,
			describe=views.describe_document,
		),
		FactProvider(INTAKE_PROVIDER, (TRIGGER,), intake.FACTS, intake_site.provide),
	)


def question_declarations() -> tuple[object, ...]:
	"""The facts of the document, the template that reads its structure with the template that follows it, and the
	context blocks of both, so that the dialog of the model setup shows the questions about a document."""
	structure = structure_templates.structure(chain_site.file_bytes, chain.then(chain_site.SiteReads()))
	return (
		FactProvider(DOCUMENT_PROVIDER, (TRIGGER,), document_facts.FACTS, chain_site.provide),
		structure,
		line_accounts.TEMPLATE,
		*structure_templates.CONTEXT_BLOCKS,
		*line_accounts.CONTEXT_BLOCKS,
	)


def action_declarations() -> tuple[object, ...]:
	"""The actions that draft the invoice, attach a document and file it away, their checks and the comparer."""
	return actions.declarations()


def declarations() -> tuple[object, ...]:
	return (*intake_declarations(), *question_declarations(), *action_declarations())


def register(registry: Registry) -> None:
	for declaration in declarations():
		registry.declare(declaration, pack=NAME)
