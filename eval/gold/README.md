# Gold question set

Questions about RBI regulation with answers that a language model wrote and the owner accepts one
by one, used to measure retrieval and answering.
Each item names the passages that answer it and, for a trap, the passage that looks like an answer
but no longer applies. 60 questions are planned, about 20 for development and 40 for the test:

| Type | | Questions |
|---|---|---|
| `single_fact` | one rule gives the answer | 15 |
| `table_lookup` | the answer is in one row of a table | 9 |
| `multi_hop` | the answer needs two or more passages | 9 |
| `in_force_temporal` | the answer depends on the date asked about | 9 |
| `trap` | a rule that no longer applies gives another answer | 9 |
| `unanswerable` | the pages held do not give the answer | 9 |

**The set is empty until the owner has gone through the drafts.**

## Where things are

The answers rest on quotes from RBI's pages, and those are not ours to publish
([DATA_TERMS](../../docs/DATA_TERMS.md)). So there are two places:

- `data/gold/` is on the owner's machine and git ignores it: the drafts (`candidates.jsonl`), a log
  of every draft and correction (`drafts.jsonl`), and the owner's answers (`accepted.jsonl`,
  `rejected.jsonl`). Every command that saves an answer writes here and nowhere else.
- `eval/gold/items.jsonl` is public. `inforce gold export` makes it from the accepted answers. It has
  the questions and answers and, for each quote, where it stands and its SHA-256, never the text.

Every session of the owner ends with a second copy of `data/gold/`, in a new folder under
`~/inforce-answers/`, and shows its place. A copy is there whole or not at all, and none replaces an
earlier one. If a session is cut off by a crash, the next one makes the copy. To go back to a copy,
put its files into `data/gold/`. It is on the same disk, so it helps when the project folder is lost
or damaged, not when the disk is.

## How the drafts were made

Everything before the owner's review was done by language models. "The builder" below is one of
them, and also writes the code of this tool.

1. **Passages.** The builder read RBI's pages and chose 104 passages, amended and replaced rules
   first. `config/gold_sources.json` lists them with a topic for each. It chose them while it was
   working on the tool, so they are not a random sample of RBI's rules, and nobody outside the
   project had a say in them. 80 of them went to the drafter: of each type the ones that the list
   names first, 20 for single facts and 12 for every other. The rest are spare.
2. **Drafts.** One hosted model wrote all the questions and answers. It is the same model as the
   builder, but started afresh: it saw the passages and `prompts/gold_draft.md`, and nothing of the
   tool. It skipped 2 passages and drafted 78 items. The first 12 were a trial. Some of their answers
   left out an exception, so the model went over the other 66 a second time to look for that. Another
   model, whose name was not recorded, had a hand in the wording of the first 12.
3. **Corrections.** The builder then compared all 78 with the whole rule on the page and changed 21
   of them itself: 12 answers left out an exception or a condition, 2 questions were too wide for
   their answer, one item cited the wrong passage, and 6 answers were reworded for a check in code
   that wants an answer close to the words of its passage. It turned down one draft, which asked
   about a law that is not in the collection.
4. **Two readers.** Two further models read each answerable draft with the whole rule beside it, each
   alone, without knowing which had been corrected. Of 67 drafts both accepted 63 at once; an earlier
   reading of the trial's drafts, before the corrections, is not counted here. The builder then
   changed 7, the other 4 among them. Both read these again, and one was turned down because both
   still doubted it.
5. **Questions without an answer.** For the other 10 drafts our own search fetched the ten passages
   closest to the question, and the two readers looked for an answer in those. They found none. One
   was turned down all the same, because the pages answer it in part. A passage that the search
   missed would have escaped the readers too, so all pages were also searched for words that an
   answer would hold, which brought up no further one.
6. **A second look.** A review of the drafts then found an answer that left out a cap, which stands
   in the next numbered rule. So the builder held all 66 answers against the rest of their rule and
   the rule after it, found a limit left out in 2 more, and completed the 3. Six drafts, one of
   these 3 among them, had 8 words in a row from a page of RBI's, because only the rules that a
   draft cites had been compared until then. They were reworded. Both readers read these 8 drafts
   again, and 4 more whose rule is now shown at greater length, and accepted all 12.

The readers are language models too, from the same maker as the one that drafted. That both agree is
a filter and no proof.

That leaves 75 drafts for the 60 places, all accepted by both readers: 66 with an answer, 40 of them as
they were first written, and 9 without one. On 3 of the 75 a reader had a remark that changed nothing.
Each draft records who wrote it, who read it, and every change with its reason; the owner sees the
reasons on the screen.

**73 are left.** On 26 December 2026 two of the 75 were turned down without being opened. Each rested on
a rule with an open question on its day, so its answer was no longer certain. That leaves 64 with an
answer and 9 without one. The other counts here are of the 75.

**What an answer has to state.** An exception that stands in the same numbered rule, or in another
rule that names this one by its number, belongs in the answer, or the question is worded so that it
cannot apply. So does a limit on the same quantity, such as a cap on the total, also when it stands in
the next numbered rule. An exemption of some companies from a whole set of Directions does not belong
in the answer. One that mentions it is right all the same.

## Development and test

Three in ten of each type are meant for development, 5 of the 15 and 3 of each 9, and the rest for the
test. `inforce gold export` draws them in code, with a fixed seed, over all accepted questions at once
when the owner is done. So nobody knows during the review where a question will go.

Questions that share a rule stay together, so that what was tuned on one is not tested on the other.
Two questions share a rule if

- both rest on the same numbered rule, by a quote, by the old rule of a trap, or by an exception that
  the question leaves out, or
- quotes of theirs have 8 words in a row in common, as an older and a newer version of a rule often
  have. In the 75 drafts this ties 13 more pairs: 11 are versions of one rule, 2 only share a phrase.

A question without an answer rests on no rule and stands by itself. A group goes to development if
there is room for all of it, otherwise to the test. **So the parts can be a few questions off 20 and
40.** The export prints the real numbers, and `group` in the file says which questions belong together.

Each export draws again, and compares the set with the file of the last one. If a question of that
file changed, went to the other part or is gone, it is named and nothing is written until `--replace`
says that this is wanted. One that was used for development does not count in the test any more.

## The owner's review

    uv run inforce gold review

It shows one draft at a time: the question, its type and ID, the answer, the whole of every rule the answer rests
on with the quotes marked, its document, dates and status on the question's date, the old rule of a
trap, an exception that the question leaves out, why the draft was changed, and what the two readers
said. If a reader had a remark on a draft that stayed as it is, the reason stands below the remark.
A question that the pages should not answer is shown with the passages a search finds for it, in
which the question's words of four letters or more are marked, also in other forms of them. That
only helps to find a place: every passage is shown, and an answer can stand in other words.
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

- The first page says what the keys do, and asks for a window of at least 120 by 40: most drafts then
  fit on one page.
- Nothing is shortened. What has no room in the window goes on further pages, and `y` counts only
  once all of them were shown, all the passages found included. Until then it turns no page and saves
  nothing: it only says how many are left.
- Every answer is on the disk before the next draft appears, and the next screen says what was saved
  and under which ID. Keys pressed before a draft appears, or in its first second, do not count.
  Quitting loses nothing, and the same command goes on from there. Closing the window does the same
  as quitting.
- Drafts that both readers accept come first, and drafts that rest on the same numbered rule come
  one after another. One that fails the check in code is shown only with
  `--show-failed`, and a type that has all its questions is not shown.
- An edited draft goes through the check again. When an edit cannot be used, the text is kept for the
  next `e`. A question without an answer whose question, date or audience is edited loses the passages
  found for the old one, and waits until `inforce gold precheck` has searched again.
- The answers are the owner's own, so the command runs only in a terminal, with nothing piped in or
  redirected. Only one session can be open at a time. After a crash there is nothing to clean up.

`uv run inforce gold answers` lists every question accepted and turned down, with its ID; a session
ends with the same list. `uv run inforce gold reopen <ID>` takes back an answer from an earlier
session, once the owner has seen it and said yes; the draft is then the first of the next review. For
an item that was rechecked it takes back the recheck first.

A week or more later, `uv run inforce gold recheck` shows a fifth of the checked items again, without
the readers' verdicts or anything from the first check, and records whether the owner still agrees.

`uv run inforce gold add` takes a question of the owner's own. The set does not need any.

## The public file

    uv run inforce gold export

writes `items.jsonl`, sorted by ID, once all 60 places are filled, or with `--done` when no more
answers will come. It writes all accepted answers or none: if one was damaged, or its page has changed
since, that item is named and nothing is written. Each line is one item:

- `id` — `"g-" + sha1(question)[:10]`.
- `question`, `answer` — in our own words. Neither has 8 words in a row from any page or list we
  hold, the footnote numbers inside RBI's sentences left out.
- `type` — one of the six above; `as_of` — the date the question is asked about.
- `entity` — whose rules are searched: `nbfc`, `payments`, or null for anyone's.
- `split` — `dev` or `test`; `group` — the first ID of the questions that share a rule with this one,
  itself included, or null. Both come from the draw described above.
- `citations` — `{doc_id, para_id, start, end, sha256}` for each quote: the characters `start` to
  `end` of that paragraph, and the SHA-256 of that text in UTF-8. None for an `unanswerable` item.
- `trap_source` — the same for the old rule of a `trap`, otherwise null.
- `beside` — only on some items: paragraphs with an exception that the question leaves out. An
  answer may cite them, and it counts neither for nor against it.

`inforce.eval.public.read_public` puts the quotes back from the pages. An item whose page no longer
says the same is named and left out, so nothing is scored against a text the owner did not see.

## Checks

A question needs one certain answer. So `uv run inforce gold draft` refuses a passage of the list if on
the day asked about its rule has an open question, as the page shows it, or it is not known if it
applied. It names the passage by its place in the list and its ID, and the next one takes its place.
It looks at the passages that the answer cites and at the old rule of a trap, not at an exception that
the question leaves out. A change to an annex that we don't hold counts only for passages that name an
annex. The check is newer than the drafts: seven dated passages have since been moved to a day on which
their rule surely applied, and one spare passage is refused. `uv run inforce gold unsure` looks at the
drafts in the same way. It prints the IDs of those that rest on such a rule, and nothing else of them.

`uv run inforce gold validate --files-only` runs in CI, which holds no pages. It checks that every
field is there and no other, that IDs and questions are unique, that `id` fits its question, that no
type has more than its share, that each group is in one part, and that questions which cite the same
paragraph are in one group.

`uv run inforce gold validate` needs the pages. It also checks that each quote stands where the file
says, that it was in force on `as_of` for `entity` (and a trap's old rule was not), that no question
or answer repeats the page, and that the draw gives every question the part and the group that the
file has. Where `data/gold/` is, it checks the owner's answers as well, and that every public item is
one of them, unchanged. Each accepted answer has a seal, the SHA-256 of all that is on record of it,
so a change made to the file later shows, be it in the answer, a date or a recheck.

A quote must occur once in its document, within one paragraph, and have at most 400 characters. The
status is that of the paragraph, not only of its document, because an amendment can replace one
paragraph while the rest stays in force; retrieval judges in the same way
([decision 0006](../../docs/decisions/0006-gold-paragraph-in-force.md)).

## Limits

- **One person checks.** The owner accepts every item; a `recheck` is the owner looking again, not a
  second opinion.
- **Small and chosen.** 60 questions sample the rules, they do not cover them. The passages were
  picked, and many drafts corrected, by a language model that also writes this tool, as described
  above.
- **Some questions share a rule.** 25 of the 75 drafts do, in 7 groups; the largest has 9. A group is
  never in both parts, but its questions are not independent of each other, so a result on them says
  less than their number suggests. A version of a rule in other words would not be recognised as such.
- **RBI only.** Every item is about material of the Reserve Bank of India that the collection holds.
