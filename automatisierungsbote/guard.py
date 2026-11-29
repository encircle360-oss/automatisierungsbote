"""The guard of what only the app writes: decisions, and the state and mode of a rule.

The controllers of these DocTypes refuse every write unless it happens inside `writing()`, which only the code of
the app enters. The mark is an object of this module in the request's own `frappe.local`, so nothing a request
carries, neither a field nor a flag, can stand in for it; this holds for the desk, REST, `frappe.client.set_value`
and Data Import alike, and for the Administrator as for anyone else."""

from collections.abc import Iterator
from contextlib import contextmanager

import frappe

_MARK = object()
_ATTRIBUTE = "automatisierungsbote_writing"


@contextmanager
def writing() -> Iterator[None]:
	before = getattr(frappe.local, _ATTRIBUTE, None)
	setattr(frappe.local, _ATTRIBUTE, _MARK)
	try:
		yield
	finally:
		setattr(frappe.local, _ATTRIBUTE, before)


def is_writing() -> bool:
	return getattr(frappe.local, _ATTRIBUTE, None) is _MARK
