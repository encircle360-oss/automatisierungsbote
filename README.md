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

## A look inside

The pictures show Automatisierungsbote with ERPNext 16 in German, with the invented data of [the pictures' seed](docs/en/development.md#pictures-of-the-readme): the company, its banks, IBANs, customers, suppliers, document numbers and amounts are made up, and no model was asked. A click on a picture opens it in full size.

<table>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidungen.png"><img src="docs/bilder/entscheidungen.png" width="280" alt="List of decisions: each bank row or document with its date, amount and counterparty, its status (open proposal, executed, rejected, undone, no rule matches, shadow not yet compared, shadow agrees or disagrees) and the mode and rule it was decided in"></a><br>
      The decisions: every bank row and document the rules looked at, with its status and the mode of its rule.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidung-zahlungseingang.png"><img src="docs/bilder/entscheidung-zahlungseingang.png" width="280" alt="An open proposal for an incoming payment of 1,428.00 EUR from a customer: the bank row, the proposed payment against the open sales invoice, why (the IBAN belongs to the customer, the text names the invoice), 16 checks passed and the buttons Confirm, Change and Reject"></a><br>
      An open proposal for a bank row: the row, the payment the rule proposes, why, and the checks; a person confirms, changes or rejects it.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/entscheidung-eingangsrechnung.png"><img src="docs/bilder/entscheidung-eingangsrechnung.png" width="280" alt="An open proposal for an incoming PDF invoice of an office supplier: the document as read, the draft purchase invoice with supplier, dates, tax case, tax template, totals and an account for each line, the tax checked against what ERPNext works out, and the draft already made for a person to submit"></a><br>
      An incoming document: what was read from it and the draft purchase invoice a rule made of it, with an account for each line, for a person to check and submit.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/regel.png"><img src="docs/bilder/regel.png" width="280" alt="A released rule in the mode Proposal: its key, title, company, version, state, mode and content hash, the trigger, the four conditions (incoming payment, the counterparty is a customer, the party is known, the account is no own account) and the action that makes the payment"></a><br>
      A rule: when it applies, what it does and in which mode it runs, Shadow, Proposal or Automatic; a released rule keeps its content.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/einstellungen.png"><img src="docs/bilder/einstellungen.png" width="280" alt="Automation Company Settings of a company: evaluation on, the day from which documents are evaluated, the main switch for automatic execution, the acting user, model steps allowed with an invented model called Model A, an optional second model, and the model set-up"></a><br>
      The settings of a company: from when documents are evaluated, the main switch for automatic execution, the acting user and the model of the model steps.
    </td>
    <td align="center" valign="top">
      <a href="docs/bilder/schattenvergleich.png"><img src="docs/bilder/schattenvergleich.png" width="280" alt="Report Shadow Comparison from September to November 2026: per rule in Shadow the shadow decisions, how many agree with what a person posted, how many disagree with the basis of the comparison, how many are pending, and the state of the hit-rate gate"></a><br>
      The shadow comparison: how the decisions of each rule in Shadow compare with what a person posted, the measure of the hit-rate gate.
    </td>
  </tr>
  <tr>
    <td align="center" valign="top">
      <a href="docs/bilder/belege-hochladen.png"><img src="docs/bilder/belege-hochladen.png" width="280" alt="The list of purchase invoices with the dialog Upload Documents open: the company and a field to drop or choose the files of incoming documents"></a><br>
      Upload Documents on the list of purchase invoices takes the files of incoming documents into the intake of a company.
    </td>
  </tr>
</table>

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
