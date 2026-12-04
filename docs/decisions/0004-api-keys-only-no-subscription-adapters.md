# ADR 0004: Official APIs with API keys only; no subscription or CLI adapters

- Status: **Superseded** by [ADR 0007](0007-subscription-first-cli-gateway.md) (2026-12-04)
- Date: 2026-12-04

## Context

The author has personal ChatGPT, Gemini and Claude subscriptions and would like to use them. We
checked each vendor's current documentation (December 2026); see `docs/providers.md` for the
findings and sources.

## Decision

v0.1 integrates models only through official APIs authenticated with the user's own API keys:
OpenAI, Anthropic, Google Gemini, and any OpenAI-compatible endpoint. A Mock provider needs no key.
No adapter drives the Codex CLI, Claude Code, Gemini CLI or a web app with subscription
credentials.

## Why

- Anthropic does not permit third-party products to offer Claude.ai login or route requests through
  Free/Pro/Max plan credentials; it directs developers to API keys.
- Google's Gemini CLI terms name third-party software accessing the services behind Gemini CLI with
  its OAuth credentials as a violation.
- OpenAI's Codex docs support ChatGPT sign-in for Codex itself and recommend API keys for
  programmatic workflows; using ChatGPT credentials from another application is not documented as
  supported.
- An adapter that violates these terms could get the user's account suspended.

## Consequences

- Live mode costs money per token, separate from any subscription. The UI says so before switching.
- CLI-based adapters stay in the roadmap as *candidates* to re-evaluate if a vendor documents that
  use case as supported.
