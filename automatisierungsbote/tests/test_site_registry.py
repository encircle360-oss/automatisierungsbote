"""The registry of the site: built once from the packs of the app, and replaced for the length of a test by one with a
pack of its own."""

from unittest import TestCase

from automatisierungsbote import site_registry
from automatisierungsbote.core.registry import Registry, build
from automatisierungsbote.packs import PACKS


class SiteRegistryTest(TestCase):
	def test_is_built_once_from_the_packs_of_the_app(self):
		first = site_registry.registry()
		self.assertIsInstance(first, Registry)
		self.assertIs(site_registry.registry(), first)
		self.assertEqual(
			[(entry.kind, entry.name) for entry in first.entries()],
			[(entry.kind, entry.name) for entry in build(PACKS).entries()],
		)

	def test_another_registry_holds_for_the_length_of_a_block_and_nests(self):
		built = site_registry.registry()
		outer, inner = Registry(), Registry()
		with site_registry.using(outer):
			self.assertIs(site_registry.registry(), outer)
			with site_registry.using(inner):
				self.assertIs(site_registry.registry(), inner)
			self.assertIs(site_registry.registry(), outer)
		self.assertIs(site_registry.registry(), built)

	def test_the_registry_before_comes_back_after_an_error(self):
		built = site_registry.registry()
		with self.assertRaises(RuntimeError), site_registry.using(Registry()):
			raise RuntimeError
		self.assertIs(site_registry.registry(), built)
