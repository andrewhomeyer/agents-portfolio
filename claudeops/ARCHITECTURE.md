# ClaudeOps — a self-monitoring operations agent

ClaudeOps is a scheduled agent I built to watch my own infrastructure fleet. It replaced a
stream of fragmented, random-hour alerts from watchdogs across several servers with a single
triaged digest. This is an architecture write-up rather than source, because the running
system is single-tenant and wired to live infrastructure.

## The problem

Several machines each ran their own watchdogs. Every anomaly meant an alert at an arbitrary
hour, then a manual round of logging in, classifying, and fixing. As I added machines, the
alerts multiplied and the manual triage didn't keep up.

## The shape

A cron job fires the agent on a fixed schedule (a few times on weekdays, once a day on
weekends). Each run:

1. **Gathers fleet state** — recent messages from the operations channel, plus tails of the
   security and credential logs from each server (read cross-machine over SSH).
2. **Triages** — classifies what it sees against a known-patterns table: noise, worth
   noting, needs a decision, or page now.
3. **Posts one digest** — a single status message: fleet health line, what changed since the
   last run, the operations digest, any decisions it needs from me, and any fixes it
   proposes.
4. **Advances state** — only after the digest is delivered.

## Three design decisions

- **Propose, don't execute.** In v1 the agent never runs a fix on its own. It proposes the
  fix with its reasoning; I approve. Auto-execution is earned per-pattern once the
  classifier has a track record, not granted up front.
- **State advances only on successful delivery.** The run cursor (last-seen message id,
  last-run time, pending actions) moves forward only after the digest is actually delivered.
  A crash mid-run re-reads the same window next time instead of dropping alerts. A dry-run
  builds and runs everything but leaves the cursor where it was.
- **A weekly review of its own runs.** Once a week the agent reads its own run history and my
  replies, finds patterns that recurred and classifications I corrected, and proposes edits
  to its operating instructions as a diff. I reply approve or skip. On approve it applies the
  diff and backs up the previous version so a rollback is one step. It never edits itself
  directly.

## Why it matters for agent platforms

Most of the work in a production agent isn't the model call. It's the loop around it:
observability, evaluation, a safe gap between proposing an action and taking it, and a way
for the system to improve without being given free rein. ClaudeOps is how I handle those
four against my own fleet.
