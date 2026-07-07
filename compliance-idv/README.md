# compliance-idv — identity-verification flow from a live compliance product

Two modules from **Complai**, a Canadian regulated-compliance platform I built and run.
They handle what happens when an identity-verification (IDV) result lands, and when to send
clients a reminder. Both files are pure decision logic, extracted so they stand on their
own. They contain no secrets and no client data.

## `idv-flow.ts` — side effects after an IDV result

Runs after a verification session's status is written, from both the provider webhook and a
client-side status poll:

- **Idempotency as a lock.** Joint-session confirmations use a `*_notified_at` timestamp
  column as an on/off switch, so the same webhook delivered twice can't double-send.
- **A decline ladder.** Attempts 1 to 3 generate a fresh verification session and email a
  retry link; attempt 4+ stops auto-retrying and escalates to a human (broker + team). A
  per-applicant intervention flag means escalating one person doesn't lock the other out of
  retry.
- **Deliberate no-ops.** `review` and `pending` are treated as a hold, not a failure. The
  system doesn't count them against the client or email them. That was a deliberate product
  choice.

## `reminder-routing.ts` — pure reminder-cron routing

One pure function: given a session snapshot and the current time, it returns the list of
reminder actions to fire. No database, no email client, no clock, so the whole reminder
policy can be unit-tested on its own.

It covers the full matrix: solo vs joint, signed vs not, one applicant finished vs both,
per-applicant cooldowns (23 hours), and partner-wait handling. An empty return means
nothing to send today.

## Why it's split out like this

The webhook and the poll both write the same rows. When two code paths update one state
machine, the completion decision has to live in one shared place, or the two slowly drift
apart and start writing wrong data. Putting the decision in one pure, testable function is
how I keep them in sync as the code changes.
