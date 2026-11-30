"""Rule Register: the report reads the site in `automatisierungsbote.reports`; see docs/en/reports.md."""

from automatisierungsbote import reports


def execute(filters=None):
	return reports.rule_register(filters)
