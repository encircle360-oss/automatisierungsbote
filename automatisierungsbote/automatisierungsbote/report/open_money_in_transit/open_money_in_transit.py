"""Open Money in Transit: the report reads the site in `automatisierungsbote.reports`; see docs/en/reports.md."""

from automatisierungsbote import reports


def execute(filters=None):
	return reports.open_money_in_transit(filters)
