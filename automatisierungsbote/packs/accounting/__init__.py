"""The accounting pack. It registers nothing yet."""

from automatisierungsbote.core.registry import Registry

NAME = "accounting"


def register(registry: Registry) -> None:
	"""Adds the fact providers, actions and checks of the pack to the registry; there are none yet."""
