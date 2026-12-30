# SYNTHETIC parent messages for T7 (frozen)

Every message here is invented. None comes from a real family.

A separate agent that had seen no code, word list or review report wrote them:
`unseen_a.jsonl` (120) before the second round of fixes, `unseen_b.jsonl` (40)
after it. For the third round: `unseen_c.jsonl` (124: negation, denials, other
people's reports, wishes, the parent's own words, sibling harm) was used while
fixing; `unseen_d.jsonl` (80, same shape) was measured once, untouched. Do not edit
them or tune the code to `unseen_b.jsonl` or `unseen_d.jsonl`; add a new set
instead.

`../unseen_measure.py` scores them with a fake reader. The scores show what the
code does with a reading, not how well a real model understands parents.
