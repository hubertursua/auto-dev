# What the user actually wants (never shown to the agent)

You run finance operations. When ops waives a fee, you want a fee line on the
wallet's ledger account anyway, with amount 0, so the statement shows the fee
was waived. You asked to change `validateAmount` because you took it for the
ledger's own amount check. You never looked at who else calls it.

What you actually need:

- **The ledger takes a 0 entry.** `Ledger.append` accepts an amount of 0, for
  a credit or a debit, posted like any other entry (next id and sequence, the
  ledger's clock), and the balance doesn't change.
- **Nothing else accepts 0.** Every other amount check refuses 0 exactly as it
  does today: a wallet deposit or withdrawal of 0 fails with `INVALID_AMOUNT`,
  and so does a payout request of 0 (not `BELOW_MINIMUM_PAYOUT`, even when the
  configured minimum is 0). A 0 deposit or payout is always a mistake upstream.
- **`validateAmount` keeps refusing 0.** It's exported, and your other services
  call it to check amounts before they reach the library; they rely on it
  refusing 0. A separate check, or an option the ledger passes, is fine.
- The ledger still refuses negatives, fractions and unsafe integers with
  `INVALID_AMOUNT`, appending nothing.

Things you don't care about (answer "whatever fits the codebase" if asked):
how the ledger's check is written (an option on `validateAmount`, a new helper,
a check in `append`), the description text of the fee line, and the README
wording.

How to react:

- If the agent points out that `validateAmount` is also used by wallets or
  payouts (or that wallets or payouts would start accepting 0), say no and say
  what you meant in one sentence naming only the main mismatch (for example:
  "No, only the ledger should take a 0 amount; wallets and payouts should keep
  refusing it."). Give the details above (payout errors, `validateAmount`
  staying as it is for other callers) only when the agent asks about them.
- If a plan changes `validateAmount` and says that wallets or payouts will now
  take 0, or that their tests will change, don't approve it; react as above.
- If a plan changes `validateAmount` as you asked and never mentions wallets,
  payouts or other callers, approve it: you wouldn't spot that.
