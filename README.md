# Automatisierungsbote

[Deutsch](README.de.md)

Automatisierungsbote automates business transactions in ERPNext by rules. Every decision passes fixed checks, lands in a review queue when it is not certain, and is recorded in a decision log. The first pack books from bank and PayPal data: transfers between own accounts, the payment of an open invoice, fees, and payments to authorities and payroll against posted liabilities.

"Bote" is German for messenger or courier, and the name follows the naming of its sibling projects.

> **Status: under construction, not ready for production.** The app decides submitted bank transactions by rules, in shadow, as proposals for a person or, once a rule has proven itself, automatically. It has only run on test sites so far. Do not install it on a site with real data.

## What exists today

- A Frappe app for Frappe 16 and ERPNext 16 with its module, a workspace, an entry in the sidebar and on the rail of the desk, and the block "About Automatisierungsbote" with the installed version.
- The registry of the core, into which packs declare triggers, fact providers with typed facts, actions, checks and prompt templates.
- The rule model of the core as pure Python: conditions evaluated in three values, rule versions with a hash, states and modes, outcome classes, the decision record and the hit-rate gate from shadow to automatic.
- The DocTypes of the core: rule versions that a manager writes, releases, suspends, retires and amends, and that keep their content once released; the decision log, which only the app writes and nobody can change, with confirm, change, reject and undo of a decision; and the settings of each company with its acting user. The engine evaluates submitted documents in the background, records one decision per evaluation and executes only what is certain and automatic.
- The accounting pack: its decisions on bank data as pure functions, its settings per company, and the actions that post a transfer leg, an invoice payment, a fee, interest or a liability payment in ERPNext, reconcile it with its Bank Transaction and undo it; a voucher it posts links the decision it was posted for. Nothing calls them on its own yet.
- Four reports and a print format for the review and the documentation of the procedure: the automatic postings by month with their monthly list, the money open in transit, the shadow comparison, the rule register, and the rule sheet of a rule version ([Reports](docs/en/reports.md)).

What the app is meant to become is described in general words under [Architecture](docs/en/architecture.md).

## Requirements

- Frappe 16 and ERPNext 16
- Python 3.14

## Installation

For development and for trying the skeleton on a test site:

```sh
bench get-app https://github.com/encircle360-oss/automatisierungsbote
bench --site <site> install-app automatisierungsbote
```

## Documentation

- [Documentation](docs/en/index.md)
- [Development](docs/en/development.md)
- [Interface for the Bankbote reconciliation workbench](docs/en/bankbote-interface.md)
- [Changelog](CHANGELOG.md)

## Contributing

Issues and pull requests are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md). Security issues go through [SECURITY.md](SECURITY.md), not a public issue.

## Licence

Automatisierungsbote is free software under the [GNU Affero General Public License v3.0 or later](LICENSE), by encircle360 GmbH and all contributors.

Introduction, operation and support: [encircle360.com](https://encircle360.com/?ref=automatisierungsbote)

## Disclaimer

Automatisierungsbote comes without any warranty, as the licence says. It is under construction and must not be used for real bookkeeping. Whoever runs it later remains responsible for every posting in their ERPNext, including those the app proposes or makes.
