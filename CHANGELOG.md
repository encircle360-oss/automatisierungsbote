# Changelog

[Deutsch](CHANGELOG.de.md)

All notable changes to Automatisierungsbote are recorded in this file. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). The German mirror is [CHANGELOG.de.md](CHANGELOG.de.md); a change is entered in both in the same pull request.

## [Unreleased]

### Added

- A condition of a rule is added and changed in a dialog, with Add Condition and Edit Condition below the table: the fact by its label, the comparisons its type allows, and a control for the value that follows the fact: a choice for a fact with a closed set of values, a link for a fact that names a document, a date, a number, Yes or No, boxes or one value per line for is one of, a lowest and a highest value for between, and none for is set and is not set ([Data model](docs/en/data-model.md#conditions)).
- A fact may list its values with labels (`choices`) or name the document type of its values (`document_type`), and an action and a prompt template may have a title; the accounting pack offers the two directions, links the Bank Transaction, Bank Account, Company and Currency, and titles its actions and its template.
- Change on a proposal shows a control for each parameter of the action, filled with the rule's value; only what the person changes replaces it.
- The checks a rule names show by title, and Choose Checks picks them.
- The field Acting User offers only enabled system users with the role Automatisierungsbote.

### Changed

- The field Model of the Automation Company Settings lists the site's Flow Models as soon as it is shown, on a new document as well, and says when the site has none; before, the list stayed empty when the models arrived after the field was drawn. The fields Trigger, Action and Prompt Template of a rule offer their entries the same way, the trigger in words and the others by title, and a new rule on a site with one trigger starts with it.
- The rule sheet and the condition table read a value a fact offers by its label, such as Withdrawal for `withdrawal`.
- A link to a rule, such as the column Rule of a report, shows the title of the rule and still opens it.
- The workspace lays out the open proposals, the decisions and the rules in one row, and below them the new card Setup with the settings of the companies and of the bank postings beside the card Reports.
- A test of presence typed into the condition table clears the value of its row.
- The fields typed by hand describe what they take with an example: the patterns of invoice numbers, the event codes and IBANs of the payment service, the IBAN of the stop list, the name of a model step's answer and the value of a condition.

## [0.3.0] - 2026-11-30

### Added

- Four reports for the review of what the app decided and posted, each for one company and only for whoever may read its decisions or rules: Automatic Postings by Month, with the counts per month, rule version and currency and the monthly list of every executed decision with its voucher, rule version and who executed or undid it; Open Money in Transit, with the transfer legs whose other leg is not posted beside the balance of the transit account; Shadow Comparison, with the shadow decisions of each rule version by agreement and basis and the verdict of the hit-rate gate; and Rule Register, with every rule version, its hash, release, end and decisions. They are linked in the workspace and the sidebar under Reports ([Reports](docs/en/reports.md)).
- The print format Rule Sheet on Automation Rule, opened with the button Rule Sheet: a rule version for the documentation of the procedure, with its conditions in words, its action and parameters, its checks, its model step, its history and the other versions of its key.
- An action may say in a sentence what it produces (`summary`); the actions of the accounting pack do.
- A check may be declared as one that only decides whether a person confirms (`Check.confirmation_only`); the stop list, the cap, the start date and automatic execution of the accounting pack are.
- The charges of the accounting pack take the phrases of the other kind (`other_phrases`): a fee row that names interest, or an interest row that names a fee, is left to a person.
- The reason codes `rule_not_evaluated`, `confirmation_needed` and, in the accounting pack, `amount_cap_not_set`.
- The sweep looks again by itself at the open decisions of the last 60 days, such as the bank row of a transfer that came before the record of the payment service, a payment before its invoice is submitted or before its liability is posted: it evaluates them again without writing, at most 25 per company each time and in turn, and records the next generation, with the reason `sweep_result_changed`, only when the result differs in substance; in Automatic it posts what has become certain as a first evaluation would. It never asks a model, and it leaves decisions a person has handled, documents with an executed or undone decision and failed executions alone. `run_sweep` reports `rechecked` and `changed`, `health` the open decisions past the age limit as `left_for_person` ([Engine](docs/en/engine.md#second-look-at-open-decisions)).
- Create Rule from This Decision: on a decision on which no rule matched, or whose document a person posted, the manager opens a new draft rule in the mode Shadow, prefilled with the trigger, conditions on the facts that identify the case, the action the posted voucher suggests and a key; nothing is saved until the manager saves it. A trigger declares the facts that identify a case (`identity`), and a comparer may describe the voucher a person posted (`describe`) and suggest its action (`suggest`).

### Changed

- A rule whose conditions are unknown is a candidate only when what is known supports it: a group of its conditions has more rows that are true than rows that are unknown, or the rule waits for the answer of its model step. Otherwise the case is none unless another rule is a candidate, and the decision names the rule with the facts it lacked (`rule_not_evaluated`) ([Rule model](docs/en/rules.md#outcomes)).
- In the mode Shadow a failed check that only decides whether a person confirms leaves the decision certain and is named with `confirmation_needed`, and the hit-rate gate counts such a decision; in the modes Proposal and Automatic nothing changes, and without a cap nothing is posted without a person.
- The facts of the payment service are known to be empty for a row on another Bank Account than the service's, so that the rules of the service are false for it instead of unknown ([Accounting pack](docs/en/accounting.md#facts)).
- A cap of automatic execution that is not set fails the check `bank.amount_cap` with `amount_cap_not_set` instead of `setting_invalid`.
- The starter rule of bank fees also takes the bank's closing of the account (Abschluss, Rechnungsabschluss, Abschlussposten, Kontoabschluss), more compound words of fees, and leaves a row that names interest to a person; a site that loaded the starter rules before changes its fee rule by hand ([Starter rules](docs/en/accounting.md#starter-rules)).
- A decision a later evaluation supersedes shows as Superseded whatever its mode, and confirming or changing a superseded proposal names the newer decision.
- The status in the README, the documentation and the security policy no longer says that the app automates nothing and has no release: it decides submitted bank transactions by rules, is not ready for production and has only run on test sites.
- A decision says whether its voucher was proposed, posted, posted and taken back, posted with a person's own values, or would be posted in the mode Shadow, in its headline and in the title of its voucher; a posted voucher is linked in the first line of the block.
- A party reads with its name and number, such as Example Customer GmbH (10004), and an invoice as ERPNext names it, both linked, wherever a decision names them; the names are read when the decision is shown, only where the user may read them, and are never stored. Every amount in a sentence carries its currency.
- The status of a shadow decision says agrees, disagrees or not compared yet, and the list shows the status in the words of the form.
- A shadow decision that disagrees links the voucher a person posted and shows it next to the voucher that would have been posted, with each line that differs marked in words, for a user who may read it.
- After Evaluate Again the form offers to open the new decision once it exists.
- The list of decisions gives the summary of the document the room: the outcome and the ID are no longer columns, and the mode with the rule's title has a fixed width.
- The editor of the own banks offers only enabled company Bank Accounts and keeps its text areas compact; the table of liability accounts shows the label of a role.

## [0.2.0] - 2026-11-30

### Added

- A decision reads as a bookkeeper would judge it: its form begins with a headline in two sentences (what the document is, what is proposed), the document with what is known and what is not, the proposed voucher with its lines in debit and credit and their sums or one sentence why there is none, the reasons in plain sentences, the checks with those that did not pass first and those that could judge nothing apart, what happened, and last the technical details; in the language of the user, with amounts and dates as the site writes them.
- Optional declarations with which a pack says how its decisions read: `describe` on a trigger and on an action, `title` and `explain` on a check and `explain` on a comparer; the accounting pack declares them all, with a sentence for each of its reason codes, and a pack without them is shown from its facts and its preview.
- The list of decisions shows per row the date, the amount, the counterparty and a short text of the document and the title of the rule, fetched once per page.
- The own banks and the liabilities of the Bank Posting Settings and the parameters of a rule are edited without writing JSON: a summary on the form, with masked IBANs for the own banks, and an editor in a dialog. The own banks have a section for each company Bank Account of the company; the liabilities a table of the accounts by role, with a search of the accounts the settings take, and the list of payees; the parameters a field for each parameter the action declares, read exactly, with everything else kept as JSON. Apply names each problem of the validation with its row in the language of the user and only sets the field; Show as JSON keeps the stored value reachable, and its format is unchanged.
- Actions declare their parameters with key, type (check, number, lines or text), label, help text and placeholders; the six actions of the accounting pack declare theirs in English and German.

### Changed

- Confirm shows the proposed voucher again, and Change lists the parameters the action takes with their declared labels and help texts. The stored fields of a decision are folded below its presentation.

### Fixed

- The accounting pack refused every account of type Tax, so a liability account typed Tax could not be named in the Bank Posting Settings and its payment could not be configured. A liability account of the settings may now be of type Tax when its root type is Liability, and only the debit of a liability payment may post to it; the settings, the check `bank.no_tax_line` (with the new reason `tax_liability_debited`) and `execute` before and after posting, with the account types and settings of the site, apply the same rule. Every other tax line stays refused, and the starter rules still ship no rule for the VAT prepayment.

## [0.1.0] - 2026-11-29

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
- The shadow comparison of the accounting pack: its comparer tells the engine whether a person reconciled the row of a shadow decision with exactly the voucher of its preview in substance, or otherwise, each with a reason code and the voucher compared with, or that the row is not reconciled yet.
- The starter rules of the accounting pack: one draft rule in the mode Shadow for each case the pack posts (transfers between own accounts and with the payment service, the payment of one sales or purchase invoice, bank fees, interest, wage tax, social security and net wages), which the manager loads into a company with Load Starter Rules in its Bank Posting Settings. They name no account, never overwrite a rule key, are never released by the loading, and a rule whose settings are missing is named with the setting it needs.
- The check `bank.counterparty_of_party`: the payment of an invoice is posted without a person only when the payer's IBAN is an IBAN of the invoice's party.
- The card Open Proposals in the workspace, which counts the proposals that wait for a person; a proposal that a later evaluation of its document supersedes is no longer in the review queue.
- The scenario suite on the bench: the cases the pack posts and their near misses from the row to the voucher and its undo through the engine, and a rule from shadow through the comparison to the hit-rate gate.
- The page First steps for bookkeeping.
- Model steps: a rule may ask a language model one bounded question, declared by its prompt template as a choice among allowed values from a parameter or a fact, a classification into fixed labels, or an extraction into typed fields with bounds. The answer is read strictly and becomes facts that the conditions, the action and the checks use; the template sends only the facts it names, may require some and may send a redaction instead. The model is asked once per decision, only for a matching rule and only when the company allows model steps, through one adapter to the Flow Models of Frappe's Flow module, in the evaluation job; a rule with a model step yields to a deterministic rule that matches. The template, its version, the model by title and model id, the facts sent, the raw answer, the duration, the question and the facts the answer added are recorded with the decision, the stored answer is never asked again, and a case without a valid answer is a proposal with its reason. The hit-rate gate counts a model by title and model id and leaves out shadow decisions without a valid answer. The rule form offers the model step only while the company allows it, and the decision form shows the facts sent and the raw answer. The accounting pack declares the example template `bank.row_kind` and the action `bank.label`, which only labels a proposal.
- An action that never does anything declares `compared=False`, and the sweep never compares its shadow decisions; the sweep asks again, bounded per run, about a compared shadow decision whose compared document has been cancelled or deleted, and withdraws its result while nothing new has been done, so that the hit-rate gate follows.
- Documentation in English and German, with a test that keeps both languages in step.
