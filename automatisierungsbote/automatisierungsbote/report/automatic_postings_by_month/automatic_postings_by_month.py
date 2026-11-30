"""Automatic Postings by Month: the report reads the site in `automatisierungsbote.reports`; see docs/en/reports.md."""

from automatisierungsbote import reports


def execute(filters=None):
	return reports.automatic_postings(filters)
