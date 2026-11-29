"""The packs of the app as the core sees them: each one registers through the registry, and for now the accounting
pack is the only pack and registers nothing."""

from unittest import TestCase

from automatisierungsbote.core.evaluation import ENGINE_EVENTS
from automatisierungsbote.core.registry import Kind, Registry, build
from automatisierungsbote.packs import PACKS, accounting


class PacksTest(TestCase):
	def test_the_accounting_pack_is_the_only_pack(self):
		self.assertEqual(PACKS, (accounting,))
		self.assertEqual(accounting.NAME, "accounting")

	def test_the_accounting_pack_registers_nothing_yet(self):
		registry = Registry()
		accounting.register(registry)
		self.assertEqual(registry.entries(), ())

	def test_the_packs_of_the_app_build_a_registry(self):
		self.assertEqual(build(PACKS).entries(), ())

	def test_every_trigger_of_the_packs_starts_on_an_event_the_engine_hooks(self):
		"""hooks.py registers the engine for ENGINE_EVENTS only, so a trigger on another event would never fire."""
		for entry in build(PACKS).entries(Kind.TRIGGER):
			with self.subTest(trigger=entry.name):
				self.assertIn(entry.declaration.event, ENGINE_EVENTS)
