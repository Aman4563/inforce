# 0007: Show what limits a quoted rule, and say what was searched

**Status: decided 2026-12-25.** Applies to the answer step (`inforce/pipeline/answer.py`,
`prompt.py`) and to what finds the exceptions (`limits.py`, `whole_rule.py`).

A passage holds a part of a page. The proviso, note or exception to its rule often stands in the next
paragraph, behind the whole list, in a table, in a later rule or in the heading above. An answer from
the passage alone would then be wrong and look right.

The code finds only some of these limits. Of 60 passages drawn by lot 27 had one, and in 15 of the 27
the code left out at least one (see "How much is found"). So nothing here may be read as "this rule has
no exception".

## Decision

**The reader's part is made by code.** Each claim carries, for every paragraph it quotes, what the
code finds that limits it on the date asked about: the text, the paragraph ids, the notes, the lines
that open the list an exception stands in, whether it stands elsewhere on the page, and whether the
model was given it. Behind that it says where the rule goes on in the source, or may go on, with the
paragraph id. None of this depends on what the model says or on what fitted into its prompt.

**A limit is called sure only where the page says whose it is** (`limits`). That is a proviso, note or
explanation in the rule itself. Or it is a rule that names the quoted one by its number and says that
it does not apply, applies only to some, starts later, is changed, ends or is not met. Or one that
begins with "However" or "Notwithstanding the conditions above" and so speaks of the rule before it. Or
a heading that says whom its part does not concern, such as "(not applicable to ...)", "(other than
...)" or "(... only)".

**Where the page leaves that open, it is a guess and stands apart** (`may_change`):

- A later rule that only speaks like a limit: "The above shall not apply ...", "In exceptional cases
  ...". It may change each rule before it up to the last heading, or speak of something else. On the
  pages in force 97 later rules are such guesses. 44 of them speak of a repeal and can only mean the
  rule on it. A language model read the other 53: 40 do change a rule before them, 13 do not.
- A proviso behind an item of a list, for the other items. It can mean that item or the whole list. For
  the item before it and for the lines that open the list it is sure. The pages in force have 40 of
  them, a guess for 257 lines. By the model's reading 9 mean the item before them alone, 19 the whole list,
  and 12 single out other items. In 7 of these 12 the item before them is not meant at all, so for that
  item "sure" says too much. It read the 110 notes, explanations and the like behind a list too: they
  speak of the whole rule or say of what, so they stay sure.
- An exception for a number that two rules of the page have, and whatever is found by way of a guess.

**A number alone is no sign of a limit.** On the pages in force 451 lines name another rule of their
page by its number, and most only refer to it. The model read all of them: 52 are taken as a limit of that rule by
the wordings in `limits.py`, and at least seven that change it in words of their own are missed (see
below).

**So two lists lead the reader to rules that nobody has judged.** They hold ids only, of lines that are
in force on the date and do not stand there already as a limit or a guess:

- `named_in`: for each other rule that names the number of the quoted one, alone or in a list or a
  range, the first line that does. So a rule that is shown in part is listed too if another line of it
  names the number. Rows of tables, headings and text under no number count as well. A number does not
  count if the words give it to another document: "paragraph 5 of the Loan Directions", "the Loan
  Directions, 2025 except paragraph 5", or under "the following provisions of the Loan Directions:".
- `same_heading`: the first line of each other rule under the same smallest heading that is not in
  `named_in`. What limits a rule is often the rule beside it, in words that name nothing. So
  `rbi:md:12965/0202`, on the funds that a firm must have, leads to `0205` with its table, which gives
  existing firms more time. Text under no number counts as a rule, the notes at the foot of a page do
  not. A heading inside a rule is not taken for that of the rules behind it.

Nothing is said about what these lines hold. The model never gets the lists: they cost no token and
change no byte of a prompt.

**A quote with nothing under it does not mean that there is no exception.** So every claim carries
the same sentence (`looked_for`): that a program searched the document and finds only some of the
exceptions, that the rules in the two lists are unjudged, and that the whole rule and the rules around
it have to be read on RBI's page before anyone relies on the quote.

**The model gets the exceptions, not the rest of every rule.** Under each passage stands what limits
its lines and, apart from that, what may change them, together up to 750 tokens of text. An exception
can be quoted like a passage: it goes through the same checks and is cited with its own paragraph. A
passage that begins inside a list also gets the line that opens the list, if that line holds a word
such as "not" or "except": without it a ban reads as a permission.

What stands in the prompt already is not printed twice but named by the id it stands under. If there is
more under that id, the words that the part begins with are given too. One passage can hold both what
limits a rule and what only may change it, and from the id alone the model could not tell which lines
are which.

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

## How much is found

60 passages were drawn by lot, 40 from those in force on 25 December 2026 and 20 from those in force on
1 June 2025. A language model read each with the whole text of its page, as this project holds it, and
wrote down what limits its rules before it saw anything that the code says about it. It read them once,
with no second reader, and no person has checked its reading, so the figures are rough. 27 of the 60 have a limit:

| Passages with a limit | When they were read | Now |
|---|---|---|
| Everything is shown, as a limit or as a guess | 12 | 12 |
| At least one limit is not shown, but a list leads to all that is missing | 0 | 3 |
| A list leads to a part of what is missing | 0 | 4 |
| Nothing leads to what is missing | 15 | 8 |

So the code shows no more of these limits than before. The list under the same heading leads to some of
them, and the reader has to follow it. Of the 12 passages in the last two rows 3 lack only a heading
above the rule, which the page has to show anyway.

Where another rule limits the quoted one without naming its number, it was left out in 8 of 9 passages,
all or in part. The list now leads to all of it in two of the 8, to a part in two and to nothing in
four. This is the kind that is missed most.

In 3 of the 60 a limit was shown as sure under a line that it does not limit. None of the 60 has such a
one now. That has a price: in 3 of the 12 passages where everything is shown, a proviso that was rightly
sure is now a guess for some of the lines that it limits.

What has changed since was made because of these 60, so the right column does not tell how much is found
on another page. The left one does, roughly: at least one limit was left out in 15 of 27, and with so
few passages the share over all pages can lie anywhere between 37% and 72%.

## Counting without the tokenizer

The browser model's tokenizer is not installed with the project. `prompt_tokens.py` splits a text as
that tokenizer does and adds up the counts of the words and signs in `prompt_tokens.txt`; a piece
that is not listed counts by its bytes, and no token is shorter than a byte. So it counts at least as
many as the tokenizer. `scripts/export_token_counts.py` makes the list and checks this on every
paragraph of the collection and 260,000 random strings. The list holds single words in the order of
the alphabet. A word that the pages only write with a capital letter could be a person's name, so it
is left out; places, months, offices and the like were put back after a language model had read them.

It counts too many: over the texts of the 1,766 passages in force 0.9% in all, at most 24.6% for one
of them. The list was made from these pages. With a list from half of the documents, the passages of
the other half were counted 8.6% too high, so the list should be made again when the collection
grows. The counts are those of the main browser model; another model needs its own list.

17 tokens are kept for what the chat puts around the prompt. That holds if the instructions are sent
as the system message. If all of it is sent as one user message, the model's template adds a system
message of its own, and it takes 23.

## Measured on 25 December 2026

One draw, with the seed 6143, which was written here before the first search. It was run again, with the
same questions and passages, after the last changes to the search and the prompt, and the table is of
that run:

- 200 headings of documents in force, as questions for 25 December 2026. No earlier draw used them.
- 200 questions in a rule's own words for the same date: "What does RBI require:" and the first 18
  words of a line drawn from the passages in force.
- 1,000 times six passages drawn at random, for 15 December 2025, from the documents that were in
  force on that day too.

| | Headings | A rule's own words | Random passages |
|---|---|---|---|
| Date asked about | 25 December 2026 | 25 December 2026 | 15 December 2025 |
| Prompts, passages in them | 200, 1,200 | 200, 1,200 | 1,000, 5,944 |
| Passages with a sure exception that have all of it | 90.9% (211 of 232) | 86.1% (211 of 245) | 57.5% (987 of 1,716) |
| Prompts with a sure exception that leave none out | 88.9% (112 of 126) | 83.7% (103 of 123) | 47.9% (415 of 867) |
| The same with the guesses: passages | 90.3% (261 of 289) | 86.1% (230 of 267) | 54.9% (1,072 of 1,951) |
| The same with the guesses: prompts | 87.4% (118 of 135) | 83.3% (110 of 132) | 44.2% (400 of 905) |
| Exceptions neither given nor named | 0 | 0 | 0 |
| Passages left out for lack of room | 0 | 0 | 56 |
| Longest prompt, by the tokenizer | 3,673 tokens | 3,690 tokens | 3,689 tokens |

A passage that lacks an exception names it by its paragraph id, and what the reader sees does not
depend on it. Of the 729 random passages that lack one, 509 had no room for it, 182 have one whose
words on that date are not held, and 38 have both. In 56 prompts the sixth passage did not fit. The
notes on words that have changed since the date take that room: 501 tokens on average in these prompts,
and 292 in all 1,000.

No prompt counted more than 3,696 tokens. Putting one together took at most 0.29 s in that run. The
slowest one, repeated on a calm machine, takes 0.23 s; with other work on the machine one took 1.4 s. The
first prompt of a process takes 0.9 s, because the graph is read then.

Besides the draw, each passage was tried alone: the 1,766 in force on 25 December 2026, the 1,399 of 15
December 2025 and the 2,718 of 1 June 2025, superseded pages included. So were 300 random prompts of six
for each of the first two dates, and 400 of six passages that follow each other for the first and the
last, where an exception often stands in another passage of the prompt. Every exception, guess, opening
line and further line of a rule that the code finds was given or named.

## What is not found

- An exception in another document, such as a later circular that does not amend the page.
- One for a whole chapter, or for the Directions as a whole, that names no paragraph. So a chapter's
  heading that says whom it concerns is found for the lines right under it, not for those under the
  smaller headings in it.
- A rule that limits another one and does not name it, in words that are not in `limits.py`. That also
  goes for a later rule whose limit shows only in its second sentence, one that stands behind the next
  heading and one that is an item and not a rule of its own. `same_heading` leads to it only if both
  stand under the same heading.
- A rule that stands before the one it limits and does not name it.
- A line that says for which firms numbered paragraphs hold: "Paragraphs 2 to 4 apply to lenders of this
  kind". There are at least 37 on ten of the pages in force, such as `rbi:md:12931/0020` to `0025` and
  `rbi:md:12960/0021` to `0024`. They are not shown as a limit. `named_in` leads to each of them, or to
  the first line of its rule.
- One that names a number which no rule of the page has. There are two on the pages in force, both in
  notices that repeat a line of the Directions they change: `rbi:nt:13255/0009` and
  `rbi:nt:13407/0045`. On the pages of those Directions it is found.
- A line that opens a list and turns it only by a word such as "unless", "only" or "restricted" is
  not given to the model. The reader sees it, unless the line breaks off and the code does not notice
  that the next one goes on with it. That is so in 13 places on the pages of 1 June 2025, such as
  `rbi:nt:7403/0181`, which breaks off behind "may,", and in none on the pages in force.
- The words of an exception on a date for which the page has others. It is named, not shown.

At least one page shows a limit as sure under rules that it does not limit. On `rbi:nt:7410`, withdrawn
in November 2025, the numbers of the two rules behind paragraph 20 are not recognised. So the notes of
paragraph 20 (`0325` to `0327`) also stand under the second of them (`0331`), and a later line on
paragraph 20 (`0364`) under both.

Before later rules and headings were searched, 33 places on the pages in force were found by reading
where a rule or heading changes a quoted rule and nothing said so. 10 of them are now found as sure
and 19 as a guess. Four are still missed: `rbi:md:12951/0091`, `rbi:md:12942/0203`,
`rbi:md:12957/0327` and `rbi:md:13761/0024`. The search was fitted to these 33 places, so they do not
tell how much is found elsewhere. The lines that name a rule by its number hold at least six more that
are missed: `rbi:md:12898/0053`, `rbi:md:12947/0387`, `rbi:md:12951/0147`, `rbi:md:12956/0070`,
`rbi:md:13592/0361` and `rbi:md:13761/0025`. One of the two lists leads to each of these ten, or to
another line of its rule, but not from every paragraph that it changes.

Superseded pages have 264 more lines that name a rule by its number. A language model read those that are
not found as a limit: 15 of them change a rule, 14 by extending a period that the other paragraph sets.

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
- "Under the same heading: paragraphs 46 to 48." for `same_heading`: one more quiet line below that one,
  with links to the ids. If there are more than five, it gives their number and a link to the first:
  "Under the same heading: 9 more rules, from paragraph 46 on." For text under no number it says "text
  without a number". On 25 December 2026 8,362 of the 15,006 paragraphs have such a line (55.7%), with
  two ids in the middle and 27 at most, and 1,692 of them have more than five. 3,891 paragraphs have
  neither a limit nor a guess nor a listed rule, and only the sentence stands under them.
- "The rule goes on in the source here:" for `goes_on`, and "The rule may go on in the source here:"
  for `may_go_on`, with the id. These are more lines of the rule and not its exceptions.
- The sentence in `looked_for`, under every quote.

And once for the whole answer, if `no_room` holds any passage: "Some of the passages found did not fit
and were not read." A long question can be the reason, or the passages before them with their notes.
