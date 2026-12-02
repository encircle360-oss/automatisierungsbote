"""The methods the front end calls, called through the HTTP layer with the verb the front end sends, not as Python
functions: the dialog of Model Setup, the trial, the note above the lists, the value picker of the rule conditions and
the upload of documents. A refusal of the verb is Frappe's "Not permitted" before the function runs, which a call of
the function cannot show. `test_request_verbs.py` reads the verbs from the sources; this one proves the server
accepts them."""

import io
import json

from frappe.tests import IntegrationTestCase

from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.helpers import COMPANY, user

setUpModule, tearDownModule = helpers.site_guard()

BASE = "/api/method/automatisierungsbote."
REFUSED = "Not permitted"


class VerbTestCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		helpers.make_data()

	def send(self, verb: str, method: str, who: str = "manager", **arguments):
		token = helpers.api_token(user(who))
		if verb == "GET":
			return helpers.request("GET", BASE + method, token, query_string=arguments)
		return helpers.request("POST", BASE + method, token, data=arguments)

	def assertAccepted(self, response):
		"""The verb was accepted: the function ran, and answered or refused for its own reasons."""
		self.assertNotIn(REFUSED, response.text)
		self.assertNotEqual(response.status, 405)


class ModelSetupVerbsTest(VerbTestCase):
	def test_the_dialog_reads_and_applies_with_post(self):
		read = self.send("POST", "model_setup.editor", company=COMPANY)
		self.assertEqual(read.status, 200)
		self.assertTrue(read.json["message"]["questions"])
		rows = json.dumps([{"template": "bank.candidate_choice", "text": "", "mode": "extend", "blocks": []}])
		applied = self.send("POST", "model_setup.apply", company=COMPANY, current="", rows=rows)
		self.assertEqual(applied.status, 200)
		self.assertIn("value", applied.json["message"])

	def test_the_trial_starts_with_post_and_is_polled_with_get(self):
		row = json.dumps({"template": "bank.candidate_choice", "text": "", "mode": "extend", "blocks": []})
		started = self.send("POST", "model_setup.try_latest", company=COMPANY, row=row, count=5)
		self.assertAccepted(started)
		polled = self.send("GET", "model_setup.trial_result", key="missing")
		self.assertAccepted(polled)
		self.assertEqual(polled.status, 417)

	def test_the_note_above_the_lists_is_read_with_get(self):
		for key in ("manager", "reviewer"):
			with self.subTest(user=key):
				response = self.send("GET", "model_setup.recent_changes", who=key)
				self.assertEqual(response.status, 200)
				self.assertIsInstance(response.json["message"], list)

	def test_what_changes_something_is_refused_with_get(self):
		for method, arguments in (
			("model_setup.apply", {"company": COMPANY, "current": "", "rows": "[]"}),
			("model_setup.try_latest", {"company": COMPANY, "row": "{}"}),
			("rules.change_state", {"rule": "none", "change": "suspend"}),
			("rules.change_mode", {"rule": "none", "mode": "Shadow"}),
			("rules.amend", {"rule": "none"}),
		):
			with self.subTest(method=method):
				response = self.send("GET", method, **arguments)
				self.assertEqual(response.status, 403)
				self.assertIn(REFUSED, response.text)


class PickerAndUploadVerbsTest(VerbTestCase):
	def test_the_value_picker_of_the_conditions_reads_and_applies_with_post(self):
		arguments = {
			"trigger": "bank.transaction_submitted",
			"fact": "counterparty_name",
			"company": COMPANY,
			"operator": "equals",
		}
		self.assertAccepted(self.send("POST", "rules.observed_values", **arguments))
		self.assertAccepted(self.send("POST", "rules.apply_observed", values="[]", **arguments))

	def test_the_upload_of_documents_is_a_post_with_files(self):
		token = helpers.api_token(user("accounts_manager"))
		response = helpers.request(
			"POST",
			BASE + "documents_upload.upload_documents",
			token,
			data={"company": COMPANY, "files": (io.BytesIO(b"%PDF-1.4"), "invoice.pdf")},
		)
		self.assertAccepted(response)
		refused = helpers.request(
			"GET", BASE + "documents_upload.upload_documents", token, query_string={"company": COMPANY}
		)
		self.assertEqual(refused.status, 403)
		self.assertIn(REFUSED, refused.text)

	def test_the_calls_of_the_forms_that_the_scripts_send_by_default_are_accepted(self):
		for method, arguments in (
			("decisions.open_proposal_count", {}),
			("rules.rule_options", {}),
			(
				"automatisierungsbote.automatisierungsbote.doctype.automation_company_settings."
				"automation_company_settings.model_options",
				{},
			),
		):
			with self.subTest(method=method):
				name = (
					method if method.startswith("automatisierungsbote.") else f"automatisierungsbote.{method}"
				)
				response = helpers.request(
					"POST", f"/api/method/{name}", helpers.api_token(user("manager")), data=arguments
				)
				self.assertAccepted(response)
