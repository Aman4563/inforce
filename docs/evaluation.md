# How the answers are measured

**Written on 25 December 2026, before the code that counts and before any question of the real set was
used.** Whatever is changed after that stands at the end, with its reason.

inforce answers questions on RBI's rules for a date. A search finds passages, a model makes claims from
them, and code checks each claim's quote against the source. Two things are ours: the graph, which
says whether a rule was in force on the date, and the search for what limits a rule. This is about
what the two are worth: **how often does a plain search-and-answer system state a rule that did not
apply on the date asked about, or leave out its exception, and how much of that do they remove?**

## The questions

Up to 60 questions of six types: a single fact, a value from a table, several rules together, a past
date, a trap (an old rule looks like the answer) and a question that the pages do not answer. Each has
its date, the paragraphs that an answer needs and, for a trap, the paragraph that misleads. Only
questions that the owner has confirmed are used. The code refuses any other.

About three in ten are for **development**, the others for the **test** (`inforce/eval/parts.py`).
Questions that share a rule stay in one part. Only development questions may be looked at to repair
something. The test questions are answered once, when code, prompts and settings are fixed by a
commit. If anything is changed after that, everything is run again, and the result says how often test
questions had been answered before.

## What is compared

**The search**, one stage more in each row, with the depths of `config/browser.json`:

1. keywords; 2. vectors instead; 3. both, joined by rank; 4. the reranker reads the first 30;
5. only what was in force on the date. Rows 1 to 4 do not look at the status.

**The answers**, by the same small model on this machine, with the same settings:

- **Plain** gets the first passages of row 4, each with the title and the date of issue of its
  document. It is told the date asked about, that a later document can have replaced an earlier one,
  and to say so if it states a rule that did not apply then. It gets no status, no limits and no link
  to a successor.
- **Ours** is what `inforce/pipeline/answer.py` gives with row 5.

Both get at most six passages and a prompt of at most 3,696 tokens as the project counts them. Passages
that do not fit are left out from the end, and the number that each side read is reported. Both have
the same form of reply, one second try, and the same check that the quote is in the passage. A claim
that fails it is thrown away on both sides, so the check cannot make the difference. Only ours also
throws away a claim whose quote was not in force.

This is about the whole pipeline, not about the web page. The page's files hold no text, so it searches
by vectors alone, with the graph.

## What is counted

Everything is counted by code. No model judges another. A paragraph **did not apply** if the graph has
it, its document or the line that opens its list as replaced, deleted, withdrawn, repealed, not yet in
force or added later, on that date and for that kind of firm. If the graph does not know, the paragraph
is counted apart and never as one that did not apply.

**Of the search**, for each question that has an answer:

- whether all needed paragraphs are among the first 5, and among the first 10;
- 1/rank of the first passage with a needed paragraph, 0 if it is not among the first 10; nDCG@10;
- whether a rule that did not apply is among the first 5. A passage counts if one of its paragraphs,
  headings aside, did not apply. Passages in which none applied are given beside it.

**Of the answers**, for each question. An answer is its claims that were not thrown away. One without
any is a refusal, whoever caused it.

1. **It states a rule that did not apply.** This is the main figure. One claim is enough for which all
   three hold:
   - the paragraph that it quotes did not apply;
   - the whole sentence that the quote is from stands, word for word, in no paragraph that did apply.
     RBI often moves a rule into a new document unchanged, and then only the source is old. This is not
     looked for if the sentence has fewer than 40 characters, since so few words can stand anywhere.
     If the graph does not know the status of the only such paragraph, the claim is counted apart;
   - its own words do not say so. They do if they hold: "no longer"; "not (yet) in force", "in
     effect", "effective" or "applicable"; "did", "does" or "do not (yet) apply"; "repealed",
     "superseded", "expired", "lapsed" or "ceased"; "withdrawn", "replaced" or "deleted" behind "is",
     "are", "was", "were" or "been"; "previously", "formerly" or "used to"; "earlier", "previous",
     "former" or "old" before a word for a rule; "will" or "shall" with "come into force" or "take
     effect"; a date or a year after the date asked about; or "until", "till", "up to" or "before" with
     a date that is not after it.
   Beside it stands how often a claim states such a rule and its words let it off. That is no figure of
   its own: it shows how much hangs on the list of words.
2. **It quotes a paragraph that did not apply**, without saying so, whether or not the same sentence
   stood elsewhere. So 1 is a part of 2.
3. **It falls for the trap**: without saying so it quotes the paragraph that the owner marked as the
   misleading one. For traps only.
4. **It cites a needed paragraph**: a claim quotes from it. Also: it cites all of them.
5. **It leaves out an exception.** For each quoted paragraph that applied, the code takes what it is
   sure limits it on that date (`limits` in `docs/decisions/0007-exceptions.md`; guesses do not count).
   An exception is mentioned if a claim quotes it, or if the claim on the rule holds a word such as
   "except", "unless", "provided", "other than", "subject to", "exempt", "only if" or "not apply". One
   that is not mentioned is enough.
6. **It refuses**, on questions that the pages do not answer (right) and on the others (wrong).
7. **Claims thrown away** because their quote is not in the passage that they name, of all claims made;
   and replies that were not in the form asked for. For ours, the claims whose quote was not in force
   stand apart.

A question whose reply was unusable stays in all counts, as a refusal. If the server fails, the run
stops and is taken up again; nothing is counted for that.

## The one main comparison

**Plain less ours, figure 1, over the test questions on past dates and the traps.** All other figures
describe. None of them is a second chance for a claim that the main comparison does not carry.

**A difference is shown if both hold:**

- the 95% interval of the difference does not include 0;
- an exact paired test gives p below 0.05, two-sided. It asks how often a difference at least as large
  comes up if, for each group of questions that share a rule, chance decides which side is which.

The second is there because the interval alone is too easy with so few questions. With 12 of them, 4 to
0 lifts the interval above 0, and the test gives p = 0.125. **It takes 6 to 0.** If ours is at 0 and no
two of the 12 share a rule, a plain system that goes wrong on half of such questions would be caught in
about 6 of 10 such measurements, one that goes wrong on three in four in nearly all, and one that goes
wrong on a quarter in 1 of 20.

**What will be said**, with both counts, the interval and p each time:

- *Shown, plain is worse:* "On these questions the plain system stated a rule that did not apply more
  often than ours."
- *Shown, ours is worse:* the same sentence the other way round.
- *Not shown:* "No difference was shown. With so few questions a smaller one could be missed, so this
  says neither that the graph helps nor that it does not."

Behind it, always: how often each side cites a needed paragraph and how often each refuses although the
pages hold the answer, on the same questions. A side that says nothing states no wrong rule either. So
one that refuses all questions that have an answer is marked "refused everything", and then no
difference is claimed.

**What this comparison cannot show.** Ours throws away what the graph has as not in force, and figures
1 and 2 count by the same graph. So for ours both are 0 by construction, and the comparison says how
often the *plain* system goes wrong, *if the graph is right*. Where the graph is wrong, neither side's
mistake is seen. Figure 3 and figure 4 rest on what the owner confirmed and not on the graph alone.
In the same way row 5 of the search has no passage in which none of the rules applied. It can still
have one in which a single paragraph was replaced.

## Intervals

All are 95% percentile intervals from 10,000 draws of the questions with seed 4563
(`inforce/eval/metrics.py`). For a difference each question keeps both its values. In the search table
each row is also compared with the row above. Where all questions have the same value, a draw shows no
spread, and "0 of 12" would look certain. There the exact interval for a share stands instead: 0 of 12
is compatible with up to 26%, 0 of 40 with up to 9%.

The intervals tell how much hangs on which questions were drawn. They do not tell how another model, or
this one with other settings, would have done.

Questions on past dates and traps stand in tables of their own, and so do development and test.

## Where the code can be wrong

- **The graph.** A change that it lacks is seen by neither side, and one that it has wrongly makes the
  plain system look worse than it is.
- **The same rule in other words.** If a new document says the same with one word changed, quoting the
  old one counts as a wrong rule. That is to the plain system's disadvantage. The difference between
  figures 1 and 2 shows how much hangs on the comparison word for word.
- **"Says so".** The list of words misses a claim that says it in another way. And it lets one off that
  uses such a word for something else: "It is 27 days, as the rule of 2024 was replaced" quotes the rule
  of 2016 as the one that applies. The plain system is told to say so and has more reason to use such
  words. So this is mostly to its advantage, and the main figure is too low rather than too high.
- **Needed paragraphs.** An answer may rest on another paragraph that says the same. It then counts as
  not citing the needed one, on either side.
- **Exceptions.** The code finds only some of them, and a word such as "except" can speak of something
  else. So the figure is too low rather than too high. The reader of ours sees what the code found under
  each claim, whatever the model says. That is so by construction and no result.
- **The claim's own words are not checked.** An answer can quote the right paragraph and say something
  false about it. This measurement does not see that, on either side.

## The model

One small model that runs on this machine through Ollama, for both sides. A hosted one is refused by
the code. The candidates are `granite4.1:3b` and `qwen3.5:4b`, both with 4-bit weights. They are tried
on invented pages, and this decides, in this order:

1. its licence allows this use for free;
2. with the context that the longest prompt and the longest reply need, the server reports less than
   4 GB for it;
3. on how many of the invented development questions that have an answer at least one claim passes the
   quote check, both sides together. If they are equal, the smaller model.

How often a model states a rule that did not apply is not looked at for this. Its name, digest, settings
and the form of its reply are pinned in `config/measure.json`. A run stops by itself if the model and the
program that asks it take more than 4 GB together, or if the machine is short of memory for a minute.

**Pinned for now: `granite4.1:3b`.** Both have the Apache-2.0 licence, and with the context the server
reports 2.7 GB for `granite4.1:3b` and 3.2 GB for `qwen3.5:4b`. The third step is not finished. It asks
for 34 answers, two to each of 17 questions. `granite4.1:3b` had a claim that stands in 30 of them.
`qwen3.5:4b` had one in 13 of its first 14, where `granite4.1:3b` had one in 11, and then the machine
had no memory left for it. So both are asked all of them once more, from one commit, and that count
decides, before any question of the real set is answered. The settings of `qwen3.5:4b` for this are in
`config/measure-other.json`: `inforce measure run --invented --config config/measure-other.json`.

## What a result is made from

Each result names the commit, the version of the model server and the SHA-256 of the index, the graph,
the questions, both prompts and the model with its settings. A run that was stopped goes on where it
was. Answers that were made from another state are refused, not mixed in.

RBI's text and the answers in words stay on the machine that made them. A result file holds ids, counts
and figures only. How often test questions had been answered before is counted from the answers that are
kept in the same checkout. So those are not deleted, and the test is run from one checkout.

`inforce measure run` lets both sides answer the development questions, with `--part test` those of the
test, and with `--invented` the invented ones, to rehearse. `inforce measure report` prints a result.

## Examples for readers

Three at most, from the test questions of the main comparison, in the order of the SHA-256 of
`4563:<id>`:

1. the first on which only the plain system states a rule that did not apply;
2. the first on which ours does worse: it states such a rule and plain does not, or it cites no needed
   paragraph and plain cites one;
3. the first on which neither states such a rule and both cite a needed paragraph.

If there is none of a kind, that is said, and nothing else takes its place.

## Changes since

- 25 December 2026, before any answer was counted: the plain system is also told to say so if it states
  a rule that did not apply. Otherwise it could be right about that and have no reason to write it.
  In the words that count as saying so, "must be replaced" no longer does.
- 25 December 2026, before a model was tried: the model is chosen on the development questions of the
  invented set that have an answer. The settings, the largest prompt and the largest reply are those of
  the real run. What is said above about row 5 of the search was "near 0"; now it says what exactly is
  0. No rule changed by that.
- 25 December 2026, after reading answers to invented development questions, before any real one: the
  report also shows how often a claim states a rule that did not apply and is let off for its words. In
  the first answers a claim was let off for a word about another rule, and the paragraph on "says so"
  now gives that case. The main figure and the list of words stay as they were.
- 25 December 2026, the same day, before any real question: what was missing in the description. What the
  intervals do not tell, the two commands, where a run stops for memory, what the count of earlier test
  runs rests on, and which model is pinned until the choice is finished. No figure and no rule changed
  by that.
- 25 December 2026, after part of the answers for the choice of the model were counted, before any real
  question: the choice does not go on with the other 20 answers of `qwen3.5:4b`. Both models are asked
  all 34 again from one commit. Some of the invented questions had been reworded after the first answers,
  and answers of another state are not mixed in here any more than elsewhere. The three steps stay as
  they were, and the new count decides whatever the first one was.
