"""Shadow Comparison: the report reads the site in `automatisierungsbote.reports`; see docs/en/reports.md."""

from automatisierungsbote import reports


def execute(filters=None):
	return reports.shadow_comparison(filters)
