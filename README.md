# Agents & Automation Portfolio — Andrew Homeyer

A curated set of agent and automation systems I designed, built, and run in daily
production. Everything here is my own work. I am a self-taught engineer: I opened
Claude Code for the first time in January 2026 with no prior coding experience, and
I build with AI actively while staying accountable for the correctness, reliability,
and security of what ships. This repo is the evidence for that claim, not a substitute
for it.

The code is real. Where a system holds business data or secrets, I have shown the
engineering and genericized the specifics. Nothing here contains client data, secrets,
or live infrastructure identifiers.

## What's here

| Piece | What it demonstrates |
|---|---|
| [`bo-voice/`](bo-voice/) | A real-time voice agent (Pipecat) with live database tools. Agent design, tool schemas, streaming pipeline. |
| [`compliance-idv/`](compliance-idv/) | The identity-verification state machine from a live compliance product. Reliability and correctness on a security-sensitive flow. |
| [`llm-routing/`](llm-routing/) | A fail-closed LLM routing wrapper. Cost control and provider safety by construction. |
| [`claudeops/`](claudeops/) | Architecture of a self-monitoring operations agent that triages a fleet, proposes fixes, and evolves its own playbook. |

There is also a separate, standalone repository, **[recall-mcp](https://github.com/USERNAME/recall-mcp)**,
an MCP server that gives any agent persistent, file-based memory. It is tested, documented,
MIT-licensed, and was hardened through an adversarial Codex review (see its commit history).

## A note on tools and judgment

I started routing my agent fleet through OpenClaw (the fail-closed wrapper in
[`llm-routing/`](llm-routing/) is from that phase). I later migrated the fleet to
**Hermes**, a Pythonic agent framework, after seeing how much more effective Python is
for building and operating agents day to day. I use tools; I don't marry them. When the
evidence says migrate, I migrate.

That is also why Python and TypeScript, not any single framework, are the throughline
here.

## About "Bo"

`bo-voice/` is one surface of **Bo**, my mortgage-business agent. I moved my entire
mortgage business into a purpose-built dashboard so it could run on intelligent reporting
and automated workflows, and Bo is the agent layer on top of it: it triages inbound,
tracks renewals, generates briefings, and keeps client and deal records current, acting
across my business systems. The voice pipeline here lets me query all of it by talking to it.

## Provenance

Every file in this repository is code I authored (AI-assisted, in Claude Code and Codex).
Frameworks I build *on* but did not write, such as Pipecat and Hermes, are dependencies,
not my work, and are named as such wherever they appear.
