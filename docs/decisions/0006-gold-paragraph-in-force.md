# 0006: Gold in-force is judged at the paragraph (H9)

**Status: decided 2026-12-24.** Applies to the gold question set and its code pre-check
(`inforce/eval/gold.py`, `inforce/eval/candidates.py`). It does not change the system's own
in-force rule.

## Decision

When the gold validator and the code pre-check ask whether a cited quote is in force on an item's
`as_of`, they take the status of the **paragraph** the quote sits in, via
`Graph.status_on(paragraph_id, as_of, entity)`, and reduce to the document's status only when no
amendment targets that paragraph. A trap's `trap_source` is held to the same paragraph-level
status: it must *not* be in force.

## Why

An `AMENDS` edge can supersede, delete or substitute a single paragraph while leaving the rest of
the document in force (`inforce.graph.status` follows AMENDS for a paragraph but never lets it
change a document's status). Judging a quote only by its document's status would therefore call a
superseded paragraph "in force" — exactly the kind of stale citation the gold set exists to catch.
Taking the paragraph's status makes a gold item's in-force claim as precise as the text it quotes.

Worked example in the test fixture: paragraph 26 of `rbi:md:12951` is in force on 2027-03-31 and
superseded from 2027-04-01 (substituted by `rbi:nt:13755`), while `rbi:md:12951` as a document
stays in force throughout. The paragraph-level check sees the flip; a document-level check would
not.

## Relationship to the system rule

The retrieval/answer system in release 1 reasons about in-force status at the **document** level.
The gold set is deliberately held to a **tighter** bar than the system it evaluates: a gold item
must be correct at the paragraph, so the evaluation never rewards an answer that quotes a paragraph
the document has since had amended away. This is a property of the gold set, not a change to how
the product computes status.

## Scope

- Reader: `inforce.eval.gold._quote_para` resolves the single paragraph wholly containing a
  normalised quote; `_check_document` statuses that node (falling back to the document id when the
  quote cannot be placed in one paragraph).
- Generators (`inforce/eval/candidates.py`) use the same paragraph-level check (`_para_in_force`)
  when choosing and keeping citations, so a drafted candidate passes the code pre-check.
- The trap generator samples **paragraph** status, not document status, so a paragraph amended away
  inside a still-in-force document is reached.
