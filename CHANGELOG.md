# Changelog

[Deutsch](CHANGELOG.de.md)

All notable changes to Automatisierungsbote are recorded in this file. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html). The German mirror is [CHANGELOG.de.md](CHANGELOG.de.md); a change is entered in both in the same pull request.

## [Unreleased]

### Added

- The Frappe app for Frappe 16 and ERPNext 16: module, workspace, sidebar, entry on the rail of the desk and the block "About Automatisierungsbote" with the installed version, in English and German.
- The registry of the core: packs register named fact providers, actions and checks; a name is unique within its kind, and the listing is sorted.
- The accounting pack, which registers nothing yet.
- Pack declarations in the registry: triggers, fact providers with typed facts, actions with build, execute and undo, checks with the actions they apply to, and prompt templates with id and version; `build` refuses declarations that name what no pack declares.
- Conditions of a rule: groups of rows with the operators equals, in, starts with, ends with, contains, regex, between, greater than, less than, is set and is not set, checked against the fact types before release and evaluated in three values, where a missing fact is unknown and never makes a positive condition true.
- A safe subset of regular expressions for conditions, matched in time linear in the length of the text.
- Rule versions: a stable key, versions from 1, a canonical content and its SHA-256, and the check of a rule against the registry before release.
- States and modes of a rule with their transitions and roles, the outcome classes certain, proposal, candidate and none with the master switch of the company, the decision record with its canonical form, duplicate key and loggable fields, and the hit-rate gate from shadow to automatic.
- Documentation in English and German, with a test that keeps both languages in step.
