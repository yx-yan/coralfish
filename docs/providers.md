# Model providers

## What is supported

| Provider id | Adapter | Auth | Status |
| --- | --- | --- | --- |
| `mock` | `providers/mock.py` | none | Default. Deterministic, labelled as simulated, reports no token usage. |
| `deepseek` | official `openai` SDK at `https://api.deepseek.com` (`DEEPSEEK_BASE_URL`) | `DEEPSEEK_API_KEY` | **Default for the built-in team. Verified live on 2026-12-04** (see below). |
| `openai` | official `openai` SDK, Chat Completions streaming | `OPENAI_API_KEY` | Implemented; unit-tested against a mocked HTTP transport. **Not yet verified against the live API.** |
| `anthropic` | official `anthropic` SDK, Messages streaming | `ANTHROPIC_API_KEY` | Implemented; unit-tested against a mocked HTTP transport. **Not yet verified against the live API.** |
| `gemini` | official `google-genai` SDK, streaming | `GEMINI_API_KEY` | Implemented; unit-tested with a stand-in client. **Not yet verified against the live API.** |
| `openai_compatible` | `openai` SDK with `base_url` | `OPENAI_COMPATIBLE_API_KEY` + `OPENAI_COMPATIBLE_BASE_URL` | Implemented; same code path as `openai`. Works with DeepSeek, Ollama (`/v1`), vLLM and similar. |

Agents choose a provider and a model id independently of their role. The default team uses DeepSeek:
`deepseek-v4-pro` for the Research Manager and the Engineer & Reviewer, `deepseek-flash` for the
Research Specialist (ids from DeepSeek's [Models & Pricing](https://api-docs.deepseek.com/quick_start/pricing)
page, read 2026-12-04; `deepseek-chat` and `deepseek-reasoner` are no longer listed there). Both
models think by default. The adapter keeps only the final answer (`content`) and treats streamed
reasoning as a heartbeat. The default team uses reasoning effort `low` and a 16,000-token output
budget per call; raise either per agent on the Agents page. **Model ids change
often: check the provider's model list before going live and edit them on the Agents page.**

### Live verification

`scripts/verify_live.py` makes one short real call and, with `--workflow`, runs the full demo
workflow in Live mode in a throwaway data directory (auto-approving both gates, capped at 15 calls
and $0.50). Results are recorded here only after a real run.

| Provider | Verified | Result |
| --- | --- | --- |
| deepseek | 2026-12-04 | **Pass.** Full demo workflow in Live mode: 8 calls, 0 failures, 4 tasks, 3 approval gates (2 gated file writes, 1 decision), report written; 308 s; estimated cost $0.099 at peak prices (upper bound). Models: `deepseek-v4-pro` (manager, engineer), `deepseek-flash` (researcher), reasoning effort `low`. |
| openai, anthropic, gemini | not yet | Covered only by mocked-transport tests. |

What the first live runs found (all fixed, each with a regression test; five failed runs before the
pass; $0.22 recorded at peak prices, plus five failed calls in the first two runs whose usage was
not recorded because of issue 4 below):

1. Reasoning models stream their thinking in `reasoning_content`; with only a total timeout the
   call looked silent and was cut at 180 s. Reasoning chunks are now heartbeats, with a 120 s idle
   timeout and a 900 s total timeout.
2. At the default reasoning effort (`high`) the engineer spent all 16,000 output tokens thinking and
   was truncated. Agents now have a `reasoning_effort` setting (default `low` for the built-in team),
   and truncation (`finish_reason=length`) is reported clearly and not retried.
3. Without a length instruction the engineer wrote a paper-length formulation and hit the limit
   again. Each purpose now has a length guideline in the system prompt.
4. Failed calls were recorded without their tokens, so cost totals were too low. Usage reported for
   a failed call is now recorded, and totals become "unavailable" when a real call fails without it.
5. JSON parsing now tolerates untagged fences and unescaped LaTeX backslashes, and tool calls can
   reference the reply with `"@output"` instead of repeating it.

Notes from the passing run: the researcher named some papers from memory but marked every one as
unverified, gave no DOIs and listed search queries; memory stored them as unverified. Agents wrote
some files outside the standard folders; the prompt now lists the folders (checked in Mock mode only).

For the Anthropic adapter, requests to models that support it include the server-side refusal
fallback (`betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`); a reply that still
ends with `stop_reason == "refusal"` is treated as a non-retryable failure.

## Token usage and cost

Each call is recorded in `model_calls`. Token counts are stored only when the provider reports them;
cost is estimated only when both token counts and a price for the model exist in
`config/pricing.json`. Anything else is shown as **unavailable**, never as zero. The price file ships
with Anthropic list prices and DeepSeek **peak** prices (cache-miss input), so DeepSeek estimates are
an upper bound: off-peak is half price and cache hits are much cheaper.

## Using existing subscriptions (research, December 2026)

The goal was to reuse ChatGPT, Gemini and Claude subscriptions. Findings from the vendors' own
documentation:

| Route | What the vendor documents | Decision |
| --- | --- | --- |
| Claude Pro/Max via Claude Code or the Claude Agent SDK | Third-party developers may not offer Claude.ai login or route requests through Free/Pro/Max plan credentials for their products, including agents built on the Agent SDK, unless approved; use API keys instead. | Not implemented. |
| ChatGPT plan via Codex CLI / Codex SDK | Codex supports signing in with a ChatGPT plan for Codex itself, and recommends API-key authentication for programmatic workflows such as CI. | Not implemented. API key only. |
| Google AI plan via Gemini CLI | Gemini CLI's terms state that accessing the services behind Gemini CLI from third-party software with Gemini CLI OAuth credentials is a violation. Headless mode is documented for the user's own scripting. | Not implemented. |

Also out of scope by policy: browser cookies or session tokens, reverse-engineered web APIs, and
any route that bypasses a vendor's authentication or plan limits.

Sources:
- Anthropic: [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview), [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- OpenAI: [Codex authentication](https://developers.openai.com/codex/auth)
- Google: [Gemini CLI terms and privacy](https://geminicli.com/docs/resources/tos-privacy)

**Future candidates** (only if the vendor documents the use case as supported): driving the
official Codex CLI or Gemini CLI as a local subprocess under the user's own account for the user's
own automation.

**Important:** a chat subscription does not include API credit. Live mode is billed per token by
each provider, separately from any subscription.

## Adding a provider

1. Implement `ModelProvider` (`name`, `simulated`, `is_configured()`, async `stream(request)` that
   yields `StreamEvent("delta")` and finally `StreamEvent("done", usage=...)`).
2. Map transport errors to `ProviderError(retryable=...)`.
3. Register it in `ProviderRegistry` and add its key to `Settings.secret_values()` for log redaction.
4. Add a mocked-transport test like `tests/test_anthropic_adapter.py`.
