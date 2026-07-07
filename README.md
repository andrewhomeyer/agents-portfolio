# Agents & Automation Portfolio — Andrew Homeyer

A set of agent and automation systems I designed, built, and run in daily production.
Everything here is my own work. I'm a self-taught engineer: I opened Claude Code for the
first time in January 2026 with no prior coding experience, and I build with AI while
staying responsible for what ships. I put this repo together so the work can be read
directly.

The code is real. Where a system holds business data or secrets, I kept the engineering
and genericized the specifics. There is no client data, no secrets, and no live
infrastructure detail anywhere in here.

## What's here

| Piece | What it demonstrates |
|---|---|
| `bo-voice/` | A real-time voice agent (Pipecat) with live database tools. Agent design, tool schemas, streaming pipeline. |
| `compliance-idv/` | The identity-verification state machine from a live compliance product. Reliability and correctness on a security-sensitive flow. |
| `llm-routing/` | A fail-closed LLM routing wrapper for cost control and provider safety. |
| `claudeops/` | Architecture of a self-monitoring operations agent that triages a fleet, proposes fixes, and updates its own playbook. |

There's also a separate, standalone repository, **recall-mcp** (github.com/andrewhomeyer/recall-mcp),
an MCP server that gives any agent persistent, file-based memory. It has tests, docs, an
MIT license, and a commit history that includes an adversarial Codex review.

## Tools I used, and a change I made partway through

I started by routing my agent fleet through OpenClaw. The fail-closed wrapper in
`llm-routing/` is from that period. I later moved the fleet to Hermes, a Python framework,
because Python turned out to be much easier to build and operate agents in day to day. The
common thread across this repo is Python and TypeScript, not any one framework.

## About "Bo"

`bo-voice/` is one surface of **Bo**, my mortgage-business agent. I moved my mortgage
business into a purpose-built dashboard so it could run on intelligent reporting and
automated workflows, and Bo is the agent layer on top of it: it triages inbound, tracks
renewals, generates briefings, and keeps client and deal records current. The voice
pipeline here lets me query all of it by talking to it.

## Provenance

Every file here is code I wrote (AI-assisted, in Claude Code and Codex). Frameworks I build
on but didn't write, like Pipecat and Hermes, are dependencies and are named as such.
