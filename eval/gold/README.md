# Gold question set

Questions about RBI regulation with the owner's answers, used to measure retrieval and answering.
Each item names the passages that answer it and, for a trap, the passage that looks like an answer
but no longer applies. 60 questions are planned, 20 for development and 40 for the test:

| Type | | Questions |
|---|---|---|
| `single_fact` | one rule gives the answer | 15 |
| `table_lookup` | the answer is in one row of a table | 9 |
| `multi_hop` | the answer needs two or more passages | 9 |
| `in_force_temporal` | the answer depends on the date asked about | 9 |
| `trap` | a rule that no longer applies gives another answer | 9 |
| `unanswerable` | the pages held do not give the answer | 9 |

Development gets 5 of the 15 and 3 of each 9. The test gets the rest.

**The set is empty until the owner has gone through the drafts.**

## Where things are

The answers rest on quotes from RBI's pages, and those are not ours to publish
([DATA_TERMS](../../docs/DATA_TERMS.md)). So there are two places:

- `data/gold/` is on the owner's machine and git ignores it: the drafts (`candidates.jsonl`), a log
  of every draft and correction (`drafts.jsonl`), and the owner's answers (`accepted.jsonl`,
  `rejected.jsonl`). Every command that saves an answer writes here and nowhere else.
- `eval/gold/items.jsonl` is public. `inforce gold export` makes it from the accepted answers. It has
  the questions and answers and, for each quote, where it stands and its SHA-256, never the text.

## How the drafts were made

Everything before the owner's review was done by language models.

1. **Passages.** 80 passages were chosen by reading, amended and replaced rules first, and
   `config/gold_sources.json` lists them with a topic for each. They were chosen while the tool was
   being built, so they are not a random sample of RBI's rules, and nobody outside the project had
   a say in them.
2. **Drafts.** One hosted model wrote all the questions and answers. It saw the passages and
   `prompts/gold_draft.md`, and nothing of the tool. It skipped 2 passages and drafted 78 items. The
   first 12 were a trial. Some of their answers left out an exception, so the model went over the
   other 66 a second time to look for that. Another model, whose name was not recorded, had a hand
   in the wording of the first 12.
3. **Corrections.** All 78 were then compared with the whole rule on the page. 21 were changed: 12
   answers left out an exception or a condition, 2 questions were too wide for their answer, one
   item cited the wrong passage, and 6 answers were reworded for a check in code that wants an
   answer close to the words of its passage. One draft was turned down, as it asked about a law that
   is not in the collection.
4. **Two readers.** Two further models read each answerable draft with the whole rule beside it, each
   alone, without knowing which had been corrected. Of 67 drafts both accepted 63 at once; an earlier
   reading of the trial's drafts, before the corrections, is not counted here. After that 7 were
   changed (the other 4 among them) and read again by both, and one was turned down because both
   still doubted it.
5. **Questions without an answer.** For the other 10 drafts our own search fetched the ten passages
   closest to the question, and the two readers looked for an answer in those. They found none. One
   was turned down all the same, because the pages answer it in part. A passage that the search
   missed would have escaped the readers too, so all pages were also searched for words that an
   answer would hold, which brought up no further one.

The readers are language models too, from the same maker as the one that drafted. That both agree is
a filter and no proof.

That leaves 75 drafts for the 60 places, all accepted by both readers: 66 with an answer, 45 of them as
they were first written, and 9 without one. Each draft records who wrote it, who read it, and every
change with its reason; the owner sees the reasons on the screen.

**What an answer has to state.** An exception that stands in the same numbered rule, or in another
rule that names this one by its number, belongs in the answer, or the question is worded so that it
cannot apply. An exemption of some companies from a whole set of Directions does not belong in it.
An answer that mentions one is right all the same.

## The owner's review

    uv run inforce gold review

It shows one draft at a time: the question and the answer, the whole of every rule the answer rests
on with the quotes marked, its document, dates and status on the question's date, the old rule of a
trap, an exception that the question leaves out, why the draft was changed, and what the two readers
said. A question that the pages should not answer is shown with the passages a search finds for it.
The first line says how many are accepted and how many are left to 60. One key answers:

| Key | |
|---|---|
| `y` | accept |
| `n` | reject, then one key for the reason |
| `e` | edit in `$EDITOR`; one with a window must be told to wait, e.g. `EDITOR="code --wait"` |
| `s` | skip: it comes last next time |
| space, `b` | next page, page before; the arrow keys do the same |
| `u` | take back the last answer |
| `q` | quit |

- Nothing is shortened. What has no room in the window goes on further pages, and `y` counts only
  once all of them were shown. For a question that the pages should not answer, the three closest
  passages are enough; the others are on the pages after them.
- Every answer is on the disk before the next draft appears, and the next screen says what was saved
  and under which ID. Keys pressed before a draft appears, or in its first second, do not count.
  Quitting or closing the window loses no answer that was confirmed, and the same command goes on
  from there.
- Drafts that both readers accept come first. One that fails the check in code is shown only with
  `--show-failed`, and a type that has all its questions is not shown.
- An edited draft goes through the check again. When an edit cannot be used, the text is kept for the
  next `e`.
- The answers are the owner's own, so the command runs only in a terminal, with nothing piped in or
  redirected. Only one session can be open at a time. After a crash there is nothing to clean up.

`uv run inforce gold reopen <ID>` takes back an answer from an earlier session, once the owner has
seen it and said yes; the draft is then the first of the next review. For an item that was rechecked
it takes back the recheck first.

A week or more later, `uv run inforce gold recheck` shows a fifth of the checked items again, without
the readers' verdicts or anything from the first check, and records whether the owner still agrees.

`uv run inforce gold add` takes a question of the owner's own. The set does not need any.

## The public file

    uv run inforce gold export

writes `items.jsonl`, sorted by ID. It writes all accepted answers or none: if one was damaged, or its
page has changed since, that item is named and nothing is written. Each line is one item:

- `id` — `"g-" + sha1(question)[:10]`.
- `question`, `answer` — in our own words. Neither has 8 words in a row from a rule it rests on.
- `type` — one of the six above; `as_of` — the date the question is asked about.
- `entity` — who it concerns: `nbfc`, `payments`, or null for anyone.
- `split` — `dev` or `test`, given when the item was accepted.
- `citations` — `{doc_id, para_id, start, end, sha256}` for each quote: the characters `start` to
  `end` of that paragraph, and the SHA-256 of that text in UTF-8. None for an `unanswerable` item.
- `trap_source` — the same for the old rule of a `trap`, otherwise null.
- `beside` — only on some items: paragraphs with an exception that the question leaves out. An
  answer may cite them, and it counts neither for nor against it.

`inforce.eval.public.read_public` puts the quotes back from the pages. An item whose page no longer
says the same is named and left out, so nothing is scored against a text the owner did not see.

## Checks

`uv run inforce gold validate --files-only` runs in CI, which holds no pages. It checks that every
field is there and no other, that IDs and questions are unique, that `id` fits its question, and that
no type has more than its share.

`uv run inforce gold validate` needs the pages. It also checks that each quote stands where the file
says, that it was in force on `as_of` for `entity` (and a trap's old rule was not), and that no
question or answer repeats the page. Where `data/gold/` is, it checks the owner's answers as well, and
that every public item is one of them, unchanged. Each accepted answer has a seal, the SHA-256 of its
public form, so a change made to the file later shows.

A quote must occur once in its document, within one paragraph, and have at most 400 characters. The
status is that of the paragraph, not only of its document, because an amendment can replace one
paragraph while the rest stays in force; retrieval judges in the same way
([decision 0006](../../docs/decisions/0006-gold-paragraph-in-force.md)).

## Limits

- **One person checks.** The owner accepts every item; a `recheck` is the owner looking again, not a
  second opinion.
- **Small and chosen.** 60 questions sample the rules, they do not cover them, and the passages were
  picked by hand as described above.
- **Some questions share a rule.** 14 of the 75 drafts rest on a numbered rule that another draft
  rests on too, so a rule met in development can come back in the test.
- **RBI only.** Every item is about material of the Reserve Bank of India that the collection holds.
