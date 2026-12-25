# 0007: Show what limits a quoted rule, and say what was searched

**Status: decided 2026-12-25.** Applies to the answer step (`inforce/pipeline/answer.py`,
`prompt.py`) and to what finds the exceptions (`limits.py`, `whole_rule.py`).

A passage holds a part of a page. The proviso, note or exception to its rule often stands in the next
paragraph, behind the whole list, in a table, in a later rule or in the heading above. An answer from
the passage alone would then be wrong and look right.

## Decision

**The reader's part is made by code.** Each claim carries, for every paragraph it quotes, what the
code finds that limits it on the date asked about: the text, the paragraph ids, the notes, the lines
that open the list an exception stands in, whether it stands elsewhere on the page, and whether the
model was given it. Behind that it says where the rule goes on in the source, or may go on, with the
paragraph id. None of this depends on what the model says or on what fitted into its prompt.

**A guess is shown as one.** Some rules say whose limit they are. They name a rule by its number and
say that it does not apply, applies only to some, starts later, is changed, ends or is not met. Or
they begin with "However" or "Notwithstanding the conditions above" and so speak of the rule before
them. These limit it (`limits`), and so does a heading that says whom its part does not concern, such
as "(not applicable to ...)", "(other than ...)" or "(... only)". Others only speak like a limit:
"The above shall not apply ...", "In exceptional cases ...". They may change each rule before them up
to the last heading, or speak of something else, so they stand apart (`may_change`). So does an
exception for a number that two rules of the page have, and whatever is found by way of a guess.
On the pages in force 97 later rules are guesses. 44 of them speak of a repeal and can only mean the
rule on it. The other 53 were read: 40 do change a rule before them, 13 do not.

**A number alone is no sign of a limit.** On the pages in force 451 lines name another rule of their
page by its number, and most only refer to it. All were read: 52 are taken as a limit of that rule by
the wordings in `limits.py`, and five that change it in words of their own are missed (see below).

**So the rules that only name the quoted one are listed, unjudged** (`named_in`). For each other rule
that names its number, alone or in a list or a range, the reader gets one id: that of the first line
that does, is in force on the date and does not stand there already as a limit or a guess. So a rule
that is shown in part is listed too if another line of it names the number. Rows of tables, headings
and text under no number count as well. A number does not count if the words give it to another
document: "paragraph 5 of the Loan Directions", "the Loan Directions, 2025 except paragraph 5", or
under "the following provisions of the Loan Directions:". Nobody has judged what these lines say, so
nothing is said about them. The model never gets the list: it costs no token and changes no byte of a
prompt.

**A quote with nothing under it does not mean that there is no exception.** So every claim carries
the same sentence (`looked_for`): what the code searched for, that rules which only name this one are
listed apart, unjudged, and that there may be other exceptions, here or in other documents.

**The model gets the exceptions, not the rest of every rule.** Under each passage stands what limits
its lines and, apart from that, what may change them, together up to 750 tokens of text. An exception
can be quoted like a passage: it goes through the same checks and is cited with its own paragraph. A
passage that begins inside a list also gets the line that opens the list, if that line holds a word
such as "not" or "except": without it a ban reads as a permission.

**The whole prompt, with the chat's own frame, counts at most 3,696 tokens.** The passages come first,
then the exceptions in the order of the passages, then the guesses. One that does not fit is left out
whole and named by its paragraph id, and so is the place where a rule goes on behind its passage. A
second try has the same limit, so it may hold fewer. If the passages themselves do not fit behind the
question, the last ones are left out, and `Answer.no_room` names them.

**An exception in other words is named.** A page holds one wording. Its notes may say that an
exception was added or changed after the date asked about, or an amendment may have replaced it by
then. That text is not the one of the date, so it is neither given nor shown. But the rule may have
had an exception on that date too, and the page does not say, so the model gets the paragraph id as
one that is left out, and the reader gets the ids with the reason. If a later line of the rule itself
is such a line, the rule "may go on" there.

## Counting without the tokenizer

The browser model's tokenizer is not installed with the project. `prompt_tokens.py` splits a text as
that tokenizer does and adds up the counts of the words and signs in `prompt_tokens.txt`; a piece
that is not listed counts by its bytes, and no token is shorter than a byte. So it counts at least as
many as the tokenizer. `scripts/export_token_counts.py` makes the list and checks this on every
paragraph of the collection and 260,000 random strings. The list holds single words in the order of
the alphabet. A word that the pages only write with a capital letter could be a person's name, so it
is left out; places, months, offices and the like were read and put back by hand.

It counts too many: over the texts of the 1,766 passages in force 0.9% in all, at most 24.6% for one
of them. The list was made from these pages. With a list from half of the documents, the passages of
the other half were counted 8.6% too high, so the list should be made again when the collection
grows. The counts are those of the main browser model; another model needs its own list.

17 tokens are kept for what the chat puts around the prompt. That holds if the instructions are sent
as the system message. If all of it is sent as one user message, the model's template adds a system
message of its own, and it takes 23.

## Measured on 25 December 2026

One draw, with the seed 6143, which was written here before the first search:

- 200 headings of documents in force, as questions for 25 December 2026. No earlier draw used them.
- 200 questions in a rule's own words for the same date: "What does RBI require:" and the first 18
  words of a line drawn from the passages in force.
- 1,000 times six passages drawn at random, for 15 December 2025, from the documents that were in
  force on that day too.

| | Headings | A rule's own words | Random passages |
|---|---|---|---|
| Date asked about | 25 December 2026 | 25 December 2026 | 15 December 2025 |
| Prompts, passages in them | 200, 1,200 | 200, 1,200 | 1,000, 5,956 |
| Passages with a sure exception that have all of it | 92.3% (217 of 235) | 87.3% (214 of 245) | 59.2% (1,032 of 1,743) |
| Prompts with a sure exception that leave none out | 90.6% (115 of 127) | 84.6% (104 of 123) | 49.3% (430 of 872) |
| The same with the guesses: passages | 92.8% (270 of 291) | 87.3% (233 of 267) | 56.6% (1,117 of 1,975) |
| The same with the guesses: prompts | 90.4% (122 of 135) | 84.1% (111 of 132) | 45.5% (413 of 908) |
| Exceptions neither given nor named | 0 | 0 | 0 |
| Passages left out for lack of room | 0 | 0 | 44 |
| Longest prompt, by the tokenizer | 3,669 tokens | 3,679 tokens | 3,695 tokens |

A passage that lacks an exception names it by its paragraph id, and what the reader sees does not
depend on it. Of the 711 random passages that lack one, 491 had no room for it, 183 have one whose
words on that date are not held, and 37 have both. In 44 prompts the sixth passage did not fit. The
notes on words that have changed since the date take that room: 523 tokens on average in these prompts,
and 293 in all 1,000.

No prompt counted more than 3,696 tokens. Putting one together took at most 0.24 s when the 1,000 were
repeated on a calm machine; in the measured run, with other work on the machine, one took 0.59 s. The
first prompt of a process takes 0.9 s, because the graph is read then.

Besides the draw, each passage was tried alone: the 1,766 in force on 25 December 2026, the 1,399 of 15
December 2025 and the 2,718 of 1 June 2025, superseded pages included. For the first two dates 300
random prompts of six were tried too. Every exception, guess, opening line and further line of a rule
that the code finds was given or named.

## What is not found

- An exception in another document, such as a later circular that does not amend the page.
- One for a whole chapter, or for the Directions as a whole, that names no paragraph. So a chapter's
  heading that says whom it concerns is found for the lines right under it, not for those under the
  smaller headings in it.
- A later rule whose limit shows only in its second sentence or in words that are not in `limits.py`,
  one that stands behind the next heading and names no number, and one that is an item and not a rule
  of its own.
- A rule that stands before the one it limits and does not name it.
- One that names a number which no rule of the page has. There are two on the pages in force, both in
  notices that repeat a line of the Directions they change: `rbi:nt:13255/0009` and
  `rbi:nt:13407/0045`. On the pages of those Directions it is found.
- A line that opens a list and turns it only by a word such as "unless", "only" or "restricted" is
  not given to the model. The reader sees it.
- The words of an exception on a date for which the page has others. It is named, not shown.

Before later rules and headings were searched, 33 places on the pages in force were found by reading
where a rule or heading changes a quoted rule and nothing said so. 10 of them are now found as sure
and 19 as a guess. Four are still missed: `rbi:md:12951/0091`, `rbi:md:12942/0203`,
`rbi:md:12957/0327` and `rbi:md:13761/0024`. The search was fitted to these 33 places, so on a new page
more than four in 33 may be missed. The lines that name a rule by its number hold four more that are
missed: `rbi:md:12898/0053`, `rbi:md:12956/0070`, `rbi:md:13592/0361` and `rbi:md:13761/0025`. These
four and `rbi:md:12942/0203` are in `named_in`, unjudged, under the rule whose number they name.
Superseded pages have 264 more such lines. Those that are not found were read: 15 of them change a
rule, 14 by extending a period that the other paragraph sets.

`named_in` can name a rule that means something else by the number. Of the 451 lines three do, under
24 paragraphs: one speaks of an older circular, one of an annex, and one names a number that its page
has twice. Older notices that change other Directions name the paragraphs of those. By a search for
their words ("shall be substituted", "amendment of"), 119 of the 8,633 paragraphs with a list on 1 June
2025 have such a line in it.

## What the page has to show

Under every quote, whether an exception was found or not:

- The whole quoted paragraph, not only the quote: in 262 paragraphs the exception is a later sentence
  of the same paragraph. And the lines that open its list, which `paragraph_span` begins with: "(2)
  lend to another lender" can stand under "A lender shall not:".
- The headings above the paragraph, up to its chapter. A chapter may concern only some firms, such as
  those in the Middle Layer, and only its heading says so.
- "Exceptions to this rule:" for `limits`, each with its id, its notes and the lines that open its
  list. Those with `far` stand elsewhere on the page, and it says so.
- "This may change the rule, or speak of something else:" for `may_change`, apart from the exceptions.
- For `not_held` and `may_change_not_held` the ids and a sentence for the reason:
  - `added_later`: "The page has later words here. Something else may have stood here on your date."
    It does not mean that there was no exception then: of ten such places drawn at random, six had
    replaced earlier words.
  - `replaced`: "These words had been replaced by your date, and the page does not have the new ones."
  - `status_unknown`: "It is not known whether this held on your date."
- "The answering model did not see this." for an exception with `read` false. With `read` None no model
  was asked, and nothing is said.
- "Also named in paragraphs 45 and 52." for `named_in`: one quiet line below the limits, in the order of
  the page. It gives the number of the rule that each id stands in, as a link to the line with that id,
  and for a line under no number the heading above it. Of the 369 lines listed on the pages in force
  179 stand further down in their rule and do not bear its number; `Rules.reach` in `whole_rule.py`
  leads to the first line of the rule, which does. The page does not say what the lines hold. With no
  id there is no such line. On 25 December 2026 3,761 of the 15,006 paragraphs in force have one
  (25.1%), with one id in the middle and seven at most.
- "The rule goes on in the source here:" for `goes_on`, and "The rule may go on in the source here:"
  for `may_go_on`, with the id. These are more lines of the rule and not its exceptions.
- The sentence in `looked_for`, under every quote.

And once for the whole answer, if `no_room` holds any passage: "Some of the passages found did not fit
and were not read." A long question can be the reason, or the passages before them with their notes.
