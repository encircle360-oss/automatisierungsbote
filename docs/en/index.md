# Automatisierungsbote documentation

[Deutsch](../de/index.md)

Automatisierungsbote is a Frappe app for ERPNext 16 that is meant to automate business transactions by rules. It is under construction, and nothing in it is usable yet.

## Pages

- [Architecture](architecture.md): how the app is divided into a core and packs, and what a pack declares.
- [Rule model](rules.md): facts, conditions in three values, rule versions, states and modes, outcomes, the decision record and the hit-rate gate.
- [Accounting pack](accounting.md): the decisions on bank data and their reason codes.
- [Development](development.md): how to run the tests and linters, how the translations are kept in step, and how a change reaches `main`.

## State

The app installs on a site with ERPNext 16 and shows its workspace with the block "About Automatisierungsbote". The core holds a registry for triggers, fact providers, actions, checks and prompt templates, and the rule model as pure Python: conditions, rule versions, states and modes, outcomes, the decision record and the hit-rate gate. No pack registers anything yet, and nothing evaluates documents. The accounting pack holds the decisions on bank data as pure functions: transfers between own accounts, the payment of one open invoice, fees and interest, payments against posted liabilities and the guards before a posting. The app brings no DocType, no custom field and no role, and it changes no document of ERPNext.
