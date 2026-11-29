"""Who may be the acting user of a company: an enabled system user with the role of the engine that is neither the
Administrator nor the Guest."""

from unittest import TestCase

from automatisierungsbote.core.lifecycle import ENGINE
from automatisierungsbote.records.settings import AccountOfUser, acting_user_problem


def account(**changes) -> AccountOfUser:
	values = {
		"name": "automatisierungsbote@example.com",
		"enabled": True,
		"user_type": "System User",
		"roles": ("Accounts User", ENGINE),
	}
	return AccountOfUser(**(values | changes))


class ActingUserTest(TestCase):
	def test_an_enabled_system_user_with_the_engine_role_may_act(self):
		self.assertIsNone(acting_user_problem(account()))

	def test_refuses_with_the_first_problem_found(self):
		for changes, code in (
			({"name": "Administrator"}, "administrator_not_allowed"),
			({"name": "Guest"}, "administrator_not_allowed"),
			({"enabled": False}, "user_disabled"),
			({"user_type": "Website User"}, "not_a_system_user"),
			({"roles": ("Accounts User",)}, "engine_role_missing"),
		):
			with self.subTest(changes=changes):
				self.assertEqual(acting_user_problem(account(**changes)), code)

	def test_a_user_that_does_not_exist_is_refused(self):
		self.assertEqual(acting_user_problem(None), "user_missing")
