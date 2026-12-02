# Security

## Supported versions

Security fixes are made on the branch `main` and the newest release. Older versions are not maintained. Automatisierungsbote is before 1.0, and its first production use is still ahead.

## Reporting a vulnerability

Please do **not** open a public issue. Report it through GitHub's private reporting: ["Report a vulnerability"](https://github.com/encircle360-oss/automatisierungsbote/security/advisories/new) under *Security*. Only you and the maintainers of the repository see the report. Without a GitHub account, send a description to **oss@encircle360.com**.

Helpful are: the affected version, steps to reproduce, the possible impact and, if you have one, a proposal for a fix. Please send no real credentials, keys or business data.

We confirm the receipt as soon as possible, usually within a few working days, and agree the publication of a fix with you.

## What the project holds to

- Nothing that is not certain is posted automatically.
- No secrets and no personal data in code, tests, logs or error messages.
- Dependencies, CI tools and actions are pinned exactly; Dependabot, a secret scan (gitleaks), a dependency audit (pip-audit), a workflow audit (zizmor) and the Frappe semgrep rules run in the CI. CodeQL runs once the repository is public.

Vulnerabilities in Frappe or ERPNext themselves please report directly to the respective project.
