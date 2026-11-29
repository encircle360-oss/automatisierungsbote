# Architecture

[Deutsch](../de/architecture.md)

This page describes how the app is divided. It describes the parts that exist; everything else is a direction, not a promise.

## Core and packs

The app has two layers:

- **The core** (`automatisierungsbote/core/`) is free of any domain and imports no Frappe, so its tests run without a bench. It is meant to hold everything that does not depend on what is automated: rules and their conditions, checks, decisions, the review queue, the modes of a rule, undo and the audit trail.
- **The packs** (`automatisierungsbote/packs/`) bring a domain. A pack registers what the core works with: fact providers, which say what is known about a case; actions, which do something in ERPNext; and checks, which must pass before an action may run. The first pack is accounting (`automatisierungsbote/packs/accounting/`).

The core knows no pack. A test holds both layers to their imports: the core imports neither Frappe nor a pack, and no pack imports Frappe at its top level.

## The registry

The registry (`automatisierungsbote/core/registry.py`) is the one part of the core that exists today.

- A pack is a module with a function `register(registry)`. `automatisierungsbote/packs/__init__.py` lists the packs of the app, and `registry.build(packs)` lets each of them register.
- An entry has a kind (fact provider, action or check), a name, the name of its pack and a callable target.
- A name is plain: lower case words joined by `_`, in groups joined by `.`, such as `bank.fees`. Within a kind, a name is unique; registering it a second time is an error, whichever pack tries it.
- The listing is sorted by kind and then by name, so it does not depend on the order in which the packs register.

The accounting pack registers nothing yet. It holds the decisions on bank data as pure functions over plain records, without Frappe, described in [Accounting pack](accounting.md).

## Frappe side

The parts that need Frappe are outside the core: `hooks.py`, the module with its workspace and sidebar, the entry on the rail (`dock/`), the block "About Automatisierungsbote" (`about.py` without Frappe, `about_block.py` for the desk, `fixtures/`), the translations (`translations/de.csv`) and the clean-up when the app is removed (`install.py`).
