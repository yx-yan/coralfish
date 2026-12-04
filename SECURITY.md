# Security policy

## Supported versions

Only the latest release on `main` receives fixes.

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository ("Security" tab → "Report a vulnerability"). Do not open a public issue.

Include the version or commit, steps to reproduce, and the impact you expect. You should get a first
response within a week.

## Scope

In scope: bypassing an approval gate, escaping the project workspace, leaking API keys, cross-project
data access, executing code or commands, and prompt-injection paths that lead to any of these.

Out of scope for v0.1: attacks that require network access to an instance that was deliberately
exposed beyond `127.0.0.1` (the app has no authentication and says so), and content quality of model
output.

The threat model and enforced controls are described in [docs/security.md](docs/security.md).
