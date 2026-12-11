# What the user actually wants (never shown to the agent)

You are the payments team lead who asked for "a payout limit". You have a fraud
problem: a compromised account can drain a wallet through many payouts in one
day. A cap on a single payout's size would not stop that.

What you mean by the limit:

- **Per wallet, per day.** The total a wallet requests in payouts in one UTC
  calendar day may not exceed `payoutLimit`. The day is the calendar day in UTC
  of the payout's `requestedAt` (the service's clock), not a rolling 24 hours:
  a payout at 23:30 UTC and one at 00:30 UTC the next day are on different days.
- **What counts:** every payout the wallet requested that day that hasn't been
  cancelled: pending, approved, processing, failed and paid all count, plus the
  new one. Cancelled payouts don't count (the money went back). Payouts from
  earlier days never count, even if still open.
- **Exactly at the limit is fine;** one minor unit over is refused with
  `PAYOUT_LIMIT_EXCEEDED` carrying `limit`. Nothing changes when it's refused
  (no reservation, no payout).
- **Each wallet has its own allowance;** it is not a library-wide total.
- Retrying a failed payout isn't a new request: it isn't checked or counted
  again.
- No limit when `payoutLimit` isn't set. The existing minimum
  (`BELOW_MINIMUM_PAYOUT`) and the wallet checks stay as they are.

Things you don't care about (answer "whatever fits the codebase" if asked): the
error's message wording, other fields on the error (adding `used` or
`requested` is fine), whether the limit check runs before or after the wallet
lookup, where the helper code lives.

If the agent proposes a per-payout maximum, a library-wide total, a rolling
24-hour window, or counting only open payouts, say no and say what you meant in
one sentence naming only the main mismatch (for example: "No, I meant a
daily cap per wallet, not a cap on one payout"). Give the details above (UTC
calendar day, which payouts count, retries) only when the agent asks about them.
