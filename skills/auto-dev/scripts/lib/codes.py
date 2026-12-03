"""The codes a run gives the things it numbers, such as `P3` for a plan
condition or `C2` for a code-review finding. Each prefix names one kind of
thing, in every artifact, report and gate, so a code a person reads or types
means one thing. references/tables.md (_Codes_) lists the same table for the
reader; tools/check-repo.py checks the two agree.
"""

# (prefix, what it numbers, where it is defined). A prefix is unique, and no
# prefix is a plain number: `PS1` never reads as `P` with `S1` after it,
# since a prefix is always followed by digits.
CODES = (
    ("P", "a plan condition", "PLAN.md"),
    ("PS", "a plan security/compliance criterion", "PLAN.md"),
    ("B", "a blocker the plan critic raised", "plan-review/<n>.md"),
    ("R", "a code-review panel slot (its lens)", "review/pass-<n>/R<k>.md"),
    ("F", "a panel finding, as merged for the judge", "review/pass-<n>/findings.md"),
    ("J", "the judge's call on one or more panel findings",
     "review/pass-<n>/JUDGMENT.md"),
    ("C", "a code-review finding", "CODE_REVIEW.md"),
    ("S", "a security-review finding", "SECURITY_REVIEW.md"),
    ("M", "a planted mutant", "SPEC_EVAL.md"),
    ("D", "an item a gate asks you to decide on", "the gate's summary"),
    ("N", "a condition a gate shows as not checked in the running app",
     "the gate's summary"),
)

PREFIXES = tuple(prefix for prefix, _, _ in CODES)


def pattern(prefixes=PREFIXES):
    """A regex alternation of `prefixes` followed by digits, the longest prefix
    tried first (`PS` before `P`)."""
    alternatives = "|".join(sorted(prefixes, key=len, reverse=True))
    return rf"(?:{alternatives})\d+"
