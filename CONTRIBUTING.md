# Contributing to Automatisierungsbote

Issues and pull requests are welcome. Automatisierungsbote is a Frappe app that is meant to automate business transactions in ERPNext by rules; it is before 1.0, and its first production use is still ahead. This page describes how a contribution works and which rules apply. The rules apply to people and coding agents alike, see [AGENTS.md](AGENTS.md).

## Reporting problems and ideas

Please open an [issue from the templates](https://github.com/encircle360-oss/automatisierungsbote/issues/new/choose). **No real names, companies, IBANs, amounts, references, credentials or host names** in issues, screenshots, logs or pull requests; invented data is fine as long as it shows the problem. Security issues are not reported publicly but as described in [SECURITY.md](SECURITY.md).

## A pull request

1. **Branch by topic**, such as `registry-entry-description`.
2. **Test first.** Each change starts with a test that fails without it, as its own commit before the code. No existing test is weakened or deleted to get green. The modules without Frappe stay at 100 % line and branch coverage.
3. **One topic per pull request**, with its documentation in English and German and its entry in both changelogs (`CHANGELOG.md`, `CHANGELOG.de.md`).
4. **Check locally:** `pytest --cov` and `pre-commit run --all-files` at the root of the repository; whoever changes the Frappe parts also runs `bench --site <site> run-tests --app automatisierungsbote` or relies on the CI, see [Development](docs/en/development.md).
5. **Open the pull request.** The template asks for the change and a checklist. The CI must be green.
6. **Review.** A maintainer reviews every change before it is merged. New DocTypes and custom fields need the maintainer's approval before they are built.

## Rules in the code

- **Money is `Decimal`**, never `float`, and is never rounded silently.
- **Fail closed.** What is not certain is not posted automatically.
- **Nothing secret and nothing personal** in logs, exceptions or error messages.
- **English in the code**, English and German in the documentation, English source texts with German translations in the user interface.
- **Comments explain why**, never what, and never the history of a change.
- **No new dependencies without a reason.** What is added is pinned exactly and justified in the pull request.
- **Style:** `ruff` with the configuration in `pyproject.toml` (tabs, 110 characters, double quotes).

## Commits

Commit messages are English, in the imperative, in lower case, and complete the sentence "If applied, this commit will …": `test that a duplicate name is refused`, `list the registry by kind and name`. No ticket prefixes, no trailers. A message says what changes, and why when that is not obvious.

## Conduct

We treat each other with respect, take criticism of the work and not of the person, and assume that everyone does their best. Whoever does not keep to this is addressed by the maintainers and excluded if necessary.

## Licence of contributions

By contributing you agree that your contribution is published under the [AGPL-3.0-or-later](LICENSE), and you confirm that you have the right to contribute it under that licence.
