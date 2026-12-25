# 0006: Gold in-force is judged at the paragraph

**Status: decided 2026-12-24.** Applies to the gold question set and its code pre-check
(`inforce/eval/gold.py`, `inforce/eval/candidates.py`). It records that the gold validator judges
in force at the paragraph — which is also how the retrieval pipeline already behaves.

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

Both the gold validator and the retrieval pipeline judge in force at the **paragraph** level. The
pipeline's `paragraph_status` (`inforce/pipeline/retrieve.py`) takes a paragraph's own status when
an amendment has ended it and otherwise reduces to its document's status — the same rule that this
decision states for gold. Checked against every replaced or deleted paragraph in the corpus, the two
agree. So the gold set imposes no tighter bar on a looser system — it is the one rule both sides
already use.

## Scope

- Reader: `inforce.eval.gold._quote_para` resolves the single paragraph wholly containing a
  normalised quote; `_check_document` statuses that node (falling back to the document id when the
  quote cannot be placed in one paragraph).
- Generators (`inforce/eval/candidates.py`) use the same paragraph-level check (`_para_in_force`)
  when choosing and keeping citations, so a drafted candidate passes the code pre-check.
- The trap generator samples **paragraph** status, not document status, so a paragraph amended away
  inside a still-in-force document is reached.

## Wording added later (24 December 2026)

A page's endnotes date some of its wording (`inforce/graph/endnotes.py`). An inserted title, rule or
item brings what stands under it (`inforce/graph/outline.py`). On an earlier date `Graph.status_on`
gives such a paragraph `not_yet_effective`, so the gold check, the answer and its score treat it as
not in force. Retrieval's hits still carry the document's status for these paragraphs; the answer
marks them in its prompt and drops quotes of them.

## Changes a page shows only in its text (25 December 2026)

RBI also changes a page without a new date and without an endnote. `page_dates` reads this too:

- A date behind "dated", anywhere on the page, counts as a change of the page. The wording note
  then runs to that date.
- A paragraph that links a later document that we hold by its title, issued after the page's last
  change, is not in force before that document's issue date. The title has to give the year,
  because every edition of a master circular can have the same one.
- The line of an endnote has the date of the change it tells of.

A page changed with neither sign still looks unchanged: nothing can be said of it.
