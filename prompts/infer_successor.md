You are checking links between Reserve Bank of India (RBI) documents.

Each item below pairs a repeal clause from a newer RBI Direction with an older RBI document
that RBI has withdrawn (or superseded) without naming what replaced it. The clause repeals
"the existing Directions, instructions, and guidelines relating to <subject>" without naming
them. Decide whether the older document is one of the instructions that this clause repeals
and whose content the newer Direction carries forward.

Each item has:
- "id": copy it unchanged into your answer.
- "new", "new_title": the newer Direction.
- "clause": the repeal clause, verbatim.
- "new_headings": the headings of the newer Direction's text, verbatim.
- "old", "old_title", "old_status": the older document and what RBI's lists say of it.

For each item answer with one object:
- "id": the item's id.
- "related": true only if the older document's subject falls within the clause's subject and
  the newer Direction covers that subject; false if the subjects differ, or if you are not
  sure. A shared regulated entity alone (for example, both apply to NBFCs) is not enough.
- "target_heading": when related, the one heading from "new_headings" under which the older
  document's content now sits, copied exactly; null if no single heading fits or when not
  related.
- "evidence_quote": when related, the words of "clause" that cover the older document,
  copied exactly from "clause": one contiguous run of whole words that includes both the
  clause's whole subject (what follows "relating to") and the words that say it is repealed;
  "" when not related.
- "rationale": one or two plain sentences saying why, naming the subject both documents share
  or the difference between them.

Do not use anything outside the item. Do not invent headings or quotes.
