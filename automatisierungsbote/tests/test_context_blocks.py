"""The blocks of context a pack declares and the template that takes them: a block with its title, the function that
makes its content from the facts, its default and whether it is required; a template that separates its fixed task
from its guidance and names the blocks it can take; and the request that is made of a setup."""

from unittest import TestCase

from automatisierungsbote.core.context import Mode, Setup, defaults, select
from automatisierungsbote.core.questions import Classification
from automatisierungsbote.core.registry import (
	ContextBlock,
	DuplicateName,
	InvalidEntry,
	Kind,
	PromptTemplate,
	Reading,
	Registry,
	UnknownName,
	build,
)
from automatisierungsbote.core.setups import Request


def party(facts):
	return {"name": facts.get("party")}


def note(facts):
	return facts.get("note")


def extra(facts):
	return facts.get("extra")


def render(facts):
	return "default"


def compose(facts, request):
	lines = ["task", request.guidance]
	lines += [
		f"{name}={request.content[name]}" for name in request.blocks if request.content[name] is not None
	]
	return "\n".join(lines)


PARTY = ContextBlock("kind_party", "Party", party, required=True)
NOTE = ContextBlock("kind_note", "Note", note)
EXTRA = ContextBlock("kind_extra", "Extra", extra, default=False)
LABELS = Classification(("supplier", "other"))


def template(**changes) -> PromptTemplate:
	values = {
		"blocks": ("kind_party", "kind_note", "kind_extra"),
		"guidance": "Shipped guidance.",
		"compose": compose,
	}
	return PromptTemplate(
		"party.kind", 1, ("party", "note", "extra"), render, answer=LABELS, **(values | changes)
	)


def declared(*blocks) -> dict[str, ContextBlock]:
	return {block.name: block for block in blocks}


class ContextBlockTest(TestCase):
	def test_a_block_is_on_by_default_and_not_required(self):
		block = ContextBlock("kind_note", "Note", note)
		self.assertTrue(block.default)
		self.assertFalse(block.required)
		self.assertEqual(block.piece({"note": "x"}), "x")

	def test_the_selection_of_the_core_reads_a_declared_block(self):
		self.assertEqual(defaults((PARTY, NOTE, EXTRA)), ("kind_party", "kind_note"))
		self.assertEqual(select((PARTY, NOTE, EXTRA), ["kind_extra"]), ("kind_party", "kind_extra"))

	def test_what_it_holds_is_checked(self):
		for arguments in (
			("Kind Note", "Note", note),
			("", "Note", note),
			("kind_note", "", note),
			("kind_note", " \n", note),
			("kind_note", 3, note),
			("kind_note", "Note", None),
			("kind_note", "Note", "note"),
		):
			with self.subTest(arguments=arguments), self.assertRaises(InvalidEntry):
				ContextBlock(*arguments)
		for changes in ({"default": "yes"}, {"required": 1}, {"required": True, "default": False}):
			with self.subTest(changes=changes), self.assertRaises(InvalidEntry):
				ContextBlock("kind_note", "Note", note, **changes)

	def test_a_required_block_is_on_by_default_without_saying_so(self):
		block = ContextBlock("kind_note", "Note", note, required=True)
		self.assertTrue(block.default)


class RegistryTest(TestCase):
	def test_a_block_is_declared_under_its_own_kind_and_found_by_name(self):
		registry = Registry()
		entry = registry.declare(NOTE, pack="test")
		self.assertEqual(entry.kind, Kind.CONTEXT_BLOCK)
		self.assertEqual(str(Kind.CONTEXT_BLOCK), "context block")
		self.assertIs(registry.context_block("kind_note"), NOTE)
		self.assertEqual(registry.names(Kind.CONTEXT_BLOCK), ("kind_note",))

	def test_the_kinds_before_it_keep_their_order(self):
		self.assertEqual(
			[kind.value for kind in Kind],
			["trigger", "fact provider", "action", "check", "prompt template", "comparer", "context block"],
		)

	def test_a_name_is_declared_once(self):
		registry = Registry()
		registry.declare(NOTE, pack="test")
		with self.assertRaises(DuplicateName):
			registry.declare(ContextBlock("kind_note", "Other", note), pack="other")

	def test_an_unknown_block_is_refused(self):
		with self.assertRaises(UnknownName):
			Registry().context_block("kind_note")

	def test_the_blocks_of_a_template_come_in_the_order_the_template_names_them(self):
		registry = Registry()
		for block in (EXTRA, NOTE, PARTY):
			registry.declare(block, pack="test")
		registry.declare(template(), pack="test")
		self.assertEqual(list(registry.blocks_of("party.kind")), ["kind_party", "kind_note", "kind_extra"])
		self.assertIs(registry.blocks_of("party.kind")["kind_note"], NOTE)

	def test_the_blocks_of_a_template_that_names_one_nobody_declares_are_refused(self):
		registry = Registry()
		registry.declare(PARTY, pack="test")
		registry.declare(template(), pack="test")
		with self.assertRaises(UnknownName):
			registry.blocks_of("party.kind")

	def test_a_template_that_names_a_block_nobody_declares_is_a_problem_of_the_registry(self):
		registry = Registry()
		registry.declare(PARTY, pack="test")
		registry.declare(NOTE, pack="test")
		registry.declare(template(), pack="test")
		self.assertIn(
			"the prompt template 'party.kind' names the unknown context block 'kind_extra'",
			registry.problems(),
		)
		self.assertNotIn(
			"the prompt template 'party.kind' names the unknown context block 'kind_note'",
			registry.problems(),
		)

	def test_a_pack_whose_template_names_a_block_nobody_declares_does_not_build(self):
		class Pack:
			__name__ = "pack"

			@staticmethod
			def register(registry):
				registry.declare(template(), pack="pack")

		with self.assertRaises(InvalidEntry) as caught:
			build([Pack])
		self.assertIn("unknown context block 'kind_party'", str(caught.exception))


class TemplateTest(TestCase):
	def test_a_template_without_blocks_takes_no_setup(self):
		plain = PromptTemplate("plain", 1, (), render)
		self.assertEqual((plain.blocks, plain.guidance, plain.compose), ((), "", None))
		self.assertFalse(plain.takes_setup)

	def test_a_template_that_separates_task_and_guidance_takes_a_setup(self):
		made = template(blocks=["kind_party", "kind_note"])
		self.assertTrue(made.takes_setup)
		self.assertEqual(made.blocks, ("kind_party", "kind_note"))
		self.assertEqual(made.guidance, "Shipped guidance.")

	def test_a_setup_can_extend_the_guidance_of_a_template_without_data_blocks(self):
		self.assertTrue(template(blocks=()).takes_setup)

	def test_what_it_declares_is_checked(self):
		for changes in (
			{"compose": None},
			{"guidance": ""},
			{"guidance": "  "},
			{"guidance": None},
			{"compose": "compose"},
			{"blocks": "kind_party"},
			{"blocks": ("Kind Party",)},
			{"blocks": ("kind_party", "kind_party")},
			{"blocks": (None,)},
		):
			with self.subTest(changes=changes), self.assertRaises(InvalidEntry):
				template(**changes)

	def test_blocks_or_guidance_without_a_composition_are_refused(self):
		for changes in ({"blocks": ("kind_party",)}, {"guidance": "Guidance."}):
			with self.subTest(changes=changes), self.assertRaises(InvalidEntry):
				PromptTemplate("t", 1, (), render, **changes)
		with self.assertRaises(InvalidEntry):
			PromptTemplate("t", 1, (), render, compose=compose)

	def test_a_reading_of_such_a_template_has_no_render_of_its_own(self):
		self.assertEqual(template(readings=(Reading("text"),)).readings, (Reading("text"),))
		with self.assertRaises(InvalidEntry):
			template(readings=(Reading("text", render),))

	def test_the_default_setup_follows_the_defaults_of_the_blocks(self):
		made = template()
		setup = made.default_setup(declared(PARTY, NOTE, EXTRA))
		self.assertEqual(setup, Setup(blocks=("kind_party", "kind_note")))

	def test_a_reading_that_composes_needs_a_template_that_composes(self):
		with self.assertRaises(InvalidEntry):
			Reading("text", compose="compose")
		with self.assertRaises(InvalidEntry):
			PromptTemplate("t", 1, (), render, readings=(Reading("text", render, compose=compose),))
		self.assertEqual(
			template(readings=(Reading("text", render, compose=compose),)).readings[0].compose, compose
		)

	def test_a_reading_composes_its_own_request(self):
		def other(facts, request):
			return "other"

		made = template(readings=(Reading("text", render, compose=other), Reading("again")))
		blocks = declared(PARTY, NOTE, EXTRA)
		setup = Setup(blocks=("kind_party",))
		self.assertEqual(made.request({}, setup, blocks, made.readings[0]), "other")
		self.assertTrue(made.request({}, setup, blocks, made.readings[1]).startswith("task"))
		self.assertTrue(made.request({}, setup, blocks).startswith("task"))

	def test_the_default_setup_needs_every_block_the_template_takes_to_be_declared(self):
		with self.assertRaises(InvalidEntry):
			template().default_setup(declared(PARTY, NOTE))

	def test_the_request_is_composed_from_the_blocks_of_the_setup(self):
		made = template()
		blocks = declared(PARTY, NOTE, EXTRA)
		facts = {"party": "Example Supplies", "note": "paid", "extra": "more"}
		self.assertEqual(
			made.request(facts, made.default_setup(blocks), blocks),
			"task\nShipped guidance.\nkind_party={'name': 'Example Supplies'}\nkind_note=paid",
		)
		self.assertEqual(
			made.request(facts, Setup(blocks=("kind_party", "kind_extra")), blocks),
			"task\nShipped guidance.\nkind_party={'name': 'Example Supplies'}\nkind_extra=more",
		)

	def test_the_guidance_of_the_operator_goes_into_the_slot_of_the_guidance(self):
		made = template()
		blocks = declared(PARTY, NOTE, EXTRA)
		extended = made.request({"party": "A"}, Setup(text="Mine.", blocks=("kind_party",)), blocks)
		self.assertTrue(
			extended.startswith("task\nShipped guidance.\nAdditional guidance of the operator:\nMine.\n")
		)
		replaced = made.request(
			{"party": "A"}, Setup(mode=Mode.REPLACE, text="Mine.", blocks=("kind_party",)), blocks
		)
		self.assertTrue(replaced.startswith("task\nGuidance of the operator:\nMine.\n"))
		self.assertNotIn("Shipped", replaced)

	def test_a_block_without_content_is_left_out_by_the_template_as_it_decides(self):
		made = template()
		blocks = declared(PARTY, NOTE, EXTRA)
		self.assertEqual(
			made.request({"party": "A"}, Setup(blocks=("kind_party", "kind_note")), blocks),
			"task\nShipped guidance.\nkind_party={'name': 'A'}",
		)

	def test_blocks_the_template_does_not_take_are_refused(self):
		made = template(blocks=("kind_party",))
		blocks = declared(PARTY, NOTE)
		with self.assertRaises(InvalidEntry):
			made.request({}, Setup(blocks=("kind_party", "kind_note")), blocks)
		with self.assertRaises(InvalidEntry):
			made.request({}, Setup(blocks=("kind_party",)), {})

	def test_a_request_is_a_request_of_the_core(self):
		seen = []

		def spy(facts, request):
			seen.append(request)
			return "text"

		made = template(compose=spy)
		made.request({"party": "A"}, Setup(blocks=("kind_party",)), declared(PARTY))
		self.assertIsInstance(seen[0], Request)
		self.assertEqual(seen[0].blocks, ("kind_party",))
