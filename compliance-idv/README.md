# compliance-idv — identity-verification flow from a live compliance product

Two modules from **Complai**, a Canadian regulated-compliance platform I built and run.
They handle what happens when an identity-verification (IDV) result lands, and when to
send clients a reminder. This is the reliability-and-correctness core of a
security-sensitive flow, extracted so it stands on its own.

Both files are pure decision logic. They contain no secrets and no client data.

## `idv-flow.ts` — side effects after an IDV result

Runs after a verification session's status is written, from **both** the provider webhook
and a client-side status poll. The interesting parts:

- **Idempotency as a lock.** Joint-session confirmations use a `*_notified_at` timestamp
  column as an on/off switch, so the same webhook delivered twice can never double-send.
- **A decline ladder.** Attempts 1 to 3 generate a fresh verification session and email a
  retry link; attempt 4+ stops auto-retrying and escalates to a human (broker + team),
  with a **per-applicant** intervention flag so escalating one person never locks the
  other out of retry.
- **Deliberate no-ops.** `review` and `pending` are treated as a hold, not a failure. The
  system does not count them against the client or email them. That was a product decision
  encoded as code.

## `reminder-routing.ts` — pure reminder-cron routing

A single pure function: given a session snapshot and the current time, return the list of
reminder actions to fire. No database, no email client, no clock. That is what makes the
whole reminder policy unit-testable in isolation.

It encodes the full matrix: solo vs joint, signed vs not, one applicant finished vs both,
per-applicant cooldowns (23 hours), and partner-wait handling. An empty return means
"nothing to send today."

## Why this design

The webhook and the poll both write the same rows. When two code paths update one state
machine, the completion decision has to live in one shared place or the two drift and
corrupt data. Extracting the decision into pure, testable functions is how you keep a
security-sensitive flow honest under maintenance.
