<!-- auto-dev: part of the reviewer's instructions: the weighting for a high-risk change on sensitive paths. `autodev.py brief` puts everything below this comment into the brief's `part_sensitive` line on a high-risk run whose change touches sensitive paths (PLAN.md has Security/Compliance criteria, or the risk re-check found a sensitive path or word in the diff); otherwise that line is `none`. The agent file's double-braced `part_sensitive` line marks where it goes. -->
This change touches sensitive paths: authentication, sessions, credentials,
data handling, payments, access control, a migration, or a path the repo
declares sensitive. Weight them hardest, in both reviews. Review them first
and deepest: every path from untrusted input into them, every check they make
(who may call, what is validated, what is logged or returned), and each of
PLAN.md's Security/Compliance criteria against the code that enforces it.
Name in SECURITY_REVIEW.md's Coverage section each sensitive path you
reviewed, and what you tried on it.
