"""The documents pack: the chain from a file that arrives in the incoming folder to a purchase invoice.

The modules of the pack are values and functions without Frappe, except the adapters to the site (`intake_site`,
`documents_site`), which import Frappe inside their functions only. What the pack registers is declared in one
function per part of the chain and gathered in `declarations`, so that a part is added by naming its function there.
Today that is the intake (`intake`, `intake_site`): the trigger on a File that is inserted into the incoming folder
and the facts of the file and its bundle."""

from automatisierungsbote.core.registry import FactProvider, Registry, Trigger
from automatisierungsbote.packs.documents import intake, intake_site

NAME = "documents"
TITLE = intake.TITLE
TRIGGER = "documents.file_received"
INTAKE_PROVIDER = "documents.intake"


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
		),
		FactProvider(INTAKE_PROVIDER, (TRIGGER,), intake.FACTS, intake_site.provide),
	)


def declarations() -> tuple[object, ...]:
	return (*intake_declarations(),)


def register(registry: Registry) -> None:
	for declaration in declarations():
		registry.declare(declaration, pack=NAME)
