"""Makes the folders of the intake of documents on a site that had the app before they existed."""

from automatisierungsbote.packs.documents import intake_site


def execute():
	intake_site.ensure_folders()
