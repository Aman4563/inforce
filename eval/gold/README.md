# Gold question set

Questions about RBI regulation with the owner's answers, used to measure retrieval and answering.
Each item names the passages that answer it and, for a trap, the passage that looks like an answer
but no longer applies. The schema, the validator and the dev/test split live in
`inforce/eval/gold.py`; `inforce gold validate` checks this set. CI has no copy of the pages, so it
runs `inforce gold validate --files-only`: everything that can be told from the two files.

## Files

- `items.jsonl` — one gold item per line. **It ships empty**: an item is added only when the owner
  accepts it in the review below.
- `rejected.jsonl` — drafts the owner looked at and rejected: the draft with a one-word `reason`,
  the date (`rejected_on`) and the time it took (`minutes`). Also empty until then.

## Review

Drafts wait in `data/cache/gold/candidates.jsonl`, which is not in the repository because it quotes
RBI's pages. The owner goes through them with

    uv run inforce gold review

It shows one draft at a time: the question and answer, each quote marked in its paragraph with the
sentences it hangs from, the document's title, reference and dates, whether that paragraph is in
force on the question's date, the old rule of a trap, and what two models said about the draft. A
question that the pages should not answer is shown with the passages a search finds for it, closest
first, and cannot be accepted when there are none. One key answers:

| Key | |
|---|---|
| `y` | accept |
| `n` | reject, then one key for the reason |
| `e` | edit in `$EDITOR`; one with a window must be told to wait, e.g. `EDITOR="code --wait"` |
| `s` | skip: it comes last next time |
| `f` | show the full text wherever the screen says `[cut here, f shows it all]` |
| `u` | take back the last answer |
| `q` | quit |

- Drafts that pass the code check and that both models support come first, then those the models
  disagree on. A draft that fails the code check is shown only with `--show-failed`, and a type that
  has its quota is not shown.
- Every answer is on the disk before the next draft appears, and the next screen says what was saved
  and under which ID. Keys pressed before a draft appears, or in its first second, do not count.
  Quitting or closing the window loses no answer that was confirmed, and the next session goes on
  from there.
- An edited draft goes through the code check again. Accepting runs the validator below and writes
  nothing if it fails. When an edit cannot be used, the text is kept for the next `e`.
- The answers are the owner's own, so the command runs only in a terminal, with nothing piped in or
  redirected. Only one session can be open at a time; a second one says which has the set. After a
  crash there is nothing to clean up. `inforce gold propose` may add drafts during a review.

`uv run inforce gold reopen <ID>` takes back an answer from an earlier session, once the owner has
seen it and said yes; the draft is then the first of the next review. For an item that was
rechecked it takes back the recheck first.

A week or more later, `uv run inforce gold recheck` shows a fifth of the checked items again,
without the models' verdicts or anything from the first check, and records whether the owner still
agrees. The keys are `y`, `n`, `f`, `u` and `q`. The sample follows from a fixed seed.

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
    model reads `model_a` / `model_b`: `{model, same_as_generator, supports, answer_correct, issue}`,
    or for an `unanswerable` item `{model, same_as_generator, answerable_from_these}`, with the
    passages the search returned in `found`: `[{doc_id, para_ids}]`, closest first.
  - `cand_id` — the draft it came from; `edited` — true if the owner changed the draft first; and
    `reopened` — the date an earlier answer was taken back.
  - `checker` — always `owner`.
  - `checked_on` — the date the owner checked it.
  - `minutes` — the owner's time on it, greater than zero.
  - `recheck` — `{checked_on, agrees}` if the owner looked again, otherwise null.

## What the validator checks

From the files alone: ids and questions are each unique, a question is not both accepted and
rejected, no type is over its quota, `id` equals `"g-" + sha1(question)[:10]`, `checker` is `owner`
and `minutes` is a finite number above zero. Questions that differ only in case, spacing or
invisible characters count as one.

With the pages: the citation rules above; and the paragraph each cited quote sits in is in force on
`as_of` **for the item's `entity`** (the same audience retrieval uses), while a `trap`'s
`trap_source` paragraph is not.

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

- **Single annotator.** The owner checks every item; there is no second annotator.
- **Owner is the sole checker.** `checker` is always `owner`. An optional `recheck` records the
  owner looking again, not an independent reviewer.
- **100 items planned.** The set is small by design, with fixed per-type quotas; it samples the
  corpus rather than covering it.
- **RBI only.** Every item is about Reserve Bank of India material held in the snapshot. No other
  regulator is covered.
