# Changelog

[Deutsch](CHANGELOG.de.md)

All notable changes to Automatisierungsbote are recorded in this file. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). The German mirror is [CHANGELOG.de.md](CHANGELOG.de.md); a change is entered in both in the same pull request.

## [Unreleased]

### Added

- The Frappe app for Frappe 16 and ERPNext 16: module, workspace, sidebar, entry on the rail of the desk and the block "About Automatisierungsbote" with the installed version, in English and German.
- The registry of the core: packs register named fact providers, actions and checks; a name is unique within its kind, and the listing is sorted.
- The accounting pack, which registers nothing yet.
- The decisions of the accounting pack on bank data, as pure functions with reason codes: normalisation of IBANs, amounts, currencies, references, invoice numbers and periods; transfers between own accounts, bank to bank and payment service to bank, with the posting of each leg through the transit account and the open transit balance; the payment of exactly one open invoice; bank fees and interest; payments against posted liabilities; and the guards before an automatic posting.
- Documentation in English and German, with a test that keeps both languages in step.
