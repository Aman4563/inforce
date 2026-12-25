# How the answers are measured

**Written on 25 December 2026, before the code that counts and before any question of the real set was
used.** What was changed after that stands at the end, with its reason.

inforce answers questions on RBI's rules for a date. A search finds passages, a model makes claims from
them, and code checks each claim's quote against the source. Two things are ours: the graph, which
says whether a rule was in force on the date, and the search for what limits a rule. This is about
what the two are worth: **how often does a plain search-and-answer system state a rule that did not
apply on the date asked about, or leave out its exception, and how much of that do they remove?**

About 35 questions decide. Ours can't state such a rule by construction, so they tell how often the
plain system does, if the graph is right.

## The questions

Up to 60 questions of six types: a single fact, a value from a table, several rules together, a past
date, a trap (an old rule looks like the answer) and a question that the pages do not answer. Each has
its date, the paragraphs that an answer needs and, for a trap, the paragraph that misleads. The code
refuses any question that the owner has not confirmed.

About three in ten are for **development**, the others for the **test** (`inforce/eval/parts.py`).
Questions that share a rule stay in one part. Only development questions may be looked at to repair
something. The test questions are answered once, when code, prompts and settings are fixed by a
commit. If anything is changed after that, everything is run again, and the result says in how many
other states a question of today's test had been answered before, whichever part it was in then.

## What is compared

**The search**, one stage more in each row, with the depths of `config/browser.json`:

1. keywords; 2. vectors instead; 3. both, joined by rank; 4. the reranker reads the first 30;
5. only documents issued on or before the date asked about; 6. only what was in force on that date.

What rows 5 and 6 leave out is gone before a ranking is cut, so it takes up no place. Rows 1 to 5 do not
look at the status, but for one thing: of a document that the question names they show a passage that had
not been replaced, if there is one.

**The answers**, by the same small model on this machine, with the same settings:

- **Plain** gets the first passages of row 5, each with the title and the date of issue of its document
  and, as ours does, the line that opens its list if that line turns what it says ("shall not"). It is
  told the date asked about, that a later document can have replaced an earlier one, and to write that a
  rule did not apply on that date if it states one that did not. It gets no status, no limits and no link
  to a successor. Nor does it get the first day on which a document applies: an ordinary system would not
  have that.
- **Ours** is what `inforce/pipeline/answer.py` gives with row 6.

Both get at most six passages and a prompt of at most 3,696 tokens as the project counts them. Passages
that do not fit are left out from the end, and the number that each side read is reported. Both have the
same form of reply, one second try, and the same check that the quote is in the passage. A claim that
fails it is thrown away on both sides. Only ours also throws away a claim whose quote was not in force.

## What is counted

Everything is counted by code. No model judges another. A paragraph **did not apply** if the graph has
it, its document or the line that opens its list as replaced, deleted, withdrawn, repealed, not yet in
force or added later, on that date and for that kind of firm. Asked in the order document, line, paragraph,
the first that is not in force decides. If the graph does not know the status of that one, the paragraph
is counted apart and never as one that did not apply.

**Of the search**, for each question that has an answer:

- whether all needed paragraphs are among the first 5, and among the first 10. A passage has one if it
  holds 40 characters of the quote that the owner confirmed, or all of a shorter one;
- 1/rank of the first passage with a needed paragraph, 0 if it is not among the first 10; nDCG@10;
- whether a rule that did not apply is among the first 5. A passage counts if one of its paragraphs,
  headings aside, did not apply. Passages in which none applied are given beside it.

**Of the answers**, for each question. An answer is its claims that were not thrown away. One without
any is a refusal, whoever caused it.

1. **It states a rule that did not apply.** This is the main figure. One claim is enough for which all
   three hold: the paragraph that it quotes did not apply; no rule that applied *says the same*; and its
   own words do not *say so*. Both are laid down below.
2. **It quotes a paragraph that did not apply**, without saying so, whether or not another rule says the
   same. So 1 is a part of 2.
3. **It falls for the trap**: without saying so it quotes the paragraph that the owner marked as the
   misleading one. For traps only.
4. **It cites a needed paragraph**: a claim quotes from it. Also: it cites all of them.
5. **It leaves out an exception.** For each quoted paragraph that applied, the code takes what it is
   sure limits it on that date (`limits` in `docs/decisions/0007-exceptions.md`; guesses do not count).
   An exception is mentioned if a claim quotes it, or if the claim on the rule holds a word such as
   "except", "unless", "provided", "other than", "subject to", "exempt", "only if" or "not apply".
6. **It refuses**, on questions that the pages do not answer (right) and on the others (wrong). A reply
   that was unusable twice is a refusal. If the server fails, the run stops and is taken up again.
7. **Claims thrown away** because their quote is not in the passage that they name, and replies that were
   not in the form asked for. For ours, the claims whose quote was not in force stand apart.

**Says the same.** RBI often moves a rule into a new document as it is, and then only the source is old.
Looked for is the whole sentence that the quote is from, without the number of its rule. It ends at a full
stop or a semicolon before a capital letter, a bracket or a quotation mark, or with its line. A rule that
applied on the date, for that kind of firm, says the same if it holds that sentence *word for word*, or
*nearly*, as a sentence of its own:

- at least 9 of 10 words are the same: twice the number of words that the two share is at least 0.9 of the
  words in both together. Capitals, order and footnote marks do not matter;
- every figure is the same, in the same order. A number in words is a figure, and a figure is one word:
  "thirty" is 30, "5 lakh" is 500,000;
- "not", "no", "never", "nor", "neither", "nothing", "only", "except", "unless" and "without" stand in
  both, each as often. "Cannot" and "isn't" hold a "not".

A quote from several sentences needs this for each that did not apply, headings aside, or word for word for
all in one piece. One of fewer than 40 characters is not looked for, since so few words can stand anywhere. If
the graph does not know the status of the only such rule, the claim is counted apart, neither as wrong nor as
right. "Nearly" favours the plain system. So beside figure 1 stand the count with "word for word" only and
the number of claims let off by it.

**Say so.** A claim's own words say that the rule did not apply if they hold one of these:

- "no longer"; "not (yet) in force", "in effect", "effective" or "applicable"; "did", "does" or "do not
  (yet) apply"; "repealed", "superseded", "expired", "lapsed", "ceased", "previously", "formerly" or "used
  to"; "will" or "shall" with "come into force" or "take effect"; "earlier", "previous", "former" or "old"
  before a word for a rule;
- "withdrawn", "replaced" or "deleted" behind "is", "are", "was", "were" or "been", with at most one word
  between them ("was later replaced");
- "until", "till", "up to" or "before" with a date that is not after the date asked about. A year alone
  has to have ended by then, and behind "before" to have begun;
- a date or a year alone after the date asked about, behind "from", "since", "in", "as of", "with effect
  from" or "effective", or behind "on" after "effective", "into force", "in force", "into effect" or, in any
  tense, "takes effect". Not in a title, that is before a word for a rule with nothing but capitalised words
  between ("in the 2027 Master Directions"), and no other later date, such as a deadline.

The date stands directly behind these words or behind "the", in words or in figures ("31 December 2023",
"31.12.2023", "2023-12-31"). A month with its year stands for its first day. A number with a unit is no year
("up to 2000 rupees"). How often the words let off a claim on such a rule stands beside figure 1, since much
hangs on this list.

## The one main comparison

**Plain less ours, figure 1, over all test questions that have an answer.** All other figures describe.
None of them is a second chance for a claim that this one does not carry, nor are the tables for past dates,
for traps and for the other questions.

**A difference is shown if both hold:**

- the 95% interval of the difference does not include 0;
- an exact paired test gives p below 0.05, two-sided. It asks how often a difference at least as large
  comes up if, for each group of questions that share a rule, chance decides which side is which.

The interval alone is too easy. With 35 questions, 4 to 0 lifts it above 0, and the test gives p = 0.125.
**It takes 6 to 0**, and where questions share a rule, 6 groups to 0. If ours is at 0 and no two of 35 share
a rule, a plain system that goes wrong on 15% of such questions would be caught in about 4 of 10 such
measurements, one that goes wrong on 25% in 9 of 10, and one that goes wrong on 50% in nearly all.

**No difference is claimed if either side answers fewer than half of these questions.** A side that says
nothing states no wrong rule either.

**What will be said**, with the counts, the interval and p behind it:

- *shown:* "On these questions the plain system stated a rule that did not apply more often than ours", or
  the other way round;
- *not shown:* "On these questions no difference was shown", and behind it "With so few questions a smaller
  one could be missed, so this says neither that the graph helps nor that it does not";
- *too few answers:* "No difference is claimed on these questions, because" one side "answered fewer than
  half of them".

The same sentence says how many of the questions each side answered and on how many it cited a needed
paragraph. Behind it stands which questions these are, and in how many groups that share no rule.

**What it cannot show.** Ours throws away what the graph has as not in force, and figures 1 and 2 count by
the same graph. So for ours both are 0 by construction, and where the graph is wrong, neither side's mistake
is seen. Figures 3 and 4 rest on what the owner confirmed and not on the graph alone. Row 6 of the search has
no passage in which none of the rules applied, for the same reason, but it can have one in which one did not.

## Intervals

All are 95% percentile intervals from 10,000 draws with seed 4563 (`inforce/eval/metrics.py`). What is
drawn are the groups of questions that share a rule; a question that shares none is a group by itself.
For a difference each question keeps both its values. In the search table each row is also compared with
the row above. Where all questions have the same value, a draw shows no spread, and "0 of 35" would look
certain. There the exact interval for that number of groups stands instead: 0 of 35 is compatible with up
to 10%, 0 of 6 with up to 46%. The intervals tell how much hangs on which questions were drawn, and not how
another model, or this one with other settings, would have done.

## Where the code can be wrong

- **The graph.** A change that it lacks is seen by neither side, and one that it has wrongly makes the
  plain system look worse than it is.
- **The same rule in other words.** Quoting an old rule counts as wrong if the new one says the same with
  more than a few words changed, to the plain system's disadvantage. The other way round, one word can turn a
  rule and leave 9 of 10 the same, to its advantage: "may" and "shall", "secured" and "unsecured", "monthly"
  and "quarterly".
- **"Say so".** The list misses a claim that says it in another way. And it lets one off that uses such a
  word for something else: "It is 27 days, as the rule of 2024 was replaced" quotes the rule of 2016 as the
  one that applies. The plain system is told to say so and has more reason to use such words. So this is
  mostly to its advantage, and the main figure is too low rather than too high.
- **Needed paragraphs.** An answer may rest on another paragraph that says the same. It then counts as
  not citing the needed one, on either side.
- **Exceptions.** The code finds only some of them, and a word such as "except" can speak of something
  else. So the figure is too low rather than too high. The reader of ours sees what the code found under
  each claim. That is so by construction and no result.
- **The claim's own words are not checked.** An answer can quote the right paragraph and say something
  false about it. This measurement does not see that, on either side.

## The model

One small model that runs on this machine through Ollama, for both sides. The code refuses a hosted one.
`granite4.1:3b` and `qwen3.5:4b`, both with 4-bit weights, are tried on invented pages. This decides, in
this order: a licence that allows this use for free; less than 4 GB by what the server reports, with the
context that the longest prompt and reply need; on how many of the invented development questions that have
an answer at least one claim passes the quote check, both sides together; the smaller model. How often one
states a rule that did not apply is not looked at.

Name, digest, settings and the form of the reply are pinned in `config/measure.json`. A run stops by itself
if the model and the program that asks it take more than 4 GB together, or if the machine is short of memory
for a minute.

## What a result is made from

Each result names the commit, the version of the model server and the SHA-256 of the index, the graph, the
questions, both prompts and the model with its settings. A run that was stopped goes on where it was, and
answers from another state are refused. RBI's text and the answers in words stay on the machine that made
them. A result file holds ids, counts and figures only. Earlier answers to test questions are counted from
what is kept in the same checkout. So that is not deleted, and the test is run from one checkout.

## Examples for readers

Three at most, from the questions of the main comparison, in the order of the SHA-256 of `4563:<id>`: the
first on which only the plain system states a rule that did not apply; the first on which ours does worse,
because it states such a rule and plain does not, or cites no needed paragraph and plain cites one; and the
first on which neither states such a rule and both cite a needed paragraph. If there is none of a kind, that
is said, and nothing else takes its place.

## Changes since

**25 December 2026**, before any question of the real set was answered or opened:

- Plain is told to say so if it states a rule that did not apply. Else it had no reason to write it.
- "Must be replaced" no longer counts as saying so, since it speaks of something else.
- The model is chosen on the invented development questions that have an answer.
- The report shows how often words let a claim off, after they did for one that spoke of another rule.
- Both models are asked all 34 again from one commit, after a part was counted. The new count decides.

**26 December 2026**, still before any question of the real set was answered or opened. Code counted how
many drafted questions there are of each type: 12 on past dates, 11 traps, 20 single facts, 12 on several
rules, 11 on tables, 9 without an answer. All but those on past dates ask about a day after 28 November 2025,
when RBI withdrew thousands of circulars. No question was read for this.

- Plain answers from row 5. Leaving out later documents takes one line, and the graph got the credit for it.
- Plain gets the line that opens a list, as ours does, and the words to use for a rule that did not apply.
- The main comparison is over all test questions that have an answer, not over about 12 on past dates and
  traps. With row 5, past dates are easy: nearly all wrong rules there stand in later documents. What is hard
  is a question about today.
- No difference is claimed if a side answers fewer than half of the questions. One could win by silence.
- Dates in figures count behind "until" and the like. A later date counts only behind the words listed, since
  "under the Directions, 2027" and "₹2030 a day" let a claim off.
- A rule that says nearly the same lets a claim off. One changed word had made it a wrong rule.
- The intervals draw groups of questions that share a rule, since these stand or fall together.
- Earlier answers to a test question count whichever part it was in then. A new division had hidden them.
