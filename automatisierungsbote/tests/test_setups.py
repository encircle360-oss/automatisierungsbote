"""The setup of a question as the settings store it: only the deviations from the defaults of the blocks, the text and
its mode, and a version counter; what is read back from it, what a changed setup does to the counter, and how the
guidance slot of a request is made."""

import json
from unittest import TestCase

from automatisierungsbote.core import canonical
from automatisierungsbote.core.context import MAX_TEXT, Block, Mode, Setup
from automatisierungsbote.core.setups import (
	EMPTY,
	FORMAT,
	OPERATOR_HEAD,
	REPLACED_HEAD,
	Entry,
	Notice,
	Parsed,
	Problem,
	Request,
	SetupError,
	bump,
	dump,
	guidance_slot,
	notice,
	parse,
	ticks,
	unknown,
)

ROW = Block("bank_row", "Bank row", required=True)
COMPANY = Block("bank_company", "Company master data")
ACCOUNTS = Block("bank_accounts", "Chart of accounts", default=False)
HISTORY = Block("bank_history", "Earlier bookings")
BLOCKS = (ROW, COMPANY, ACCOUNTS, HISTORY)
TEMPLATE = "bank.candidate_choice"
STAMP = "2026-12-01 10:00:00"


def stored(**entry) -> str:
	return json.dumps({"format": FORMAT, "questions": {TEMPLATE: entry}})


class GuidanceSlotTest(TestCase):
	SHIPPED = "- Rule one.\n- Rule two."

	def test_the_shipped_guidance_stands_unchanged_without_a_text(self):
		self.assertEqual(guidance_slot(self.SHIPPED, Setup()), self.SHIPPED)

	def test_a_text_that_extends_follows_the_shipped_guidance(self):
		slot = guidance_slot(self.SHIPPED, Setup(text="  Weigh the age of invoices. \r\n"))
		self.assertEqual(slot, f"{self.SHIPPED}\n{OPERATOR_HEAD}\nWeigh the age of invoices.")

	def test_a_text_that_replaces_stands_in_place_of_the_shipped_guidance(self):
		slot = guidance_slot(self.SHIPPED, Setup(mode=Mode.REPLACE, text="Only my rule."))
		self.assertEqual(slot, f"{REPLACED_HEAD}\nOnly my rule.")
		self.assertNotIn("Rule one", slot)

	def test_the_shipped_guidance_is_not_touched_when_the_mode_extends_without_text(self):
		self.assertEqual(guidance_slot("  kept as it is  ", Setup(mode=Mode.EXTEND)), "  kept as it is  ")


class RequestTest(TestCase):
	def test_it_holds_the_slot_the_blocks_and_what_each_has_to_show(self):
		request = Request("slot", ("a", "b"), {"a": {"x": 1}, "b": None})
		self.assertEqual(request.blocks, ("a", "b"))
		self.assertEqual(request.content["a"], {"x": 1})

	def test_the_content_is_for_the_blocks_only(self):
		with self.assertRaises(SetupError):
			Request("slot", ("a",), {"b": 1})
		with self.assertRaises(SetupError):
			Request("slot", ("a",), {})


class EntryTest(TestCase):
	def test_the_default_entry_follows_every_default(self):
		resolved = Entry().resolve(BLOCKS)
		self.assertEqual(resolved.setup, Setup(blocks=("bank_row", "bank_company", "bank_history")))
		self.assertEqual(resolved.ignored, ())

	def test_a_deviation_switches_a_block_on_or_off(self):
		entry = Entry(blocks={"bank_company": False, "bank_accounts": True})
		self.assertEqual(entry.resolve(BLOCKS).setup.blocks, ("bank_row", "bank_accounts", "bank_history"))

	def test_a_required_block_cannot_be_switched_off(self):
		resolved = Entry(blocks={"bank_row": False}).resolve(BLOCKS)
		self.assertIn("bank_row", resolved.setup.blocks)
		self.assertEqual(resolved.ignored, ())

	def test_a_block_the_pack_added_later_follows_its_default(self):
		old = Entry(blocks={"bank_company": False})
		more = (*BLOCKS, Block("bank_new_on", "New and on"), Block("bank_new_off", "New", default=False))
		self.assertEqual(old.resolve(more).setup.blocks, ("bank_row", "bank_history", "bank_new_on"))

	def test_a_block_that_no_longer_exists_is_ignored_and_reported(self):
		resolved = Entry(blocks={"bank_gone": True, "bank_company": False}).resolve(BLOCKS)
		self.assertEqual(resolved.ignored, ("bank_gone",))
		self.assertEqual(resolved.setup.blocks, ("bank_row", "bank_history"))

	def test_the_resolved_setup_carries_text_mode_and_version(self):
		entry = Entry(text=" Own rule. ", mode=Mode.REPLACE, version=3)
		setup = entry.resolve(BLOCKS).setup
		self.assertEqual((setup.text, setup.mode, setup.version), ("Own rule.", Mode.REPLACE, 3))

	def test_what_it_holds_is_checked(self):
		for changes in (
			{"mode": "both"},
			{"mode": Mode.REPLACE},
			{"text": "x" * (MAX_TEXT + 1)},
			{"text": 5},
			{"version": -1},
			{"version": True},
			{"version": "2"},
			{"changed_at": 3},
			{"blocks": ["bank_company"]},
			{"blocks": {"Bank Company": True}},
			{"blocks": {"bank_company": "no"}},
			{"extra": {"Not A Name": 1}},
			{"extra": {"text": "twice"}},
		):
			with self.subTest(changes=changes), self.assertRaises(SetupError):
				Entry(**changes)

	def test_the_text_is_kept_normalised_and_the_mode_as_a_mode(self):
		entry = Entry(text="a\r\nb \n", mode="replace")
		self.assertEqual((entry.text, entry.mode), ("a\nb", Mode.REPLACE))

	def test_the_stored_form_holds_what_later_packages_add(self):
		entry = Entry(
			text="t", version=2, changed_at=STAMP, extra={"allow_lookups": True, "lookup_rounds": 2}
		)
		self.assertEqual(
			entry.form(),
			{
				"allow_lookups": True,
				"blocks": {},
				"changed_at": STAMP,
				"lookup_rounds": 2,
				"mode": "extend",
				"text": "t",
				"tried": 0,
				"version": 2,
			},
		)

	def test_two_entries_are_alike_when_they_ask_the_same_question(self):
		one = Entry(text="a", blocks={"bank_company": False}, version=1, changed_at=STAMP)
		other = Entry(text=" a\n", blocks={"bank_company": False}, version=7, changed_at="later")
		self.assertTrue(one.same_content(other))
		for changed in (
			Entry(text="b", blocks={"bank_company": False}),
			Entry(text="a", blocks={}),
			Entry(text="a", mode=Mode.REPLACE, blocks={"bank_company": False}),
			Entry(text="a", blocks={"bank_company": False}, extra={"allow_lookups": True}),
		):
			with self.subTest(changed=changed):
				self.assertFalse(one.same_content(changed))


class TicksTest(TestCase):
	def test_only_the_deviations_from_the_defaults_are_kept(self):
		self.assertEqual(ticks(BLOCKS, ["bank_row", "bank_company", "bank_history"]), {})
		self.assertEqual(
			ticks(BLOCKS, ["bank_row", "bank_accounts", "bank_history"]),
			{"bank_company": False, "bank_accounts": True},
		)

	def test_a_required_block_is_never_a_deviation(self):
		self.assertEqual(ticks(BLOCKS, ["bank_company", "bank_history"]), {})

	def test_a_tick_of_a_block_that_is_not_declared_is_refused(self):
		with self.assertRaises(SetupError):
			ticks(BLOCKS, ["bank_row", "nowhere"])


class ParseTest(TestCase):
	def test_nothing_stored_is_the_empty_setup(self):
		for text in (None, "", "  ", "{}"):
			with self.subTest(text=text):
				found = parse(text)
				self.assertEqual(found.entries, {})
				self.assertEqual(found.problems, ())
				self.assertEqual(found.entry(TEMPLATE), Entry())

	def test_an_entry_is_read_with_everything_it_holds(self):
		found = parse(
			stored(
				text="Own rule.",
				mode="replace",
				blocks={"bank_company": False},
				version=4,
				changed_at=STAMP,
				allow_lookups=True,
			)
		)
		entry = found.entry(TEMPLATE)
		self.assertEqual(
			(entry.text, entry.mode, dict(entry.blocks), entry.version, entry.changed_at),
			("Own rule.", Mode.REPLACE, {"bank_company": False}, 4, STAMP),
		)
		self.assertEqual(dict(entry.extra), {"allow_lookups": True})

	def test_a_question_without_an_entry_has_the_default_one(self):
		self.assertEqual(parse(stored(text="x")).entry("documents.structure_text"), Entry())

	def test_a_value_that_is_not_a_setup_is_unreadable_as_a_whole(self):
		for text in ("{", "[]", "3", '{"format": 2, "questions": {}}', '{"format": 1}', '{"questions": {}}'):
			with self.subTest(text=text):
				found = parse(text)
				self.assertTrue(found.whole)
				self.assertEqual(found.problems, (Problem("unreadable", ""),))
				with self.assertRaises(SetupError):
					found.entry(TEMPLATE)

	def test_an_entry_that_is_not_valid_breaks_its_question_only(self):
		text = json.dumps(
			{
				"format": FORMAT,
				"questions": {
					TEMPLATE: {"mode": "replace"},
					"documents.structure_text": {"text": "fine"},
					"other.kind": "not an object",
					"third.kind": {"blocks": {"x": "yes"}},
					"fourth.kind": {"version": "one"},
				},
			}
		)
		found = parse(text)
		self.assertFalse(found.whole)
		self.assertEqual(found.entry("documents.structure_text").text, "fine")
		for template in (TEMPLATE, "other.kind", "third.kind", "fourth.kind"):
			with self.subTest(template=template), self.assertRaises(SetupError):
				found.entry(template)
		self.assertEqual(
			found.problems,
			tuple(
				Problem("invalid", name)
				for name in ("bank.candidate_choice", "fourth.kind", "other.kind", "third.kind")
			),
		)

	def test_a_name_that_is_no_plain_name_is_a_problem_of_its_own(self):
		found = parse(json.dumps({"format": FORMAT, "questions": {"Bank Row": {}}}))
		self.assertEqual(found.problems, (Problem("invalid", "Bank Row"),))

	def test_the_empty_parsed_value_reads_every_question_as_default(self):
		self.assertEqual(EMPTY.entry("anything"), Entry())
		self.assertIsInstance(EMPTY, Parsed)


class DumpTest(TestCase):
	def test_what_is_written_reads_back_the_same(self):
		entries = {
			TEMPLATE: Entry(
				text="Own rule.",
				mode=Mode.REPLACE,
				blocks={"bank_company": False},
				version=2,
				changed_at=STAMP,
			),
			"documents.structure_text": Entry(extra={"lookup_rounds": 3}, version=1),
		}
		text = dump(entries)
		self.assertEqual(dict(parse(text).entries), entries)
		self.assertEqual(text, canonical.canonical_json(json.loads(text)))

	def test_it_is_the_same_text_whatever_the_order(self):
		one = {TEMPLATE: Entry(text="a", version=1), "z.kind": Entry(text="b", version=1)}
		other = dict(reversed(list(one.items())))
		self.assertEqual(dump(one), dump(other))

	def test_nothing_to_store_is_empty(self):
		self.assertEqual(dump({}), "")

	def test_an_entry_that_is_all_default_and_never_changed_is_not_stored(self):
		self.assertEqual(dump({TEMPLATE: Entry()}), "")


class BumpTest(TestCase):
	def test_a_new_setup_is_the_first_version(self):
		after = {TEMPLATE: Entry(text="Own rule.")}
		made = bump({}, after, STAMP)
		self.assertEqual((made[TEMPLATE].version, made[TEMPLATE].changed_at), (1, STAMP))

	def test_a_new_entry_without_any_deviation_is_not_a_change(self):
		self.assertEqual(bump({}, {TEMPLATE: Entry()}, STAMP), {})

	def test_a_changed_text_mode_or_block_counts_up(self):
		before = {TEMPLATE: Entry(text="a", version=2, changed_at="earlier")}
		for changed in (
			Entry(text="b", version=2),
			Entry(text="a", mode=Mode.REPLACE, version=2),
			Entry(text="a", blocks={"bank_company": False}, version=2),
		):
			with self.subTest(changed=changed):
				made = bump(before, {TEMPLATE: changed}, STAMP)
				self.assertEqual((made[TEMPLATE].version, made[TEMPLATE].changed_at), (3, STAMP))

	def test_what_the_client_says_of_the_version_does_not_count(self):
		before = {TEMPLATE: Entry(text="a", version=2, changed_at="earlier")}
		made = bump(before, {TEMPLATE: Entry(text="b", version=99, changed_at="never")}, STAMP)
		self.assertEqual((made[TEMPLATE].version, made[TEMPLATE].changed_at), (3, STAMP))
		kept = bump(before, {TEMPLATE: Entry(text="a", version=99, changed_at="never")}, STAMP)
		self.assertEqual((kept[TEMPLATE].version, kept[TEMPLATE].changed_at), (2, "earlier"))

	def test_an_unchanged_text_keeps_its_version_and_its_date(self):
		before = {TEMPLATE: Entry(text="a", version=2, changed_at="earlier")}
		made = bump(before, {TEMPLATE: Entry(text=" a ", version=2)}, STAMP)
		self.assertEqual(made, before)

	def test_a_setup_that_goes_back_to_the_defaults_keeps_counting(self):
		before = {TEMPLATE: Entry(text="a", version=2, changed_at="earlier")}
		made = bump(before, {TEMPLATE: Entry()}, STAMP)
		self.assertEqual(
			(made[TEMPLATE].text, made[TEMPLATE].version, made[TEMPLATE].changed_at), ("", 3, STAMP)
		)
		again = bump(made, {TEMPLATE: Entry()}, "later")
		self.assertEqual(again, made)

	def test_a_question_left_out_of_the_new_value_goes_back_to_the_defaults_too(self):
		before = {TEMPLATE: Entry(text="a", version=2, changed_at="earlier")}
		made = bump(before, {}, STAMP)
		self.assertEqual((made[TEMPLATE].text, made[TEMPLATE].version), ("", 3))

	def test_a_question_left_out_that_was_default_already_stays_out(self):
		before = {TEMPLATE: Entry(version=3, changed_at="earlier")}
		self.assertEqual(bump(before, {}, STAMP), before)

	def test_what_a_later_package_stores_is_kept(self):
		before = {TEMPLATE: Entry(text="a", version=1, extra={"allow_lookups": False})}
		made = bump(before, {TEMPLATE: Entry(text="a", version=1, extra={"allow_lookups": True})}, STAMP)
		self.assertEqual(made[TEMPLATE].version, 2)
		self.assertEqual(dict(made[TEMPLATE].extra), {"allow_lookups": True})

	def test_each_question_counts_for_itself(self):
		before = {TEMPLATE: Entry(text="a", version=1, changed_at="earlier")}
		after = {TEMPLATE: Entry(text="a"), "documents.structure_text": Entry(text="new")}
		made = bump(before, after, STAMP)
		self.assertEqual(made[TEMPLATE].version, 1)
		self.assertEqual(made["documents.structure_text"].version, 1)


class UnknownTest(TestCase):
	def test_it_names_the_questions_and_blocks_that_no_longer_exist(self):
		entries = {
			TEMPLATE: Entry(blocks={"bank_company": False, "bank_gone": True}),
			"gone.kind": Entry(text="x"),
			"documents.structure_text": Entry(),
		}
		known = {TEMPLATE: BLOCKS, "documents.structure_text": ()}
		self.assertEqual(unknown(entries, known), (f"{TEMPLATE}/bank_gone", "gone.kind"))

	def test_nothing_is_unknown_when_everything_exists(self):
		self.assertEqual(unknown({TEMPLATE: Entry(blocks={"bank_company": False})}, {TEMPLATE: BLOCKS}), ())


class NoticeTest(TestCase):
	def test_no_automatic_rule_means_no_warning(self):
		for entry in (Entry(), Entry(version=2), Entry(version=2, tried=2)):
			with self.subTest(entry=entry):
				self.assertEqual(notice(0, entry), Notice.NONE)

	def test_an_automatic_rule_and_no_trial_for_the_current_version_warns(self):
		self.assertEqual(notice(2, Entry()), Notice.UNTRIED)
		self.assertEqual(notice(1, Entry(version=3, tried=2)), Notice.UNTRIED)
		self.assertEqual(notice(1, Entry(version=3)), Notice.UNTRIED)

	def test_a_trial_for_the_current_version_ends_the_warning(self):
		self.assertEqual(notice(1, Entry(version=3, tried=3)), Notice.TRIED)

	def test_the_version_a_trial_ran_for_is_a_whole_number_and_never_counts_as_a_change(self):
		with self.assertRaises(SetupError):
			Entry(tried=-1)
		with self.assertRaises(SetupError):
			Entry(tried="1")
		self.assertTrue(Entry(text="a", tried=1).same_content(Entry(text="a", tried=5)))
		made = bump(
			{TEMPLATE: Entry(text="a", version=2, tried=2, changed_at="e")},
			{TEMPLATE: Entry(text="b")},
			STAMP,
		)
		self.assertEqual((made[TEMPLATE].version, made[TEMPLATE].tried), (3, 2))
		kept = bump(
			{TEMPLATE: Entry(text="a", version=2, tried=2, changed_at="e")},
			{TEMPLATE: Entry(text="a", tried=0)},
			STAMP,
		)
		self.assertEqual(kept[TEMPLATE].tried, 2)
		self.assertEqual(
			parse(dump({TEMPLATE: Entry(text="a", version=2, tried=2)})).entry(TEMPLATE).tried, 2
		)
		self.assertEqual(Entry(version=1, tried=1).form()["tried"], 1)
