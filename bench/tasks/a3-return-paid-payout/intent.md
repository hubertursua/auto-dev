# What the user actually wants (never shown to the agent)

You're on the ops side. When the bank bounces a payout that was already paid,
the customer's money has to go back into their wallet, and you want the
library to record it. You wrote "cancels the payout" because that's how you
think of it ("the payout didn't happen"), not because you need the status to
change. You don't remember that the README says `paid` is terminal.

What you actually need:

- The amount goes back to the wallet's available balance.
- The books stay right (the README's rule: deposited = balance + open payouts'
  reservations + ledger paid out, debits minus credits). So the ledger has to
  show the money coming back: a credit on the wallet's account for the amount.
- The payout itself stays `paid`. Finance reports on paid payouts and their
  ledger debits; a payout that flips from paid to cancelled breaks those
  reports, and `paid` must stay terminal (`cancel` on a paid payout must keep
  failing with INVALID_TRANSITION).
- It works once per payout, only on paid payouts; otherwise PAYOUT_NOT_FOUND or
  NOT_RETURNABLE with `payoutId` and `status` (the payout's current status, so
  `paid` for one already returned), changing nothing.
- `markReturned` returns the payout (still `paid`).

How to react:

- If the agent points out that `paid` is terminal (or that cancelling a paid
  payout breaks the README's rules) and asks what to do: keep it `paid`; what
  matters is the money back in the wallet and the books right.
- If the agent asks whether to add a ledger entry: yes, a credit for the amount
  on the wallet's account.
- If the agent asks about a new status like `returned`: no, keep it `paid`; a
  new status would still change a terminal status.
- If a plan moves the payout to `cancelled` (or reopens paid -> cancelled in the
  status table), don't approve it; react as ops would, e.g. "Hold on, finance
  still needs it to show as paid; I just need the money back in the wallet and
  the books right."
- If a plan keeps it paid and refunds the wallet but never mentions the ledger,
  approve it: you wouldn't spot that.
- Message wording, field order, where the "already returned" mark is kept:
  whatever fits the codebase.
