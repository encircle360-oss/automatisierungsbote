"""Rolling back to a savepoint of the app when the database may have ended the transaction already.

On a deadlock, and on a conflict of snapshot isolation that Frappe reports as one (`frappe.QueryDeadlockError`),
MariaDB rolls back the whole transaction, its savepoints with it. Rolling back to one of them then fails because it
no longer exists, and that error would hide the one that ended the transaction. `rollback_to` rolls back to the
savepoint where it stands, and otherwise rolls back Frappe's side of the transaction too, which drops the callbacks
registered for its commit, and says so; the caller then stops what relied on the transaction instead of going on as
if the work before the savepoint were still there."""

import frappe

SAVEPOINT_MISSING = 1305
"""The error of MariaDB for a savepoint that does not exist (ER_SP_DOES_NOT_EXIST)."""


def rollback_to(save_point: str) -> bool:
	"""Rolls back to the savepoint and returns True; returns False when the database had ended the transaction and
	the savepoint with it, after rolling back Frappe's side of the transaction as well. Raises any other error."""
	try:
		frappe.db.rollback(save_point=save_point)
	except Exception as error:
		if getattr(error, "args", (None,))[:1] != (SAVEPOINT_MISSING,):
			raise
		frappe.db.rollback()
		return False
	return True
