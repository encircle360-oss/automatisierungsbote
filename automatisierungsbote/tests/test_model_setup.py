"""The setup of the model questions of a company on a site: a save of the settings counts the version of each question
whose setup changed and never takes the version from the client; the dialog is read and applied only by whoever may
change the settings; a name the app no longer has is reported and kept, never an error; the lists learn which setups
changed lately; and a trial is started only by that person and for a question the app has."""

import json

import frappe
from frappe.tests import IntegrationTestCase

from automatisierungsbote import model_setup
from automatisierungsbote.core.setups import FORMAT
from automatisierungsbote.packs.accounting.choice_template import CANDIDATE_CHOICE
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import COMPANY, as_user, user

setUpModule, tearDownModule = helpers.site_guard()

SETTINGS = "Automation Company Settings"
BANK_COMPANY = "bank_company"


def stored(**entry) -> str:
	return json.dumps({"format": FORMAT, "questions": {CANDIDATE_CHOICE: entry}})


def entry_of(value: str, template: str = CANDIDATE_CHOICE) -> dict:
	return json.loads(value)["questions"][template]


class ModelSetupTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def save(self, value: str | None):
		doc = frappe.get_doc(SETTINGS, COMPANY)
		doc.model_setup = value
		doc.save(ignore_permissions=True)
		return frappe.get_doc(SETTINGS, COMPANY).model_setup


class VersionTest(ModelSetupTestCase):
	def test_a_new_setup_is_version_one_and_dated(self):
		value = self.save(stored(text="Weigh the age of invoices."))
		entry = entry_of(value)
		self.assertEqual(
			(entry["version"], entry["text"], entry["mode"]), (1, "Weigh the age of invoices.", "extend")
		)
		self.assertTrue(entry["changed_at"])

	def test_the_version_counts_up_only_when_the_setup_changes(self):
		first = entry_of(self.save(stored(text="One.")))
		again = entry_of(self.save(stored(text=" One. ")))
		self.assertEqual((again["version"], again["changed_at"]), (first["version"], first["changed_at"]))
		changed = entry_of(self.save(stored(text="Two.")))
		self.assertEqual(changed["version"], first["version"] + 1)
		blocks = entry_of(self.save(stored(text="Two.", blocks={BANK_COMPANY: False})))
		self.assertEqual(blocks["version"], changed["version"] + 1)

	def test_what_the_client_says_of_the_version_is_not_taken(self):
		entry = entry_of(self.save(stored(text="One.", version=99, changed_at="1999-01-01 00:00:00")))
		self.assertEqual(entry["version"], 1)
		self.assertNotEqual(entry["changed_at"], "1999-01-01 00:00:00")

	def test_a_value_that_is_no_setup_is_refused(self):
		for value in ("{", "[]", stored(mode="replace"), stored(blocks={BANK_COMPANY: "yes"})):
			with self.subTest(value=value), self.assertRaises(frappe.ValidationError):
				self.save(value)

	def test_a_question_or_a_block_the_app_does_not_have_is_kept_and_no_error(self):
		value = json.dumps(
			{
				"format": FORMAT,
				"questions": {
					CANDIDATE_CHOICE: {"blocks": {"bank_gone": True}, "text": "Mine."},
					"gone.kind": {"text": "Another."},
				},
			}
		)
		saved = self.save(value)
		self.assertIn("bank_gone", entry_of(saved)["blocks"])
		self.assertEqual(entry_of(saved, "gone.kind")["version"], 1)

	def test_nothing_stored_stays_nothing(self):
		self.assertFalse(self.save(None))
		self.assertFalse(self.save("  "))


class DialogTest(ModelSetupTestCase):
	def test_the_manager_reads_the_questions_with_their_blocks(self):
		with as_user(user("manager")):
			data = model_setup.editor(COMPANY)
		bank = next(item for item in data["questions"] if item["template"] == CANDIDATE_CHOICE)
		blocks = {block["name"]: block for block in bank["blocks"]}
		self.assertTrue(blocks["bank_row"]["required"] and blocks["bank_row"]["on"])
		self.assertTrue(blocks[BANK_COMPANY]["on"] and not blocks[BANK_COMPANY]["required"])
		self.assertEqual((bank["version"], bank["text"], bank["mode"]), (0, "", "extend"))
		self.assertIn("A wrong choice costs", bank["guidance"])
		self.assertEqual((data["models"], data["problem"]), (1, None))
		self.assertEqual((bank["automatic"], bank["notice"]), (0, "none"))

	def test_the_dialog_shows_the_value_of_the_form_as_it_stands(self):
		with as_user(user("manager")):
			data = model_setup.editor(COMPANY, stored(text="Mine.", blocks={BANK_COMPANY: False}, version=3))
		bank = next(item for item in data["questions"] if item["template"] == CANDIDATE_CHOICE)
		self.assertEqual((bank["text"], bank["version"]), ("Mine.", 3))
		self.assertFalse(next(b for b in bank["blocks"] if b["name"] == BANK_COMPANY)["on"])

	def test_only_whoever_may_change_the_settings_reads_or_applies_the_dialog(self):
		for key in ("reviewer", "plain", "accounts_manager", "system_manager", "engine"):
			with self.subTest(user=key), as_user(user(key)):
				with self.assertRaises(frappe.PermissionError):
					model_setup.editor(COMPANY)
				with self.assertRaises(frappe.PermissionError):
					model_setup.apply(COMPANY, None, "[]")

	def test_the_rows_of_the_dialog_make_the_deviations_from_the_defaults(self):
		blocks = [block["name"] for block in self.bank()["blocks"]]
		with as_user(user("manager")):
			same = model_setup.apply(
				COMPANY,
				None,
				[{"template": CANDIDATE_CHOICE, "text": "", "mode": "extend", "blocks": blocks}],
			)
			changed = model_setup.apply(
				COMPANY,
				None,
				[
					{
						"template": CANDIDATE_CHOICE,
						"text": "Mine.",
						"mode": "replace",
						"blocks": [name for name in blocks if name != BANK_COMPANY],
					}
				],
			)
		self.assertEqual(same["value"], "")
		entry = entry_of(changed["value"])
		self.assertEqual(
			(entry["text"], entry["mode"], entry["blocks"]), ("Mine.", "replace", {BANK_COMPANY: False})
		)

	def test_a_row_for_a_question_that_does_not_exist_or_cannot_be_read_is_refused(self):
		with as_user(user("manager")):
			for rows in (
				'[{"template": "gone.kind"}]',
				"{}",
				[{"template": CANDIDATE_CHOICE, "mode": "replace"}],
			):
				with self.subTest(rows=rows), self.assertRaises(frappe.ValidationError):
					model_setup.apply(COMPANY, None, rows)

	def bank(self) -> dict:
		with as_user(user("manager")):
			data = model_setup.editor(COMPANY)
		return next(item for item in data["questions"] if item["template"] == CANDIDATE_CHOICE)


class ListsTest(ModelSetupTestCase):
	def test_a_lately_changed_setup_is_shown_without_its_text(self):
		self.save(stored(text="Secret words."))
		with as_user(user("reviewer")):
			changes = model_setup.recent_changes()
		found = [
			item for item in changes if item["template"] == CANDIDATE_CHOICE and item["company"] == COMPANY
		]
		self.assertEqual(len(found), 1)
		self.assertEqual((found[0]["version"], found[0]["since"]), (1, 0))
		self.assertNotIn("Secret words.", json.dumps(changes))

	def test_whoever_may_not_read_the_settings_sees_nothing(self):
		self.save(stored(text="Mine."))
		with as_user(user("plain")):
			self.assertEqual(model_setup.recent_changes(), [])


class TrialTest(ModelSetupTestCase):
	def row(self, **changes) -> dict:
		return {"template": CANDIDATE_CHOICE, "text": "", "mode": "extend", "blocks": []} | changes

	def test_only_whoever_may_change_the_settings_starts_a_trial(self):
		with as_user(user("reviewer")), self.assertRaises(frappe.PermissionError):
			model_setup.try_latest(COMPANY, self.row())

	def test_a_question_the_app_does_not_have_is_refused(self):
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			model_setup.try_latest(COMPANY, self.row(template="gone.kind"))

	def test_a_trial_needs_the_model_of_the_company(self):
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			model_setup.try_latest(COMPANY, self.row())

	def test_nobody_reads_a_trial_that_is_not_theirs(self):
		model_setup._keep("abc", {"state": "done", "user": user("manager"), "rows": []})
		with as_user(user("manager")):
			self.assertEqual(model_setup.trial_result("abc")["state"], "done")
		with as_user(user("reviewer")), self.assertRaises(frappe.ValidationError):
			model_setup.trial_result("abc")
		with as_user(user("manager")), self.assertRaises(frappe.ValidationError):
			model_setup.trial_result("missing")
