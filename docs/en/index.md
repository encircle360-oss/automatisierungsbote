# Automatisierungsbote documentation

[Deutsch](../de/index.md)

Automatisierungsbote is a Frappe app for ERPNext 16 that is meant to automate business transactions by rules. It is under construction, and nothing in it is usable yet.

## Pages

- [Architecture](architecture.md): how the app is divided into a core and packs.
- [Development](development.md): how to run the tests and linters, how the translations are kept in step, and how a change reaches `main`.

## State

The app installs on a site with ERPNext 16 and shows its workspace with the block "About Automatisierungsbote". The core holds a registry for fact providers, actions and checks; no pack registers anything into it yet. The app brings no DocType, no custom field and no role, and it changes no document of ERPNext.
