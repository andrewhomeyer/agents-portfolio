# llm-routing — a fail-closed LLM routing wrapper

`bo_llm.py` is the single wrapper every script in an agent fleet uses to reach an LLM. Its
job is to prevent one category of production failure.

## The problem it solves

If individual scripts call an LLM SDK directly with a per-token API key, two things can go
wrong quietly:

1. A script ships pointed at a per-token surface and runs a large job at real cost for days
   before anyone notices.
2. A flat-rate gateway silently falls back to a per-token provider when its credentials
   expire, and billing starts leaking with no error anywhere.

Neither shows up until the bill does. I hit both.

## The pattern

- **One routing path.** No script imports `anthropic` / `openai` / `openrouter` directly,
  and no script reads a per-token key. Everything goes through this wrapper, which routes to
  a local OAuth-backed, flat-rate gateway.
- **Fail-closed on provider drift.** Every response is checked against the expected
  provider. If the gateway returns anything else, the wrapper raises `ProviderDriftError`
  and refuses to return the data instead of handing back a result that quietly cost
  per-token money.
- **Callers must not retry on drift.** A `ProviderDriftError` means stop and investigate the
  gateway's auth state, not catch-and-retry onto the paid surface.

## Why it's here

It's a small file, but it reflects how I try to build: assume the bad case will happen, and
make the system stop loudly rather than fail quietly. This wrapper is from my OpenClaw
phase. I've since moved the fleet to Hermes, but the fail-closed check carried straight
over.
