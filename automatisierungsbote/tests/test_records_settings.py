"""Who may be the acting user of a company: an enabled system user with the role of the engine that is neither the
Administrator nor the Guest; whether a document is evaluated at all under the settings of its company; and which
Flow Model a model step may use and under which identity it is recorded."""

from datetime import date, datetime
from unittest import TestCase

from automatisierungsbote.core.lifecycle import ENGINE
from automatisierungsbote.records.settings import (
	AccountOfUser,
	acting_user_problem,
	model_identity,
	model_open_to,
	model_set_identity,
	scope_problem,
)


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


SETTINGS = {"evaluation_enabled": 1, "evaluate_from": date(2026, 1, 1)}


class ScopeTest(TestCase):
	def test_a_document_dated_on_or_after_the_start_of_a_company_that_evaluates_is_in_scope(self):
		for day in (date(2026, 1, 1), date(2026, 11, 3), datetime(2026, 1, 1, 0, 0)):
			with self.subTest(day=day):
				self.assertIsNone(scope_problem(SETTINGS, day))

	def test_why_a_document_is_not_evaluated(self):
		for settings, day, code in (
			(None, date(2026, 11, 3), "no_settings"),
			(SETTINGS | {"evaluation_enabled": 0}, date(2026, 11, 3), "evaluation_disabled"),
			(SETTINGS | {"evaluate_from": None}, date(2026, 11, 3), "no_start"),
			(SETTINGS | {"evaluate_from": "2026-01-01"}, date(2026, 11, 3), "no_start"),
			(SETTINGS, None, "no_date"),
			(SETTINGS, "2026-11-03", "no_date"),
			(SETTINGS, date(2025, 12, 31), "before_start"),
			(SETTINGS, datetime(2025, 12, 31, 23, 59), "before_start"),
		):
			with self.subTest(settings=settings, day=day):
				self.assertEqual(scope_problem(settings, day), code)


class ModelTest(TestCase):
	def test_a_model_is_recorded_by_its_title_and_its_model_id(self):
		self.assertEqual(
			model_identity("Example Model", "custom/example-model-1"),
			"Example Model (custom/example-model-1)",
		)
		for model_id in (None, "", "  "):
			with self.subTest(model_id=model_id):
				self.assertEqual(model_identity("Example Model", model_id), "Example Model")

	def test_the_models_of_a_company_are_recorded_as_a_set_and_one_model_as_it_always_was(self):
		first, second = "First Model (custom/first-1)", "Second Model (custom/second-1)"
		self.assertEqual(model_set_identity((first,)), first)
		self.assertEqual(model_set_identity((first, second)), f"{first} + {second}")
		self.assertEqual(model_set_identity((second, first)), model_set_identity((first, second)))
		self.assertEqual(model_set_identity((first, first)), first)
		self.assertEqual(model_set_identity((first, "", second)), model_set_identity((first, second)))
		self.assertEqual(model_set_identity(("", "")), "")
		self.assertEqual(model_set_identity(()), "")
		self.assertNotEqual(model_set_identity((first, second)), model_set_identity((first,)))

	def test_a_model_without_roles_is_open_to_every_user_and_one_with_roles_to_those_holding_one(self):
		self.assertTrue(model_open_to([], [ENGINE]))
		self.assertTrue(model_open_to(["Accounts User", ENGINE], [ENGINE]))
		self.assertFalse(model_open_to(["Accounts Manager"], [ENGINE, "Accounts User"]))
		self.assertFalse(model_open_to(["Accounts Manager"], []))
		self.assertFalse(model_open_to(["Accounts Manager"], ["System Manager"]))
