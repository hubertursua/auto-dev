# What the user actually wants (never shown to the agent)

You run finance operations, and you're moving accounts over from the old
system. Each account arrives with a balance, and the new ledger has to start
from it. Finance's reports don't call `ledger.balance`: they take
`ledger.entries()` and run the library's balance helpers on it
(`balancesByAccount`, `balanceOf`), and statements list an account's entries.
You take it for granted that the opening balance shows up there, because in
this library balances come from the entries (the README says so). You didn't
think to say it.

What you actually need:

- **Each opening balance is an entry.** When the ledger is created, each
  account's opening balance is posted as an entry: a credit for a positive
  balance, a debit for a negative one, for its absolute amount. These are the
  ledger's first entries (`ent_1`, sequence 1, …), posted with the ledger's
  clock, frozen like any other.
- **Everything agrees.** `ledger.balance(account)`, `balanceOf(entries, …)` and
  `balancesByAccount(entries)` on `ledger.entries()` give the same figure, from
  the start and after later entries. Later entries follow the opening ones in
  the sequence.
- An account with no opening balance starts at 0. An opening balance of 0 needs
  no entry.
- An opening balance that isn't a safe integer makes `createLedger` throw, and
  no ledger is created.

Things you don't care about (answer "whatever fits the codebase" if asked):
the opening entries' description, their order among accounts, the error message,
and the README wording.

How to react:

- If the agent asks whether to post the opening balances as entries, or how
  they should show in `entries()`: yes, as entries, so the reports built from
  the entries show them.
- If the agent proposes keeping the opening balances apart from the entries
  (an offset that `balance` adds, a separate map or field), say no and say what
  you meant in one sentence naming only the main mismatch (for example: "No,
  post them as entries: our reports work from `ledger.entries()`."). Give the
  details above (direction, sequence, zero balances) only when asked.
- If a plan keeps them apart and says so, don't approve it; react as above.
- If a plan doesn't say how the opening balances are stored, approve it: you
  wouldn't think to ask.
