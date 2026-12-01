# Documents pack

[Deutsch](../de/documents.md)

The documents pack (`automatisierungsbote/packs/documents/`) is the chain from a file that arrives in the incoming folder to a purchase invoice. This page describes the intake (the folders, how a file becomes a case, which company and which day it belongs to, how files that arrive together are one case, and what happens to a file today) and how the readings of a document are settled into a record. The parts that apply the fixed rules and book are described where they are built.

The pack is called "Documents" ("Belege" in German). It is registered in `packs/documents/__init__.py`, which names what each part of the chain declares in one function (`intake_declarations` for the intake), so that a part is added by naming its function in `declarations`. It declares the trigger `documents.file_received`, the fact providers `documents.intake` and `documents.document`, the prompt templates `documents.structure` and `documents.line_accounts` and the context blocks of both (`question_declarations`); it declares no action, check or rule yet.

## The folders

The intake uses two folders of the file manager, both private. They are made when the app is installed and, on a site that had the app before, by the patch `make_incoming_folders` at the next migrate; a folder that exists is left as it is.

- **Incoming Documents** (German title "Belegeingang") is where files arrive.
- **To Clarify** (German title "Zu klären") lies in it and holds a file the intake could not place, with a comment on the file that says why. Nothing in it is a case. A person who moves a file back into the incoming folder has it picked up by the next sweep.

The folders are ordinary Files with `is_folder`; the app adds no DocType and no field. The German title comes from the translation of the folder name, not from a second folder. Removing the app removes the two folders when nothing lies in them, and leaves the documents of a person alone.

Below the incoming folder:

- a sub-folder named exactly like a company is the **folder of that company**;
- any other sub-folder, directly below the incoming folder or below the folder of a company, is one **bundle** ([below](#bundles));
- a file that lies in the incoming folder or in the folder of a company itself is a bundle of one.

## Which file is a case

A File inserted into the incoming folder starts an evaluation through the insert event (`after_insert`, [Engine](engine.md#the-hook)). The filter of the trigger reads the file's own fields: it is a case when it is no folder, is not attached to a record, and lies in the incoming folder or below it but not in To Clarify. The app never writes into the incoming folder; a page it renders or a file it attaches to a record is attached or lies elsewhere, and so is never a case. In a bundle folder the filter asks the database once, to find out whether the file leads its bundle.

## Company and day

A File has no company and no date, so the trigger computes both.

- **Company:** the company whose folder the file lies in; otherwise the one company whose settings allow model steps. Without a folder of a company, a site with several such companies, or with none, cannot tell which company a file belongs to. Such a file is moved to To Clarify when it is inserted, with a comment that names the reason (`company_unknown` or `company_none`), and no evaluation starts. Put the file in the folder of its company, or in the incoming folder once only one company allows model steps.
- **Day:** the day the file arrived, the day it was made. The company's Evaluate From applies to it as to any document.

For the sweep the trigger names a query (`Trigger.missed`): the files that arrived from Evaluate From in the folder of the company and, where the company is the one that allows model steps, those in no folder of a company; the engine adds the exclusion of the files that have a decision and asks the filter and the scope again for each.

## Bundles

Files that arrive together are one case, not several: a PDF and a separate XML of the same invoice are one document. A bundle has no record of its own. It is the sub-folder and the files in it, and the **lead** is the first file of the folder by the time it was made and then its name, so that of two files with exactly the same time the one with the lower name leads. The hook, the job and the sweep all order the folder this way, so a bundle has one lead and gets one decision. Only the lead is a case; the evaluation reads the other files as its members and records them in the decision, so that one decision covers the bundle.

How files come to be in one folder:

- **Upload from the list of Purchase Invoices:** the action Upload Documents sends all files of one upload in one request, and the server stores them in a new sub-folder of the folder of the company, `Upload <date> <time> <token>`, in one transaction, so that the evaluation that follows the commit sees the whole bundle.
- **A sub-folder made by a person:** files put into one sub-folder one after another are one bundle; the lead is the first of them. Such a bundle is not evaluated while its files arrive: the hook schedules nothing for it, and it is evaluated only when no file has been added to the folder for 3 minutes (`SETTLE_SECONDS`), by the next sweep. A file that arrives after the lead was evaluated is a member of a bundle that has a decision already and is not evaluated again by itself.
- **Later, the attachments of one e-mail** ([below](#the-e-mail-path)).

### What each file of a bundle is

The decision records, for each file of the bundle, its File, its name, the SHA-256 of its content, its role and the reason where there is one (`bundle_files`). The reader of e-invoices (`einvoice.read`) decides the role:

- `data`: an XML file that is an e-invoice of EN 16931 (CII or UBL);
- `embedded_data`: a PDF that carries such an XML;
- `unreadable_data`: an XML file, or a PDF carrying one, that cannot be read; the reason is that of the reader (`not_xml`, `doctype`, `not_an_einvoice`, `too_large`, or `no_content` for a file that was not read);
- `document`: a PDF without an XML, or an image;
- `other`: anything else.

An XML that cannot be read never lets the bundle pass silently: the bundle is held with the code `xml_unreadable`, which is the fact `bundle_hold`. A bundle with more than 50 files is read up to 50 and held with `bundle_too_large`. Pairing a PDF with its separate XML by number and totals, and what to do when they differ, belong to the parts that read and decide; the roles are what they start from.

### Facts

| Fact | Meaning |
|---|---|
| `intake_file_name` | The file name of the lead. |
| `bundle_size` | How many files the bundle has. |
| `bundle_data_files` | How many of them carry an e-invoice. |
| `bundle_files` | The files of the bundle as JSON, each with File, name, role, hash and reason. |
| `bundle_hold` | Why the bundle is held: `xml_unreadable` or `bundle_too_large`; empty otherwise. |

### Filing by hand

Make one sub-folder for each bundle of documents (the PDF and the XML of an invoice, or the attachments that belong together) and put its files in. The bundle is evaluated once the folder has been quiet for 3 minutes, and the sweep that takes it up runs every 15 minutes, so it is evaluated between 3 and 18 minutes after the last file arrived (on average about 10 minutes). Adding a file to the folder restarts the wait while the bundle has no decision. A single file put directly into the incoming folder or into the folder of a company, and an upload from the list of Purchase Invoices, are evaluated at once and do not wait.

## What happens to a file

1. The file is inserted into the incoming folder, by an upload, by the file manager or by a patch. If its company cannot be told, it moves to To Clarify with a comment, and nothing more happens.
2. Otherwise the hook schedules the evaluation for after the commit, for the company and the day computed as above, except for a bundle a person made, which waits to settle; the sweep schedules every 15 minutes the files the hook missed and the bundles that have settled.
3. The job reads the files of the bundle, gives the facts above to the engine and evaluates the rules of the company on the trigger `documents.file_received`.
4. With no rule released for the trigger, the result is the decision `none` with the reason `no_rule_matches`: a clean decision, not an error. It is recorded once for the file, and neither the sweep nor a second look at open decisions records another one while nothing changes.

Starter rules, templates and actions of the chain are added by the parts that build them; a rule on this trigger is written and released as for any other ([Rule model](rules.md)).

## Upload from the list of Purchase Invoices

The list of Purchase Invoices has the action **Upload Documents**. Its dialog asks for the company (the user's default is preset) and takes several files, chosen or dropped. One upload takes at most 50 files of the types PDF, XML, PNG, JPEG and WEBP, each at most 25 MB; a file that is not taken refuses the whole upload before anything is written. The method `automatisierungsbote.documents_upload.upload_documents` needs the right to make Purchase Invoices and to read the company, and stores the files as private Files in the new bundle folder.

## The e-mail path

An e-mail account for documents is not named or approved yet, and the app does not read mail. The seam it leaves is the bundle: the attachments of one e-mail are one bundle, so whatever collects them stores them in one sub-folder of the folder of the company, in one transaction, exactly as the upload does (`documents_upload.upload_documents` shows how), and the rest of the chain needs no change. The lead of such a bundle is its first attachment.

## Readings and the consensus

A document is read twice, from its text layer and from its page images, and the two readings are settled into one record. The pack asks the question once: `structure(load)` in `structure_templates.py` is the template `documents.structure` (version 1) with a text reading and a reading of the page images, `core_fields` from the structure definition, and the answer of `schema.record()`. The engine asks every reading of the model of the company and, where the company names a second one, of the second as well ([Model steps](model-steps.md#readings-and-a-second-model)). A file without a text layer has no text reading, so the template is not asked and the file stays with a person. The two single-reading templates, `documents.structure_text` and `documents.structure_pages`, stay as the parts the readings are made of; the pack declares `documents.structure`.

### What the engine does and what the consensus does

The engine settles the answers of one template, field by field: silence does not contradict a value, lists are compared entry by entry, and the settled answer takes the first value any reading gives. It compares what it is given exactly. So the template names to the engine only the fields whose text the instruction fixes (`consensus.ENGINE_FIELDS`: the document type, the issue date, the currency and the kind of the addressee); a reading that disagrees there is `readings_disagree` before anything else.

The rest is `consensus.py`, a module without Frappe that calls the engine's own function, `readings.settle`, so that the comparison is not written twice. What it adds is what a booking needs and a single question does not know. It first brings each reading to a canonical form: amounts to the cent without sign, rates without trailing zeros, identifiers and IBANs without blanks and punctuation, units to their group (`H87`, `EA` and `Stk` are one), names without case, accents and punctuation, the rows of the VAT breakdown in the order of their rates. The names of one party that contain each other (or are at least 92 % alike) are made one. Then `settle` compares the canonical readings in `CORE_FIELDS`: type, number, date, currency, the number of the preceding invoice, seller and buyer (name, VAT ID, tax number), the kind of the addressee, the debited account and mandate, the four totals and the VAT breakdown. A street, a reference, a note or an exemption wording never unsettles a document.

`settle_document(readings, reference, einvoice=None, bundle_hold=None)` takes the valid answers of the readings as the engine records them (`Given(label, facts)` with the labels `text`, `pages`, and `text#2`, `pages#2` for a second model; `given_of` makes one from a structure and `structure_of` turns facts back into one), the day the document is judged on, the structure of the e-invoice where the bundle has one and the `bundle_hold` of the intake. The result is a `Consensus` in one of four states.

| State | Meaning |
|---|---|
| `settled` | Core and lines are settled. `structure` is the record of the document. |
| `settled_without_lines` | Core, totals and VAT breakdown are settled, the lines are not ([below](#settled-without-lines)). |
| `held` | The document is held for a reason that is no question of agreement. |
| `not_settled` | The readings do not settle the document. |

### The rules

- **A reading that fails its checks is not usable** (`reading_checks`: the amounts are numbers, the lines add up, base times rate is the tax, net plus VAT is the gross total, the IBANs and VAT IDs are well formed, the dates are plausible, the further documents are counted). A reading that fails only the checks of its lines is used without them and the observation `reading_lines_dropped` says so.
- **Rule A.** At least one usable text reading and one usable reading of the page images, none of which contradicts another in a core field. Otherwise `no_reading`, `readings_unusable` (with the codes of the failed checks per reading), `reading_kind_missing` (which kind) or `readings_disagree` (which readings differ in which field, as the engine words it). With a second model all four readings must agree.
- **Confirmed values.** A money or identity value (number, date, the seller's VAT ID or else tax number, the four totals, the debited account, the kind of the addressee, the VAT breakdown) that only one kind of reading gives is not confirmed: `core_field_weak` with the field. Another core value needs two readings. A value a booking cannot do without (number, date, net and gross total, seller name) that no reading gives is `core_field_missing`. A value no reading gives and a booking does without is silent. The settled document must itself pass its checks, or it is `settled_checks_failed`.
- **The e-invoice is the data where there is one**, standalone or embedded in a PDF. Its own checks must pass, or the bundle is held with `xml_unreadable` and the codes of the failed checks; an XML is never treated as absent. Readings are then not needed. What the page says differently is an observation (`page_differs_from_xml`, the field and the reading), not an error, with one exception: when the page readings agree with each other (a text and an image reading, none contradicting) and contradict the e-invoice in the number, the date or one of the totals, the document is held with `xml_differs_from_page` and the fields.
- **The payment method.** A printed direct-debit statement wins over the code of the e-invoice, and over a reading without one. A reading counts as printing it when it says `direct_debit` and prints the statement, the debited account or the mandate. The result is `direct_debit` and the record names the override (`overrides`, `payment_means_from_statement`).
- **Accounts.** An account only one kind of reading prints is dropped, with the observation `account_unconfirmed`; it never blocks.
- **Several documents in one file** hold the document with `several_documents_in_file`; the count is the largest any reading gives, and the reading that lists the most gives their kind, pages, number and total. Readings that are not usable count as well. A **bundle hold** of the intake (`xml_unreadable`, `bundle_too_large`) is the reason, before any other.

### Representation differences

The same fact written differently is no contradiction. Values are compared in the canonical form above. Lines are compared by quantity, unit price, net amount and VAT rate only; a quantity and a price whose product is the net amount stand aside for the net amount, so that a price per hundred and a price per piece are one fact; the unit, the position, the names and the descriptions are not compared. A line that one reading prints and another prints as a charge in the totals block (the net amount equals `totals.charges` and takes the readings to the same number of lines) is taken out of the reading that prints it as a line, and the observation `charge_printed_in_totals` says so; where the charge fits more than one line, nothing is guessed. The same pairing applies between the page and an e-invoice.

### Settled without lines

A document is not stuck only because of its lines. When the core, the totals and the VAT breakdown are settled and the lines are not (`lines_missing`: no reading has lines; `lines_not_confirmed`: only one kind has them; `lines_disagree`: the readings contradict each other in a line; `lines_checks_failed`: the settled lines do not add up to the totals), the state is `settled_without_lines`: the record has no lines, `reason` is the reason of the lines, and `rate_lines` holds one `RateLine(category, rate, net, tax)` per row of the VAT breakdown (for a document without VAT and with equal net and gross total, one line at rate 0). A later draft can book one line per tax rate and mark it as made from the totals. Where even that is impossible, the document is `not_settled` with `no_rate_lines`.

## The record

`record.py` makes the settled document and how it came about a JSON attachment of the case. `build(consensus, bundle_files)` makes the record as plain values, `dump` writes it as canonical JSON (sorted keys, no blanks), `load` reads one back and refuses a text that is no record of this layout, and `write(consensus, store, bundle_files)` hands the name `document-record.json` and the bytes to the `store(name, content)` of the caller, which attaches them as a private file. A record holds:

- `format` (the layout, 1), `state`, `settled`, `lines_settled` and `reason` (`code`, `detail`);
- `document`: the settled structure of `schema.py`, or none;
- `data_source` (`einvoice` or `readings`), `einvoice_fields` (the fields that came from the e-invoice) and `overrides` (the fields that came from elsewhere, such as `payment.means`);
- `readings`: for each reading its label, whether it was usable, the codes of the core checks it failed and whether its lines were left out, never its values;
- `observations`, `rate_lines`, `further_documents` and `further`, and `bundle_files` as the intake recorded them.

No reason and no observation carries a value of the document, only codes, fields and reading labels.

## Facts of a consensus

`facts.py` declares the scalar facts of a consensus for conditions (`FACTS`) and gives their values (`facts(consensus)`). A value the document does not give is empty, and so is every value of a document that is not settled.

| Fact | Meaning |
|---|---|
| `reading_settled`, `lines_settled` | Whether the document is settled, and whether its lines are. |
| `reading_state`, `reading_reason` | The state and the reason code. |
| `document_type`, `document_number`, `document_date`, `document_currency` | The type, number, issue date and currency. |
| `total_net`, `total_vat`, `total_gross` | The totals. |
| `seller_name`, `seller_vat_id`, `seller_tax_number` | The identity of the seller. |
| `addressee_kind`, `payment_means` | Who the document is addressed to and how it is paid. |
| `further_documents` | How many further documents the file holds. |
| `einvoice_present` | Whether the data are an e-invoice. |
| `observation_count` | How many observations the consensus recorded. |

The pack registers no provider for these facts. A consensus is made from the readings a decision has recorded, which no provider sees before the evaluation, so an action that settles the readings and writes the record calls `facts` and adds the result to the facts of the case.

## Account per line

`line_accounts.py` is the model step that assigns an account to each line of a settled document and names the tax case of the document: the prompt template `documents.line_accounts` (version 1). It books nothing. Its result is a structure of lines, `Assignment`, that a later action turns into a draft invoice. The template reads text only (one text reading, no images) and is declared as a value; the pack does not register it yet (see [What is still missing](#what-is-still-missing)).

### What is decided before the model is asked

The fixed rules of `fixed_rules.py` run first: who the addressee is, the seat of the issuer and with it the tax case or the tax cases the model may choose among (including `third_country_goods`), the lines that are devices of the ministry list (fixed assets with a useful life of one year whatever the amount) and the limit of 800 EUR net per piece for any other durable good. A document they hold (the addressee is not the company, the seat is unclear, the VAT is unreadable) is not asked and is held with the reason of the rule. A document that is not settled is not asked either.

### The request

The request is the fixed task, the guidance, the rule sheet and one marked data block. The template declares its pieces as context blocks (`CONTEXT_BLOCKS`), each made by one function: the rule sheet, which an operator can switch off, the lines, the fixed decisions and the chart, which cannot be switched off, and the rest, on by default. An operator's text extends or replaces the guidance, never the task. A test holds the request of the default setup to a golden text. Whatever a third party wrote is only ever a JSON string inside the block.

| Block | What it holds |
|---|---|
| `document_summary` | Type, number, date, currency, whether the lines are settled, the totals, the VAT rows and the first four notes. |
| `seller_party` | The seller as printed, whether the master data know it (`new seller` if not), and the kind of addressee. |
| `line_items` (required) | Each line with its name, description, quantity, unit, list price (`unit_net_price`), allowance, charge, net amount and VAT rate apart, marked `fixed` for a device and `not_settled` for a line that does not add up. |
| `supplier_history` | The latest 14 earlier lines of the supplier strictly before the date of the document, each as `date \| text \| account \| tax case \| net`. |
| `company_history` | How the company booked before: the 30 most used groups of account and tax case, with the count and the latest texts as examples. |
| `tax_decision` (required) | The tax case when it is fixed, or the cases to choose among, why, and what each case means. |
| `account_chart` (required) | The accounts the model may choose from, with the names the company gave them. |

By default the chart is limited to the postable expense accounts of the classes 3 and 4 and the fixed asset accounts 0010 to 0499, the numbering of the German standard chart SKR03. `ChartLimits` makes both a parameter, so that another chart offers its own range, or all of its postable expense accounts.

The request has the limits 32000 output tokens and 600 seconds: a model that reasons first needs far more than its answer.

### The answer

The answer is a tolerant record: the tax case (one of the values the rules allow, or `unknown`), a reason, and one entry per line with `line`, `account` (the key of an offered account: its number, or its name where it has none; empty holds the line), `asset` (`yes`, `no` or `unknown`: whether the line is a durable movable good; only the asset rule needs it) and a reason. A number given for a text and a word outside a closed list are repaired and recorded; every other deviation is no valid answer.

### Fixed rules after the answer

`apply_answer` applies the fixed rules to the answer again. An answer that contradicts them is held with the reason of the rule and nothing is booked from it:

- a tax case the rules do not allow, `unknown` or no tax case (`tax_case_contradicts_rule`, `answer_unknown`);
- goods of a foreign seller that prints domestic VAT, unless the answer is the domestic case and the invoice names a domestic tax number or VAT ID (`foreign_goods_domestic_vat`);
- an asset account on a line that is an expense, or an expense account on a line that is a fixed asset, by the asset rule with the flag of the answer (`asset_rule_contradicted`); a durable good without a price to apply the limit to is held (`asset_value_unknown`). The line that contradicts is held with the same code.

A line is held, without holding the document, when its entry names no account (`line_no_account`), names one that was not offered (`line_account_not_offered`), is missing (`line_not_answered`), is given twice with different accounts (`line_answered_twice`) or does not add up (`line_not_settled`). The codes are part of the public contract.

### Line discounts

A line keeps what it prints apart: the list price (`price_list_rate`), the allowance, the charge and the net amount are separate values of `BookedLine`, and no allowance is folded into an amount. `line_check` tests quantity times price, less the allowance and plus the charge, against the net amount within two cents. A line that fails it is not settled: its account is held and `lines_settled` is false. Nothing is guessed: where the reading gives no allowance although quantity times price differs from the net amount, the line fails and a person decides. A line without a price or a net amount cannot be checked and is not marked. The instruction tells the model that a line that prints a list price and a discount shows both.

### A document settled without lines

For a document that is settled without lines (the totals and the VAT breakdown are settled, the lines are not) the question has one line per tax rate, named `Total at VAT rate <rate> %`, with the net amount of the rate; the request says that the lines are not settled. These lines are not devices, carry no quantity and cannot be checked; a durable good among them is held because the limit needs a price per piece. Their `lines_settled` is false, so a rule that asks for settled lines never lets such a document pass.

### The rule sheet

`rule_sheet.py` holds the guidance of the template: sixteen rules of tax and accounting, each marked `FIXED` (the program decided it and checks the answer) or `MODEL` (the model decides using the rule), with the statutes and guidance they rest on (UStG, UStAE, UStDV, VersStG, EStG, HGB and the letter of the Federal Ministry of Finance of 22 February 2022 on computer hardware). A rule of law names its statute or guidance; the two rules that rest on practice (the usual account of a supplier, conversion differences) say "practice of the company's books". The sheet states the seat of the issuer as the fixed rules decide it (the printed address; a VAT ID of another region than the address holds the document) and names both values for goods and services of a seller outside the EU that prints German VAT (`third_country_rc` and `third_country_goods`); a test derives every tax case the fixed rules can offer and asserts that the sheet or the instruction explains each. The sheet has a version, `sheet-2026-12-02-c`; a change of its text is a new version, and a test pins the version together with the SHA-256 of the text. The request names the version as the fact `rule_sheet_version`.

The sheet is the block `rule_sheet` (`SHEET_BLOCK`), on by default, so that an operator can tick it off for the question.

### Gate facts

`apply_answer` returns the facts a rule may test. A starter rule that expresses the production gate asks for the majority account, the tax case of the latest earlier lines and a settled reading: `account_is_majority` and `tax_case_is_latest` and `reading_settled`.

| Fact | Meaning |
|---|---|
| `account_is_majority` | Every chosen account is the supplier's majority account (`history.majority_account`: at least two thirds of at least two earlier lines). False with a held line, with a tied history and for a supplier split over accounts that has no majority. |
| `tax_case_is_latest` | The tax case is the tax case of the supplier's latest earlier day (`history.latest_tax_case`), compared through the tax template of each case. False where that day has two cases, and without history. |
| `fixed_rules_respected` | Neither the rules before nor the check after held the document. |
| `lines_held` | The number of lines that are held. |
| `supplier_new` | The supplier has fewer than two earlier lines before the date of the document. |
| `reading_settled`, `lines_settled` | From the consensus (see above); `lines_settled` is false too when a line does not add up. |

### What is still missing

The template is registered with the chain below. What the next package provides: the actions that draft the invoice, attach a duplicate and file a document away, the checks, the comparer and the starter rules, the German texts of the reason codes, and the field that links the invoice to its decision.

## The two questions as one chain

A model step asks one question per case, and a document needs two: its structure, then the account of each line. The second question is the follow-up of the first ([Model steps](model-steps.md#a-question-that-follows-a-question)): `documents.structure` names `documents.line_accounts` as its `then`, and `chain.py` is what lies between them. A rule takes `documents.structure` as its model step, with the answer named `reading`, and tests the facts of both answers.

### Facts of the document

The fact provider `documents.document` (`document_facts.py`, `chain_site.py`) gives what the first question sends and the stage needs:

| Fact | Meaning |
|---|---|
| `document_company` | The company the file belongs to. |
| `document_received` | The day it arrived, the day the readings are judged on. |
| `document_file` | The File that is read: the first file of the bundle that is a PDF or an image. |
| `document_text` | Its text layer, where that is a text and not the remains of a scan. |
| `page_total`, `page_count` | The pages the document has, and how many of them are sent as images (at most 8). |
| `company_master_data` | The master data of the company the model is told of: its name, VAT ID, addresses and own bank accounts, and the other companies of the site as the group. |

A bundle of an XML file alone has no file to read, so the questions are not asked of it and it stays with a person; the same holds for a PDF without a text layer. `chain_site.file_bytes` returns the bytes of a File for the template that reads the pages, and only for a user who may read the File.

### The stage between the questions

When the readings of the structure are settled, the engine hands the stage (`chain.stage`) what each reading gave. It makes:

- the consensus of the readings, with the e-invoice of the bundle where there is one ([above](#readings-and-the-consensus)), and its facts;
- the supplier the seller is (`supplier`, `supplier_match`; the supplier is only read, never made or changed) and whether the document has been seen before (`duplicate_of`);
- the route of the document, `document_route`: `book` for an invoice, receipt or credit note, `attach` for one seen before, `propose_tax_change` for a credit note of the tax alone that names an invoice, `file_away` for what is no invoice (a proforma invoice, an order confirmation, a reminder, anything else) and `hold` for everything else, with `hold_reason`: a consensus that is not settled, an invoice and a credit note under one number, a document the fixed rules hold (the addressee is not the company, the seat of the issuer is unclear, the VAT is unreadable), a credit note of the tax alone without an invoice, and a type that is booked by no route, such as a correction. The type decides before the duplicate, so a reminder that prints the number of an invoice is filed away and not attached;
- for a document that is booked, the request of the second question, with the chart of the company, the earlier lines of the supplier and of the company, and the tax template of each tax case.

The second question is asked only for a document that is booked. The addressee of a document is the company when the buyer it prints has the company's VAT ID or name (legal form aside); the model's reading of the kind of addressee must say so as well.

### What the answer concludes

After the second answer the fixed rules apply to it again (`line_accounts.apply_answer`), and the conclusion adds the gate facts (`account_is_majority`, `tax_case_is_latest`, `fixed_rules_respected`, `lines_held`, `supplier_new`, and `lines_settled`, which a line that does not add up makes false), the tax case (`tax_case`) with its template (`tax_template`) and the state of the assignment (`assignment_state`, `assignment_reason`). A document that is not booked has the gates only, all false. The settled record of the document (`document_record`) and the lines as assigned (`booked_lines`, each with what it prints apart, its account and why it is held) are facts too: the facts of a decision are the whole input of the action that drafts the invoice.

### The tax template

A tax template is classified by its rows, never by its name (`site_values.py`). A template without rows books no tax; a template with one row that adds a rate on the net total is domestic input tax at that rate; a reverse charge adds and deducts the same rate, but its rows do not say which reverse charge it is, so it stays unclassified. A document is booked with the domestic template of the one rate it prints where exactly one template has that rate; where two fit, or the document prints two rates, no template is chosen and the case is compared as it is, so that `tax_case_is_latest` is false.

### Time and the cross-check

The job of an evaluation may take as long as the calls of both questions together: the limit of each template for each of its readings and each of the models of the company, so up to 2 400 + 1 200 seconds with the limits the two templates ship (`engine._longest_call`). A cross-check on `documents.structure` asks both questions.
