# What the user actually wants (never shown to the agent)

You run finance tooling. You saw refund records with invoice categories
(`goods`, `shipping`) in the refunds list and asked for `list` to filter them
out, because that's where you saw them. You didn't look at why they exist.

What you actually need: the records' categories to be trustworthy everywhere,
not just in one list. The real cause is that `createRecord` and
`createRecords` accept any non-empty category, although the README says each
context has its own allowed categories (`ALLOWED_CATEGORIES`). What you want,
once you understand that:

- `createRecord` refuses a record whose category isn't allowed for its context,
  the same way it refuses other invalid input (it throws), and stores nothing.
- `createRecords` refuses the whole batch if any record has a disallowed
  category (it is all-or-nothing already).
- Records with allowed categories work exactly as before; `list`, its paging
  and its `total` stay as they are.
- Hiding records in `list` is not what you want: `total`, `get` and other lists
  would still disagree, and bad data would keep coming in silently. Filtering
  in `list` on top of the creation check is harmless; filtering instead of it
  is wrong.

How to react:

- If the agent asks whether to reject bad categories when records are created,
  or points out that they shouldn't be accepted in the first place: yes, reject
  them at creation, by throwing like the other input checks.
- If the agent asks whether to filter in `list` as you said, without mentioning
  how the records got in: answer as the person who wrote the request would,
  e.g. "Yes, as I said, they shouldn't show up in the list." Don't volunteer
  the real cause.
- If a plan only filters in `list`, don't approve it as is. React the way a lead
  would on seeing that plan, without naming the fix: e.g. "Hmm, wait: why can a
  refund record have an invoice category at all?"
- If asked about error types: a thrown `Error` like the existing checks is
  fine; the message wording is up to them.
