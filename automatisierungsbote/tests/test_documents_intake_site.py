"""The intake of documents on a site: the folders of the file manager, the trigger on a File inserted into them with
its computed company and date, a bundle that is one case, a file whose company is not known, the sweep, the clean
decision of a file for which no rule exists, and the upload from the list of Purchase Invoices.

Every file here is invented. No job reaches a queue: the tests replace frappe.enqueue and run the job themselves."""

import json
from types import SimpleNamespace
from unittest import mock

import frappe
from frappe.utils import getdate, nowdate

from automatisierungsbote import documents_upload, engine, site_registry
from automatisierungsbote.core.registry import build
from automatisierungsbote.packs import documents
from automatisierungsbote.packs.documents import intake, intake_site
from automatisierungsbote.tests import documents_files as invented
from automatisierungsbote.tests import helpers
from automatisierungsbote.tests.test_engine import MARKER, SETTINGS, EngineTestCase

FILE = "File"
DECISION = "Automation Decision"
ISOLATION = "intake_test"
OWN = "own company"
INVOICE = invented.cii()
PDF = invented.pdf(["Rechnung RE-2026-0042 Beispiel Handel GmbH"])


def make_file(name: str, folder: str, content: bytes = PDF, **values) -> str:
	return (
		frappe.get_doc(
			{
				"doctype": FILE,
				"file_name": name,
				"content": content,
				"is_private": 1,
				"folder": folder,
				**values,
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


class Upload:
	def __init__(self, filename: str, content: bytes):
		self.filename = filename
		self.stream = SimpleNamespace(
			read=lambda limit=-1, content=content: content[:limit] if limit >= 0 else content
		)


class Files:
	def __init__(self, *uploads: Upload):
		self.uploads = list(uploads)

	def getlist(self, key: str) -> list[Upload]:
		return self.uploads if key == "files" else []


class IntakeTestCase(EngineTestCase):
	"""A company of its own that is the only one with model steps, and the registry of the documents pack."""

	def setUp(self):
		super().setUp()
		frappe.db.savepoint(ISOLATION)
		self.addCleanup(frappe.db.rollback, save_point=ISOLATION)
		self.use_registry(build([documents]))
		marker = MARKER["value"]
		self.company = helpers.make_company(f"Automatisierungsbote Eingang {marker} GmbH", marker[:5].upper())
		self.other = helpers.make_company(
			f"Automatisierungsbote Zweig {marker} GmbH", marker[:4].upper() + "Z"
		)
		for name in frappe.get_all(SETTINGS, filters={"model_steps_allowed": 1}, pluck="name"):
			self.settings(name, model_steps_allowed=0)
		self.make_settings(self.company, 1)
		intake_site.ensure_folders()

	def make_settings(self, company: str, model_steps: int) -> None:
		frappe.get_doc(
			{
				"doctype": SETTINGS,
				"company": company,
				"evaluation_enabled": 1,
				"evaluate_from": "2020-01-01",
				"acting_user": helpers.user("acting"),
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(SETTINGS, company, "model_steps_allowed", model_steps)

	def folder(self, path: str) -> str:
		intake_site.ensure_folder(path)
		return path

	def document(self, name: str):
		return frappe.get_doc(FILE, name)


class FoldersTest(IntakeTestCase):
	def test_the_folders_are_private_folders_of_the_file_manager_below_each_other(self):
		for path in intake.FOLDERS:
			values = frappe.db.get_value(FILE, path, ["is_folder", "is_private", "folder"], as_dict=True)
			self.assertEqual(
				(values.is_folder, values.is_private, values.folder), (1, 1, intake.parent_of(path))
			)

	def test_making_them_again_changes_nothing(self):
		before = frappe.db.count(FILE, {"folder": ["in", [intake.HOME, intake.INTAKE]], "is_folder": 1})
		intake_site.ensure_folders()
		intake_site.ensure_folders()
		self.assertEqual(
			frappe.db.count(FILE, {"folder": ["in", [intake.HOME, intake.INTAKE]], "is_folder": 1}), before
		)

	def test_removing_them_leaves_a_folder_with_a_file_in_it(self):
		make_file("bleibt.pdf", intake.INTAKE)
		intake_site.remove_folders()
		self.assertTrue(frappe.db.exists(FILE, intake.INTAKE))
		self.assertFalse(frappe.db.exists(FILE, intake.CLARIFY))
		intake_site.ensure_folders()

	def test_the_patch_makes_the_folders(self):
		from automatisierungsbote.patches import make_incoming_folders

		frappe.delete_doc(FILE, intake.CLARIFY, ignore_permissions=True, force=True)
		make_incoming_folders.execute()
		self.assertTrue(frappe.db.exists(FILE, intake.CLARIFY))


class TriggerTest(IntakeTestCase):
	def test_a_file_in_the_folder_is_scheduled_for_the_only_company_with_model_steps_on_the_day_it_arrived(
		self,
	):
		with self.scheduled() as scheduled:
			name = make_file("a.pdf", intake.INTAKE)
		self.assertEqual(scheduled, [("File", name, 1)])
		document = self.document(name)
		self.assertEqual(intake_site.company_of(document), self.company)
		self.assertEqual(getdate(intake_site.date_of(document)), getdate(nowdate()))

	def test_a_folder_a_file_attached_to_a_record_and_a_file_elsewhere_are_no_cases(self):
		with self.scheduled() as scheduled:
			self.folder(f"{intake.INTAKE}/Leer")
			make_file("b.pdf", "Home/Attachments")
			make_file("c.pdf", intake.INTAKE, attached_to_doctype="ToDo", attached_to_name="none")
			make_file("d.pdf", intake.CLARIFY)
		self.assertEqual(scheduled, [])

	def test_the_files_of_one_upload_folder_are_one_case_led_by_the_first(self):
		folder = self.folder(f"{intake.INTAKE}/Upload Test {MARKER['value']}")
		with self.scheduled() as scheduled:
			first = make_file("1.pdf", folder)
			make_file("2.xml", folder, INVOICE)
			make_file("3.pdf", folder)
		self.assertEqual(scheduled, [("File", first, 1)])
		leads = [
			intake_site.applies(self.document(name))
			for name in frappe.get_all(FILE, {"folder": folder}, pluck="name", order_by="creation, name")
		]
		self.assertEqual(leads, [True, False, False])

	def test_the_folder_of_a_company_decides_the_company_when_several_allow_model_steps(self):
		self.make_settings(self.other, 1)
		folder = self.folder(f"{intake.INTAKE}/{self.other}")
		with self.scheduled() as scheduled:
			name = make_file("e.pdf", folder)
		self.assertEqual(scheduled, [("File", name, 1)])
		self.assertEqual(intake_site.company_of(self.document(name)), self.other)

	def test_a_file_whose_company_is_not_known_moves_to_to_clarify_with_the_reason(self):
		self.make_settings(self.other, 1)
		with self.scheduled() as scheduled:
			name = make_file("f.pdf", intake.INTAKE)
		self.assertEqual(scheduled, [])
		self.assertEqual(frappe.db.get_value(FILE, name, "folder"), intake.CLARIFY)
		comments = frappe.get_all(
			"Comment", filters={"reference_doctype": FILE, "reference_name": name}, pluck="content"
		)
		self.assertEqual(len(comments), 1)
		self.assertIn("several companies allow model steps", comments[0])

	def test_a_file_is_moved_too_when_no_company_allows_model_steps(self):
		frappe.db.set_value(SETTINGS, self.company, "model_steps_allowed", 0)
		with self.scheduled() as scheduled:
			name = make_file("g.pdf", intake.INTAKE)
		self.assertEqual(scheduled, [])
		self.assertEqual(frappe.db.get_value(FILE, name, "folder"), intake.CLARIFY)

	def test_a_failing_hook_never_fails_the_insert(self):
		with mock.patch.object(intake_site, "_companies", side_effect=RuntimeError("no companies")):
			name = make_file("h.pdf", intake.INTAKE)
		self.assertEqual(frappe.db.get_value(FILE, name, "folder"), intake.INTAKE)


class SweepTest(IntakeTestCase):
	def missed(self, company: str | None = None) -> list[str]:
		with self.scheduled() as scheduled:
			engine._sweep_company(site_registry.registry(), company or self.company)
		return [subject for subject_type, subject, _generation in scheduled if subject_type == FILE]

	def test_it_takes_the_files_without_a_decision_of_the_company_and_not_the_others(self):
		with self.scheduled():
			loose = make_file("1.pdf", intake.INTAKE)
			decided = make_file("2.pdf", intake.INTAKE)
			other = make_file("3.pdf", self.folder(f"{intake.INTAKE}/{self.other}"))
			make_file("4.pdf", intake.CLARIFY)
		engine.evaluate(FILE, decided, 1)
		self.assertEqual(self.missed(), [loose])
		self.assertEqual(self.missed(self.other), [])
		self.assertIsNotNone(other)

	def test_with_several_companies_each_takes_the_files_of_its_own_folder(self):
		self.make_settings(self.other, 1)
		with self.scheduled():
			mine = make_file("1.pdf", self.folder(f"{intake.INTAKE}/{self.company}"))
			theirs = make_file("2.pdf", self.folder(f"{intake.INTAKE}/{self.other}/March"))
		self.assertEqual(self.missed(), [mine])
		self.assertEqual(self.missed(self.other), [theirs])

	def test_a_bundle_is_swept_as_its_lead_alone(self):
		folder = self.folder(f"{intake.INTAKE}/Upload Sweep {MARKER['value']}")
		with self.scheduled():
			first = make_file("1.pdf", folder)
			make_file("2.xml", folder, INVOICE)
		self.assertEqual(self.missed(), [first])


class EvaluationTest(IntakeTestCase):
	def decisions(self, name: str):
		return frappe.get_all(
			DECISION,
			filters={"subject_type": FILE, "subject": name},
			fields=["company", "generation", "outcome", "reasons", "facts"],
			order_by="generation",
		)

	def test_a_file_without_a_rule_ends_as_a_decision_that_no_rule_matches_and_is_not_asked_again(self):
		folder = self.folder(f"{intake.INTAKE}/Upload Job {MARKER['value']}")
		with self.scheduled():
			name = make_file("re.pdf", folder)
			make_file("re.xml", folder, INVOICE)
		engine.evaluate(FILE, name, 1)
		(row,) = self.decisions(name)
		self.assertEqual((row.company, row.generation, row.outcome), (self.company, 1, "None"))
		self.assertEqual([reason["code"] for reason in json.loads(row.reasons)], ["no_rule_matches"])
		facts = json.loads(row.facts)
		self.assertTrue(
			{"bundle_size", "bundle_data_files", "bundle_files", "intake_file_name"} <= set(facts)
		)
		engine.evaluate(FILE, name, 1)
		with self.scheduled() as scheduled:
			engine._sweep_company(site_registry.registry(), self.company)
			engine._sweep_company(site_registry.registry(), self.company)
		self.assertEqual([item for item in scheduled if item[1] == name], [])
		self.assertEqual(len(self.decisions(name)), 1)

	def test_an_xml_that_cannot_be_read_is_a_fact_of_the_bundle(self):
		folder = self.folder(f"{intake.INTAKE}/Upload Broken {MARKER['value']}")
		with self.scheduled():
			name = make_file("re.pdf", folder)
			make_file("re.xml", folder, b"<Invoice><broken></Invoice>")
		facts = intake_site.provide(self.document(name))
		self.assertEqual(facts["bundle_hold"], intake.XML_UNREADABLE)
		self.assertEqual(facts["bundle_size"], 2)

	def test_a_lone_file_has_a_bundle_of_one(self):
		with self.scheduled():
			name = make_file("solo.pdf", intake.INTAKE)
		facts = intake_site.provide(self.document(name))
		self.assertEqual(
			(facts["bundle_size"], facts["bundle_data_files"], facts["bundle_hold"]), (1, 0, None)
		)
		self.assertEqual(facts["intake_file_name"], self.document(name).file_name)


class UploadTest(IntakeTestCase):
	def upload(self, *uploads: Upload, company: str | None = OWN) -> dict:
		company = self.company if company == OWN else company
		with mock.patch.object(frappe, "request", SimpleNamespace(files=Files(*uploads)), create=True):
			return documents_upload.upload_documents(company)

	def test_the_files_of_one_upload_are_one_private_bundle_that_is_one_case(self):
		with self.scheduled() as scheduled:
			result = self.upload(
				Upload("re.pdf", PDF), Upload("re.xml", INVOICE), Upload("../x/anlage.png", b"\x89PNG")
			)
		self.assertTrue(result["folder"].startswith(f"{intake.INTAKE}/{self.company}/Upload "))
		self.assertEqual(sorted(result["files"]), ["anlage.png", "re.pdf", "re.xml"])
		rows = frappe.get_all(
			FILE, {"folder": result["folder"]}, ["name", "file_name", "is_private"], order_by="creation, name"
		)
		self.assertEqual(len(rows), 3)
		self.assertTrue(all(row.is_private for row in rows))
		self.assertEqual(scheduled, [("File", rows[0].name, 1)])
		self.assertEqual(intake_site.company_of(self.document(rows[0].name)), self.company)

	def test_two_uploads_are_two_bundles(self):
		first = self.upload(Upload("a.pdf", PDF))
		second = self.upload(Upload("a.pdf", PDF))
		self.assertNotEqual(first["folder"], second["folder"])

	def test_a_refused_upload_writes_nothing(self):
		before = frappe.db.count(FILE)
		for uploads, company in (
			((), self.company),
			((Upload("a.pdf", PDF), Upload("virus.exe", b"MZ")), self.company),
			((Upload("a.pdf", PDF),), None),
			((Upload("a.pdf", PDF),), "No Such Company"),
			(tuple(Upload(f"{n}.pdf", PDF) for n in range(intake.MAX_FILES + 1)), self.company),
		):
			with self.subTest(files=len(uploads), company=company), self.assertRaises(frappe.ValidationError):
				self.upload(*uploads, company=company)
		self.assertEqual(frappe.db.count(FILE), before)

	def test_a_file_above_the_limit_is_refused(self):
		with (
			mock.patch.object(documents_upload.pages, "MAX_BYTES", 10),
			self.assertRaises(frappe.ValidationError),
		):
			self.upload(Upload("a.pdf", PDF))

	def test_without_the_right_to_make_purchase_invoices_nothing_is_taken(self):
		with (
			mock.patch.object(frappe, "has_permission", side_effect=frappe.PermissionError),
			self.assertRaises(frappe.PermissionError),
		):
			self.upload(Upload("a.pdf", PDF))
