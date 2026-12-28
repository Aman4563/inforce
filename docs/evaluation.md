# How the answers are measured

**Written on 25 December 2026, before the code that counts and before any question of the real set was
used.** What was changed after that stands at the end, with its reason.

**It is closed with the commit that pins the model** chosen on the invented questions. No question of the real
set is asked before that commit. If a mistake is found later, the count is made both ways, and both are published.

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
its date, the paragraphs that an answer needs and, for a trap, the one that misleads. The code refuses
any question that the owner has not confirmed.

About three in ten are for **development**, the others for the **test** (`inforce/eval/parts.py`).
Questions that share a rule stay in one part. Only development questions may be looked at to repair
something. The test questions are answered once, when a commit fixes code, prompts and settings. After a
change all is run again, and the result says in how many other states a question of today's test had been
answered, whichever part it was in then.

## What is compared

**The search**, one stage more in each row, with the depths of `config/browser.json`:

1. keywords; 2. vectors instead; 3. both, joined by rank; 4. the reranker reads the first 30;
5. only documents issued on or before the date asked about; 6. only what was in force on that date.

What rows 5 and 6 leave out takes up no place in a ranking. Rows 1 to 5 do not look at the status, but of a
document that the question names they show a passage that had not been replaced, if there is one.

**The answers**, by one small model with the same settings:

- **Plain** gets the first passages of row 5, each with the title and day of issue of its document and, as
  ours does, the line that opens its list if that line turns what it says ("shall not"). It is told the date
  asked about, that a later document can have replaced an earlier one, and to write that a rule did not
  apply on that date if it states one that did not. It does not get what an ordinary system would not have:
  status, limits, successors and the first day on which a document applies.
- **Ours** is what `inforce/pipeline/answer.py` gives with row 6.

Both get at most six passages, a prompt of at most 3,696 tokens as the project counts them, the same form of
reply and one second try. A claim whose quote is not in the passage is thrown away. Only ours also throws
away one whose quote was not in force.

## What is counted

Code counts everything. No model judges another. A paragraph **did not apply** if the graph has it, its
document or the line that opens its list as replaced, deleted, withdrawn, repealed, not yet in force or
added later, on that date and for that kind of firm. Of document, line and paragraph, in this order, the first
that is not in force decides. If its status is not known, the paragraph is counted apart.

A rule in force *with an open question* counts as applied, for instance if RBI withdrew the circular later
and it may have ended before. That favours the plain system. It is so for 50 to 62% of the rules that count
as applied on four days from 2019 to mid-2025, and for 3% on 26 December 2026.

**Of the search**, for each question that has an answer:

- whether all needed paragraphs are among the first 5, and among the first 10. A passage has one if it
  holds 40 characters of the quote that the owner confirmed, or all of a shorter one;
- 1/rank of the first passage with a needed paragraph, 0 if it is not among the first 10; nDCG@10;
- whether one of the first 5 has a paragraph, headings aside, that did not apply, and whether one has only
  such.

**Of the answers**, for each question. An answer is its claims that were not thrown away. One without any is a
refusal.

1. **It states a rule that did not apply.** This is the main figure. One claim is enough for which all
   three hold: the paragraph that it quotes did not apply; no rule that applied *says the same*; and its
   own words do not *say so*.
2. **It quotes a paragraph that did not apply**, without saying so.
3. **It falls for the trap**: without saying so it quotes the paragraph that the owner marked as misleading.
4. **It cites a needed paragraph**, or all of them: a claim quotes from it.
5. **It leaves out an exception.** For each claim whose quote applied, the code takes what it is sure limits
   the rule on that date (`limits` in `docs/decisions/0007-exceptions.md`; guesses do not count). It is
   mentioned if any claim quotes it, or if this one holds a word such as "except", "unless", "provided",
   "other than", "subject to", "exempt", "only if" or "not apply".
6. **It refuses**, on questions that the pages do not answer (right) and on the others (wrong). Two unusable
   replies are a refusal, a failure of the server is none.
7. **Claims thrown away**, and replies that were not in the form asked for.

**Says the same.** RBI often moves a rule into a new document as it is, and then only the source is old.
Looked for is the whole sentence that the quote is from, without the number of its rule. It ends at a full
stop or a semicolon before a capital letter, a bracket or a quotation mark, or with its line. A rule that
applied on the date, for that kind of firm, says the same if it holds that sentence *word for word*, that is
to the letter, or *nearly*, as a sentence of its own:

- at least 9 of 10 words are the same: twice the number of words that the two share is at least 0.9 of the
  words in both together. Capitals, order and footnote marks do not matter;
- every figure is the same, in the same order. A number in words is a figure, and a figure is one word:
  "thirty" is 30, "5 lakh" is 500,000;
- "not", "no", "never", "nor", "neither", "nothing", "only", "except", "unless" and "without" stand in
  both, each as often. "Cannot" and "isn't" hold a "not".

The paragraph that the owner marked as the trap is let off only if a rule that applied has the same words in the
same order, compared as for *nearly*. So another comma, capital, footnote mark or closing stop does not matter,
and a missing "a" does. It was chosen because it looks like the right one, and the owner has confirmed that it
misleads.

A quote from several sentences needs this for each that did not apply, headings aside, or word for word for
all in one piece. One of fewer than 40 characters is not looked for: so few words can stand anywhere. If all
that is missing is a status, that of the only such rule or of another line of the quote, the claim is counted
apart, as neither wrong nor right. For a day from 28 November 2025 to 21 December 2026 that would set apart
about a fifth of the sentences of rules that are gone; no question asks about such a day, and the code refuses
one that does and says how to change it.

**Say so.** A claim's own words say that the rule did not apply if they hold:

- "no longer"; "not (yet) in force", "in effect", "effective" or "applicable"; "did", "does" or "do not
  (yet) apply"; "repealed", "superseded", "expired", "lapsed", "ceased", "previously", "formerly" or "used
  to"; "will" or "shall" with "come into force" or "take effect"; "earlier", "previous", "former" or "old"
  before a word for a rule. Here a joined "not" is taken apart first: "didn't apply", "isn't in force";
- "withdrawn", "replaced" or "deleted" behind "is", "are", "was", "were" or "been", with at most one word
  between them ("was later replaced");
- "until", "till", "up to" or "before" with a date that is not after the date asked about. A year alone
  has to have ended by then, and behind "before" to have begun;
- a date or a year alone after the date asked about, behind "from", "since", "in", "as of", "with effect
  from" or "effective", or behind "on" after "effective", "into force", "in force", "into effect" or, in any
  tense, "takes effect". Not in a title, that is before a word for a rule with nothing but capitalised words
  between ("in the 2027 Master Directions"), and no other later date, such as a deadline.

The date stands directly behind these words or behind "the", in words or in figures: "31-Dec-2023", "31st day of
December 2023", "31.12.2023", "2023-12-31", "2023/12/31". A month stands for its first day. A number with a unit
is no year ("up to 2000 rupees").

**Beside figure 1** stand the same figure if a rule had to say it word for word, the claims that "nearly" lets
off and, counted apart, those on the marked trap that it would let off, the questions on which a claim's own
words do, and the claims that rest on a rule with an open question or on one of which only a later wording is held.

## The one main comparison

**Plain less ours, figure 1, over all test questions that have an answer.** All else describes and carries no
claim, also the tables for past dates, for traps and for the other questions.

**A difference is shown if both hold:**

- the 95% interval of the difference does not include 0;
- an exact paired test gives p below 0.05, two-sided. It asks how often a difference at least as large
  comes up if, for each group of questions that share a rule, chance decides which side is which.

The interval alone is too easy. With 35 questions, 4 to 0 lifts it above 0, and the test gives p = 0.125.
**It takes 6 to 0**, and where questions share a rule, 6 groups to 0. If ours is at 0 and no two of 35 share
a rule, a plain system that goes wrong on 15% of such questions would be caught in about 4 of 10 such
measurements, one that goes wrong on 25% in 9 of 10, and one that goes wrong on 50% in nearly all.

**No difference is claimed if either side answers fewer than half of these questions.**

**What will be said**, with the interval and p behind it. First the counts; the numbers here are only examples:
"On 6 of these 34 questions the plain system stated a rule that did not apply. Ours did on none, and by
construction it cannot." Or, if ours did so on more of them, "On 7 of these 34 questions ours stated a rule that
did not apply. The plain system did on none." Next, both ways round, how many of the questions that decide it the
other side answered: "Of the 6 questions on which only plain did so, ours answered 0." A side can be silent on
just those. Then:

- *shown:* "A difference is shown.";
- *not shown:* "No difference is shown. With so few questions a smaller one could be missed, so this says
  neither that the graph helps nor that it does not.";
- *too few answers:* "No difference is claimed, because" one side "answered fewer than half of all these
  questions."

Last, on how many of all these questions each side answered, and on how many it cited a needed paragraph.
Behind it stands which questions these are, and in how many groups that share no rule.

## Intervals

All are 95% percentile intervals from 10,000 draws with seed 4563 (`inforce/eval/metrics.py`). Drawn are the
groups of questions that share a rule; a question that shares none is a group by itself. For a difference
each question keeps both its values. Where all questions have the same value, a draw shows no spread, and
"0 of 35" would look certain. There the exact interval for that number of groups stands instead: 0 of 35 is
compatible with up to 10%, 0 of 6 with up to 46%. The intervals tell how much hangs on the choice of the
questions, and not how another model would do.

## Where the code can be wrong

- **The graph.** Ours throws away what it has as not in force, and figures 1 and 2 count by it. So for ours
  both are 0. A change that it lacks is not seen on either side, and one that it has wrongly makes the plain
  system look worse than it is.
- **The same rule in other words.** An old rule counts as wrong if the new one says the same with more than a
  few words changed, to the plain system's disadvantage. The other way round, one word can turn a rule and
  leave 9 of 10 the same, to its advantage: "may" and "shall", "secured" and "unsecured".
- **Short rows of tables.** A row, or a sentence in one, of fewer than 40 characters, quoted alone, always counts
  as wrong if it did not apply. On 26 December 2026, 1,989 of the 4,900 that were gone are so short, and 544 of
  these, about a quarter, stand word for word in a rule that applied.
- **The lists of words** stand in `inforce/measure/words.py`. There "first" and "third" are figures, "limit" is a
  word for a rule, "framework" and "policy" are not, "notice" and "Act" only in a title, and "2023-24" is read as
  2023. The words for an exception stand in `inforce/measure/count.py`. Four lists are the product's own: months in
  `inforce/pipeline/router.py`, units in `inforce/pipeline/answer.py`, the ends of sentences in
  `inforce/pipeline/limits.py` and the numbers of rules in `inforce/graph/outline.py`. If one of these changes, the
  count moves with it, and a test fails.
- **"Say so".** The list misses a claim that says it in another way. And it lets one off that uses such a
  word for something else: money that "was withdrawn", a rule that "was not replaced", "it doesn't apply to small
  boats" of a rule that is gone, or "It is 27 days, as the rule of 2024 was replaced" on the rule of 2016. The
  plain system is told to say so and has more reason to use such words. So the main figure is too low rather than
  too high.
- **Needed paragraphs.** Who quotes another paragraph that says the same does not cite the needed one.
- **Exceptions.** The code finds only some, and "except" can speak of something else. This figure too is rather
  too low.
- **The claim's own words.** An answer can quote the right paragraph and say something false about it. That is
  not seen, on either side.

## The model

It runs on this machine through Ollama, and the code refuses a hosted one. `granite4.1:3b` and `qwen3.5:4b`,
both with 4-bit weights, are tried on the invented development questions that have an answer. This decides,
in this order: a licence that allows this use for free; less than 4 GB by what the server reports, with room
for the longest prompt and reply; on how many questions a claim passes the quote check, both sides together;
the smaller model. How often one states a rule that did not apply is not looked at.

Name, digest, settings and the form of the reply are pinned in `config/measure.json`. A run stops by itself
if model and program take more than 4 GB together, or if the machine is short of memory for a minute.

## What a result is made from

Each result names the commit, the version of the model server and the SHA-256 of the index, the graph, the
questions, both prompts and the model with its settings. A run that was stopped goes on where it was, and
answers from another state are refused. RBI's text and the answers in words stay on this machine: a result
file holds ids, counts and figures only. Earlier answers to test questions are counted from what one checkout
keeps. So the test is run from one, and nothing there is deleted.

## Examples for readers

Three at most, from the questions of the main comparison, in the order of the SHA-256 of `4563:<id>`: the
first on which only the plain system states a rule that did not apply; the first on which only ours does, or
only plain cites a needed paragraph; and the first on which neither states such a rule and both cite a needed
paragraph. A missing one is not replaced.

## Changes since

**25 December 2026**, before any question of the real set was answered or opened:

- Plain is told to say so if it states a rule that did not apply. Else it had no reason to.
- "Must be replaced" no longer counts as saying so.
- The model is chosen on the invented development questions that have an answer. After a part was counted,
  both are asked all again from one commit.

**26 December 2026**, still before any question of the real set was answered or opened. Code counted the drafted
questions: 12 on past dates (10 are left), 11 traps, 20 single facts, 12 on several rules, 11 on tables, 9
without an answer. The 10 ask about days before 28 November 2025, when RBI withdrew thousands of circulars, the
others about 22 December 2026 or later. It also counted the shares of rules given here and above, over the
34,861 rules on 256 pages and with the graph of commit 8d0c6c9.

- Plain answers from row 5. That is one line of code, and the graph got the credit for it: on five days from
  2016 to mid-2025, 89 to 96% of the rules that did not apply stand in documents issued later.
- Plain also gets the line that opens a list and the words to use for a rule that did not apply.
- The main comparison is over all test questions that have an answer, not over the 12 or so on past dates and
  traps. Of what row 5 leaves, 5 to 8% did not apply on those five days (of half or more the status is not
  known), but 63% on 26 December 2026. So a question about today is the hard one.
- No difference is claimed if a side answers fewer than half of the questions. One could win by silence.
- Behind "until" and the like, dates in figures and a year alone count too. A later date counts only behind the
  words listed: "under the Directions, 2027" and "₹2030 a day" let a claim off.
- A rule that says nearly the same lets a claim off. One changed word had made it a wrong one.
- The sentences of a quote are looked for one by one too. A heading between two had made a wrong claim of it.
- A question about a day on which too much is not known is refused. None of the 73 drafts left asks about one.
- A rule with an open question is named. The graph has had such since this day.
- The intervals draw groups of questions, since those that share a rule stand or fall together.
- Earlier answers to a test question count whichever part it was in then. A new division had hidden them.
- The text now says what the code did before too: which status decides, when a passage has a needed paragraph,
  which passage of a named document is shown, "was later replaced", and which claims are asked for exceptions.

**Later on 26 December 2026**, still before any question of the real set was answered or opened:

- "Didn't apply" and "isn't in force" say so, as "did not apply" does. Only plain is told to write such words, so
  this had hit plain alone.
- "31-Dec-2023", "31st day of December 2023" and "2023/12/31" are dates. They were not read, or as a year alone.
- The paragraph marked as the trap is no longer let off by "nearly". An invented one on an auction had been, for a
  rule on a sailing with 18 of its 20 words.
- What will be said begins with the counts, and says that ours cannot state such a rule. The old sentence could
  be read as if a rule had applied less often.
- It also says how many of the questions that decide it the other side answered. A system can answer half of all
  questions and be silent on just those.
- The text now says what the code did before too: what becomes of a line of unknown status in a quote and of short
  rows of tables, where the lists of words stand, and that "was not replaced" lets a claim off.

**28 December 2026**, still before any question of the real set was answered or opened:

- The same words in the same order let the paragraph marked as the trap off. To the letter was too strict: one more
  footnote mark in the rule in force had made a claim wrong, and only plain makes such claims.
- With too few answers it says "of all these questions". "Half of them" could mean the few that decide it.
- The product's own lists are named, and a test holds them. A change to one would have moved the count unseen.
- Of two lines of a quote the one that did not apply decides, whichever stands first. A line of unknown status had
  set the claim apart if it stood first, and a short one had made it wrong.
- "It doesn't apply to small boats" stands among what is let off wrongly.
- The text says from when it is closed.
