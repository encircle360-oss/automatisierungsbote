# Changelog

[Deutsch](CHANGELOG.de.md)

All notable changes to Automatisierungsbote are recorded in this file. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). The German mirror is [CHANGELOG.de.md](CHANGELOG.de.md); a change is entered in both in the same pull request.

## [Unreleased]

### Added

- The Frappe app for Frappe 16 and ERPNext 16: module, workspace, sidebar, entry on the rail of the desk and the block "About Automatisierungsbote" with the installed version, in English and German.
- The registry of the core: packs register named fact providers, actions and checks; a name is unique within its kind, and the listing is sorted.
- The accounting pack.
- Pack declarations in the registry: triggers, fact providers with typed facts, actions with build, execute and undo, checks with the actions they apply to, and prompt templates with id and version; `build` refuses declarations that name what no pack declares.
- Conditions of a rule: groups of rows with the operators equals, in, starts with, ends with, contains, regex, between, greater than, less than, is set and is not set, checked against the fact types before release and evaluated in three values, where a missing fact is unknown and never makes a positive condition true.
- A safe subset of regular expressions for conditions, matched in time linear in the length of the text.
- Rule versions: a stable key, versions from 1, a canonical content and its SHA-256, and the check of a rule against the registry before release.
- States and modes of a rule with their transitions and roles, the outcome classes certain, proposal, candidate and none with the master switch of the company, the decision record with its canonical form, duplicate key and loggable fields, and the hit-rate gate from shadow to automatic.
- The decisions of the accounting pack on bank data, as pure functions with reason codes: normalisation of IBANs, amounts, currencies, references, invoice numbers and periods; transfers between own accounts, bank to bank and payment service to bank, with the posting of each leg through the transit account and the open transit balance; the payment of exactly one open invoice; bank fees and interest; payments against posted liabilities; and the guards before an automatic posting.
- The DocTypes of the core: Automation Rule with its conditions, released by submit and amended into the next version of its key, whose content cannot change once released and whose state and mode change only by its actions with a reason; Automation Decision with its checks, written only by the app, one per document and evaluation, kept while its document exists; and Automation Company Settings, one per company, with the master switch, the acting user and the model steps.
- The roles Automatisierungsbote Manager and Automatisierungsbote with their rights on the DocTypes of the core, made on install and migrate and removed with the app.
- Confirm, change, reject and undo of a decision by the manager, executing the action a pack registered as the acting user of the company; the hit-rate gate on the form of a rule.
- The reason of each change of state or mode on the rule, so that its history records it with who gave it and when; the canonical JSON and digest of each decision with every rule it rests on, and the button Verify that checks a decision against them; the shadow comparison of a decision, recorded once by the code of the app and counted by the hit-rate gate.
- Codes for the problems of conditions and rule versions, so that a release names each problem in the language of the user.
- The accounting pack on a site: it registers a trigger on submitted Bank Transactions, their facts (including the structured fields of the transport where the site has them), five actions (transfer leg, invoice payment, fee, interest, liability payment) and thirteen checks. Each action builds the preview of its voucher, posts and reconciles it through ERPNext's own functions on the row's date, and undoes it by cancelling the voucher explicitly. The settings per company, Bank Posting Settings, with their stop list. The field Automation Decision on Journal Entry and Payment Entry, which links a voucher of the pack to its decision.
- The engine: one wildcard hook on the submit of any document, which never fails the submit and schedules the evaluation of a document a trigger applies to for after the commit; the evaluation job, which runs as the acting user of the company, locks the document, records one decision per document and generation, runs every call into a pack in a savepoint of its own, and executes only a certain case in the mode Automatic while the company allows it, turning a failed execution into a proposal with the error and nothing half booked; the sweep every 15 minutes for documents without a decision and for the comparison of shadow decisions; the comparer as a declaration of a pack; the fields of the company and the date of a trigger; the action is given the rule it runs for under `rule`; Evaluate Again on a decision, the sweep of a company now and the health of the engine for the manager; a log of ids, classes and reason codes only.
- Documentation in English and German, with a test that keeps both languages in step.
