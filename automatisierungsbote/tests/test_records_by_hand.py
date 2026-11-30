"""A decision a person took by hand as the decision log stores it: its origin, what the person posted or assigned and
was shown, checked before anything is stored; the decision by hand that records a voucher already; why it is not
undone through the app; and the digest of the preview a person confirms."""

import hashlib
import json
from datetime import datetime
from decimal import Decimal
from unittest import TestCase

from automatisierungsbote.core.decision import Decision, Origin, Subject
from automatisierungsbote.core.outcome import derive_outcome
from automatisierungsbote.records.decisions import (
	SHOWN_CANDIDATES,
	SHOWN_REASONS,
	by_hand_of,
	by_hand_preview,
	decision_fields,
	preview_digest,
	recheck_problem,
	recorded_by_hand,
	reevaluation_problem,
	shown_record,
	subject_problem,
	undo_problem,
	verify_stored,
)
from automatisierungsbote.records.values import ORIGINS, from_stored, restore, to_stored

SUBJECT = Subject("Bank Transaction", "ACC-BTN-2027-00001")
RESULT = {"doctype": "Journal Entry", "name": "ACC-JV-2027-00001"}
CANDIDATE = {
	"rank": 1,
	"kind": "invoice",
	"reference": {"doctype": "Sales Invoice", "name": "ACC-SINV-2027-00001"},
	"reasons": ["Invoice number in the text", "Amount equals the outstanding amount"],
}
SHOWN = {"candidates": [CANDIDATE], "chosen": 0, "preview_digest": "d" * 64}


def by_rule() -> Decision:
	return Decision.from_verdict(SUBJECT, 1, derive_outcome([], automatic_allowed=False), facts={})


def by_hand(**changes) -> Decision:
	values = {"facts": {"amount": Decimal("12.50")}, "preview": by_hand_preview(RESULT, SHOWN)} | changes
	return Decision.by_hand(SUBJECT, 2, **values)


class OriginTest(TestCase):
	def test_the_options_of_the_origin(self):
		self.assertEqual(dict(ORIGINS), {Origin.RULE: "Rule", Origin.PERSON: "Person"})
		self.assertEqual(from_stored(ORIGINS, "Person"), Origin.PERSON)
		self.assertEqual(to_stored(ORIGINS, "rule"), "Rule")

	def test_the_fields_name_the_origin_of_a_decision(self):
		fields = decision_fields(by_hand())
		self.assertEqual(
			(fields["origin"], fields["outcome"], fields["mode"], fields["executed"], fields["rule_key"]),
			("Person", "None", "Off", 0, None),
		)
		self.assertEqual(json.loads(fields["reasons"]), [{"code": "recorded_by_hand", "detail": ""}])
		self.assertEqual(restore(json.loads(fields["preview"]))["result"], RESULT)
		self.assertEqual(decision_fields(by_rule())["origin"], "Rule")


class IntegrityTest(TestCase):
	def stored(self, **changes) -> dict:
		return decision_fields(by_hand()) | changes

	def test_a_decision_by_hand_verifies_and_its_origin_is_checked(self):
		self.assertEqual(verify_stored(self.stored(), []), ())
		problems = verify_stored(self.stored(origin="Rule"), [])
		self.assertEqual(
			[(problem.code, problem.field) for problem in problems], [("field_differs", "origin")]
		)

	def test_a_decision_of_a_rule_reads_as_one_of_a_rule_also_without_a_stored_origin(self):
		fields = decision_fields(by_rule())
		self.assertNotIn("origin", json.loads(fields["canonical_json"]))
		for origin in ("Rule", None, ""):
			with self.subTest(origin=origin):
				self.assertEqual(
					[problem.field for problem in verify_stored(fields | {"origin": origin}, [])], []
				)
		self.assertEqual(
			[problem.field for problem in verify_stored(fields | {"origin": "Person"}, [])], ["origin"]
		)

	def test_an_origin_the_log_does_not_know_is_no_decision(self):
		text = json.loads(by_hand().canonical_json())
		text["origin"] = "machine"
		plain = json.dumps(text, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
		fields = self.stored(canonical_json=plain, digest=hashlib.sha256(plain.encode("utf-8")).hexdigest())
		self.assertEqual([problem.code for problem in verify_stored(fields, [])], ["canonical_invalid"])


class ShownTest(TestCase):
	def test_what_was_shown_is_stored_as_it_was_given(self):
		self.assertEqual(
			by_hand_preview(RESULT, SHOWN),
			{"result": RESULT, "shown": SHOWN},
		)
		without = {"candidates": [], "chosen": None, "preview_digest": " abc "}
		self.assertEqual(shown_record(without), {"candidates": [], "chosen": None, "preview_digest": "abc"})
		other = CANDIDATE | {"reference": None, "kind": "bank.fee", "rank": 2, "reasons": ()}
		self.assertEqual(
			shown_record({"candidates": (CANDIDATE, other), "chosen": 1, "preview_digest": "x"})[
				"candidates"
			][1],
			{"rank": 2, "kind": "bank.fee", "reference": None, "reasons": []},
		)
		self.assertEqual(
			by_hand_preview(("Payment Entry", "ACC-PAY-1"), SHOWN)["result"]["doctype"], "Payment Entry"
		)

	def test_several_chosen_candidates_are_stored_as_a_list(self):
		other = CANDIDATE | {"rank": 2}
		shown = {"candidates": [CANDIDATE, other, other], "chosen": (2, 0), "preview_digest": "x"}
		self.assertEqual(shown_record(shown)["chosen"], [2, 0])
		self.assertEqual(shown_record(shown | {"chosen": [1]})["chosen"], [1])

	def test_anything_else_is_refused_with_the_part_that_is_wrong(self):
		many = [CANDIDATE] * (SHOWN_CANDIDATES + 1)
		wrong = {
			"shown": (None, [], {"candidates": []}, SHOWN | {"extra": 1}),
			"candidates": (
				SHOWN | {"candidates": "one"},
				SHOWN | {"candidates": many},
				SHOWN | {"candidates": [CANDIDATE | {"rank": 0}]},
				SHOWN | {"candidates": [CANDIDATE | {"rank": True}]},
				SHOWN | {"candidates": [CANDIDATE | {"kind": "Invoice"}]},
				SHOWN | {"candidates": [CANDIDATE | {"reference": {"doctype": "Sales Invoice"}}]},
				SHOWN | {"candidates": [CANDIDATE | {"reasons": "one"}]},
				SHOWN | {"candidates": [CANDIDATE | {"reasons": [" "]}]},
				SHOWN | {"candidates": [CANDIDATE | {"reasons": ["x" * 501]}]},
				SHOWN | {"candidates": [CANDIDATE | {"reasons": ["x"] * (SHOWN_REASONS + 1)}]},
				SHOWN | {"candidates": [{"rank": 1}]},
				SHOWN | {"candidates": ["invoice"]},
			),
			"chosen": (
				SHOWN | {"chosen": 1},
				SHOWN | {"chosen": -1},
				SHOWN | {"chosen": "0"},
				SHOWN | {"chosen": False},
				SHOWN | {"chosen": []},
				SHOWN | {"chosen": [0, 0]},
				SHOWN | {"chosen": [0, 1]},
				SHOWN | {"chosen": [True]},
				SHOWN | {"chosen": ["0"]},
			),
			"preview_digest": (
				SHOWN | {"preview_digest": ""},
				SHOWN | {"preview_digest": None},
				SHOWN | {"preview_digest": "d" * 129},
			),
		}
		for code, values in wrong.items():
			for value in values:
				with self.subTest(code=code, value=value), self.assertRaises(ValueError) as caught:
					shown_record(value)
				self.assertEqual(str(caught.exception), code)
		with self.assertRaises(ValueError) as caught:
			by_hand_preview({"doctype": "Journal Entry"}, SHOWN)
		self.assertEqual(str(caught.exception), "reference_invalid")


class RecordedTest(TestCase):
	def test_the_standing_decision_by_hand_that_records_the_voucher(self):
		row = {
			"name": "dec-2",
			"origin": "Person",
			"executed": 1,
			"undone_at": None,
			"result_type": "Journal Entry",
			"result_document": "ACC-JV-2027-00001",
		}
		result = ("Journal Entry", "ACC-JV-2027-00001")
		self.assertEqual(recorded_by_hand([{"name": "dec-1", "origin": "Rule"}, row], result), "dec-2")
		self.assertIsNone(recorded_by_hand([row], ("Journal Entry", "ACC-JV-2027-00002")))
		self.assertIsNone(recorded_by_hand([row | {"origin": "Rule"}], result))
		self.assertIsNone(recorded_by_hand([row | {"undone_at": datetime(2027, 1, 12)}], result))
		self.assertIsNone(recorded_by_hand([], result))

	def test_the_decision_by_hand_of_a_voucher_and_whether_it_stands(self):
		result = ("Journal Entry", "ACC-JV-2027-00001")
		recorded = {
			"origin": "Person",
			"generation": 2,
			"executed": 1,
			"undone_at": None,
			"result_type": "Journal Entry",
			"result_document": "ACC-JV-2027-00001",
		}
		undone = {"undone_at": datetime(2027, 1, 12)}
		first, second = recorded | {"name": "dec-2"} | undone, recorded | {"name": "dec-4", "generation": 4}
		self.assertEqual(by_hand_of([first, second], result), ("dec-4", True))
		self.assertEqual(by_hand_of([first, second | undone], result), ("dec-4", False))
		self.assertEqual(by_hand_of([second | undone, first], result), ("dec-4", False))
		self.assertEqual(by_hand_of([first], result), ("dec-2", False))
		self.assertEqual(by_hand_of([first | {"origin": "Rule"}], result), (None, False))
		self.assertEqual(by_hand_of([second], ("Journal Entry", "ACC-JV-2027-00002")), (None, False))
		self.assertEqual(by_hand_of([], result), (None, False))

	def test_a_decision_by_hand_that_was_undone_leaves_the_document_to_the_engine(self):
		undone = {
			"name": "dec-2",
			"origin": "Person",
			"generation": 2,
			"executed": 1,
			"undone_at": datetime(2027, 1, 12),
		}
		mine = {"name": "dec-3", "generation": 3, "outcome": "Proposal", "executed": 0, "review": None}
		self.assertIsNone(reevaluation_problem([undone]))
		self.assertIsNone(subject_problem(mine, [undone, mine]))
		self.assertIsNone(recheck_problem(mine, [undone, mine]))
		self.assertEqual(recheck_problem(mine, [undone | {"undone_at": None}, mine]), "subject_executed")
		by_rule = undone | {"origin": "Rule"}
		self.assertEqual(recheck_problem(mine, [by_rule, mine]), "subject_executed")
		self.assertEqual(recheck_problem(mine, [by_rule | {"origin": None}, mine]), "subject_executed")

	def test_a_decision_by_hand_is_not_undone_through_the_app(self):
		executed = {"executed": 1, "result_document": "ACC-JV-2027-00001", "origin": "Person"}
		self.assertEqual(undo_problem(executed), "done_by_hand")
		self.assertIsNone(undo_problem(executed | {"origin": "Rule"}))


class DigestTest(TestCase):
	def test_the_digest_of_the_stored_preview(self):
		fields = decision_fields(by_hand())
		self.assertEqual(
			preview_digest(fields), hashlib.sha256(fields["preview"].encode("utf-8")).hexdigest()
		)
		self.assertNotEqual(
			preview_digest(fields),
			preview_digest(
				decision_fields(by_hand(preview=by_hand_preview(RESULT, SHOWN | {"chosen": None})))
			),
		)
		for value in (None, "", 5):
			with self.subTest(value=value):
				self.assertIsNone(preview_digest({"preview": value}))
