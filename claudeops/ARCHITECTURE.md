# ClaudeOps — a self-monitoring operations agent

ClaudeOps is a scheduled agent I built to watch my own infrastructure fleet. It replaced a
stream of fragmented, random-hour alerts from watchdogs across several servers with a single
triaged digest. This is an architecture write-up rather than source, because the running
system is single-tenant and wired to live infrastructure. The design is the point.

## The problem

Multiple machines each ran their own watchdogs. Every anomaly meant an alert at an arbitrary
hour, then a manual round of logging in, classifying, and fixing. The noise scaled with the
fleet and the human did not.

## The shape

A cron job fires the agent on a fixed schedule (a handful of times on weekdays, once a day on
weekends). Each run:

1. **Gathers fleet state** — recent messages from the operations channel, plus tails of the
   security and credential logs from each server (read cross-machine over SSH).
2. **Triages** — classifies what it sees against a known-patterns table into noise / worth-
   noting / needs-a-decision / page-now.
3. **Posts one digest** — a single formatted status message: fleet health line, what changed
   since the last run, an operations digest, any decisions it needs from me, and any fixes it
   proposes.
4. **Advances state** — only on *successful delivery* of the digest.

## The three ideas worth stealing

- **Propose, don't execute (a trust gradient).** In v1 the agent never runs a fix on its own.
  It proposes the fix with its rationale; I approve. Auto-execution is earned per-pattern once
  the classifier has a track record, not granted up front.

- **State advances only on successful delivery.** The run cursor (last-seen message id, last-run
  time, pending actions) moves forward only after the digest is actually delivered. A crash
  mid-run re-reads the same window next time instead of silently dropping alerts. A dry-run
  builds and executes everything but deliberately does not advance state.

- **A weekly self-evolution loop.** Once a week the agent reviews its own run history and my
  replies, finds patterns that recurred and classifications I corrected, and proposes edits to
  its own operating instructions as a diff. I reply approve or skip. On approve it applies the
  diff and backs up the prior version so a rollback is one step. It never edits itself directly;
  it always proposes and waits.

## Why this matters for agent platforms

The hard part of production agents is not the model call. It is the loop around it:
observability, evaluation, a safe trust gradient between proposing and acting, and a feedback
mechanism that lets the system get better without letting it go rogue. ClaudeOps is my working
answer to all four, running against my real fleet.
