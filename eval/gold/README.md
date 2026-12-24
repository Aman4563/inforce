# Gold question set

Questions about RBI regulation with the owner's answers, used to measure retrieval and answering.
Each item names the passages that answer it and, for a trap, the passage that looks like an answer
but no longer applies. The schema, the validator and the dev/test split live in
`inforce/eval/gold.py`; `inforce gold validate` checks this set and runs in CI.

## Files

- `items.jsonl` — one gold item per line. **It ships empty.** The real 100 items are confirmed by
  the owner in a later task; no answer or RBI passage text is invented or committed before then.
- `rejected.jsonl` — candidate items the owner looked at and rejected, with the reason. Also empty
  until then.

## Schema

Each item is a JSON object:

- `id` — `"g-" + sha1(question)[:10]`.
- `question`, `answer` — the question and the owner's answer (both required, non-empty text).
- `entity` — who the question concerns: `nbfc` or `payments` (the audiences retrieval knows), or an
  explicit `null` for a question that is not audience-specific. The in-force checks are made for
  this audience.
- `type` — one of `single_fact`, `table_lookup`, `multi_hop`, `in_force_temporal`, `trap`,
  `unanswerable`.
- `as_of` — the date the question is asked about (`YYYY-MM-DD`).
- `citations` — a list of `{doc_id, quote}`. An `unanswerable` item has none; every other item has
  at least one. Each quote, normalised, occurs exactly once in its document, lies within one
  paragraph, and is at most 400 characters.
- `trap_source` — `{doc_id, quote}` for a `trap`, otherwise null. The paragraph its quote sits in
  is not in force on `as_of` (paragraph-level, H9 — see below).
- `split` — `dev` or `test`, assigned deterministically so the full set is 33 dev / 67 test.
- `provenance` — how the item was produced and checked:
  - `source` — where the question came from: `rbi_faq`, `llm` or `owner`.
  - `source_ref` — a reference into that source.
  - `generator` — `{backend, model, cli_version, date}` when a model drafted the item, otherwise
    null.
  - `prechecks` — the automatic checks before the owner saw it: `code` (`{ok, reasons}`) and two
    model reads `model_a` / `model_b` (`{model, verdict, reason}`).
  - `checker` — always `owner`.
  - `checked_on` — the date the owner checked it.
  - `minutes` — the owner's time on it, greater than zero.
  - `recheck` — `{checked_on, agrees}` if the owner looked again, otherwise null.

## What the validator checks

Ids and questions are each unique and `id` equals `"g-" + sha1(question)[:10]`; the citation rules
above; the paragraph each cited quote sits in is in force on `as_of` **for the item's `entity`**
(the same audience retrieval uses), and a `trap`'s `trap_source` paragraph is not in force for that
audience; `checker` is `owner` and `minutes` is a finite number above zero.

**Paragraph-level in-force (H9).** The status is taken at the paragraph the quote sits in, not just
its document: an `AMENDS` edge can supersede one paragraph while the document stays in force, so
the paragraph's status is the precise one. It reduces to the document's status when nothing amends
the paragraph. Retrieval judges in force the same way (its `paragraph_status` in
`inforce/pipeline/retrieve.py`), so the gold validator and the system agree; the document-level
rule is only the design doc's prose, which the code supersedes — see
`docs/decisions/0006-gold-paragraph-in-force.md`.

Gold quotes reuse the one shared text normaliser (`inforce.textnorm`) — there is no second copy of
it — to find a quote exactly once within one paragraph. This is **not** the same check the web
app's published bundle uses: that one (`inforce/index/bundle_check.py`) matches raw text on
whole-sentence boundaries with cut marks and does not normalise. The two share the repository's
notion of a quote, not the checking rule.

## Limitations

- **Single annotator.** The owner writes and checks every item; there is no second annotator.
- **Owner is the sole checker.** `checker` is always `owner`. An optional `recheck` records the
  owner looking again, not an independent reviewer.
- **100 items planned.** The set is small by design, with fixed per-type quotas; it samples the
  corpus rather than covering it.
- **RBI only.** Every item is about Reserve Bank of India material held in the snapshot. No other
  regulator is covered.
