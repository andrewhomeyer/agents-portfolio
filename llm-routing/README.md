# llm-routing — a fail-closed LLM routing wrapper

`bo_llm.py` is the single wrapper every script in an agent fleet uses to reach an LLM.
Its whole job is to make one category of production failure structurally impossible.

## The problem it solves

If individual scripts call an LLM SDK directly with a per-token API key, two bad things
can happen quietly:

1. A script ships pointed at a per-token surface and runs a large job at real cost for
   days before anyone notices.
2. A flat-rate gateway silently falls back to a per-token provider when its credentials
   expire, and billing starts leaking with no error anywhere.

Both are invisible until the invoice arrives. I hit versions of both.

## The pattern

- **One routing path.** No script imports `anthropic` / `openai` / `openrouter`
  directly, and no script reads a per-token key. Everything goes through this wrapper,
  which routes to a local OAuth-backed, flat-rate gateway.
- **Fail-closed on provider drift.** Every response is checked:
  `agentMeta.provider == EXPECTED_PROVIDER`. If the gateway returns anything else, the
  wrapper **raises `ProviderDriftError` and refuses to return the data**, rather than
  handing back a result that quietly cost per-token money.
- **Callers must not retry on drift.** The contract is explicit: a `ProviderDriftError`
  means stop and investigate the gateway's auth state, never catch-and-retry onto the
  paid surface.

## Why it's here

It is a small file, but it is the security-and-cost mindset the rest of my work is built
on: assume the failure mode will happen, and design so the system aborts loudly instead
of degrading silently. This wrapper is from my OpenClaw phase; I have since migrated the
fleet to Hermes, but the fail-closed principle carried straight over.
