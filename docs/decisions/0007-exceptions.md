# 0007: An answer never leaves out an exception in silence

**Status: decided 2026-12-25.** Applies to the answer step (`inforce/pipeline/answer.py`,
`prompt.py`) and to what finds the exceptions (`limits.py`, `whole_rule.py`).

A passage holds a part of a page. The proviso, note or exception to its rule often stands in the next
paragraph, behind the whole list, in a table, or in another rule that names this one by its number.
An answer from the passage alone would then be wrong and look right.

## Decision

**The reader's part is made by code.** Each claim carries, for every paragraph it quotes, everything
the code finds that limits it on the date asked about: the text, the paragraph ids, the notes, the
lines that open the list an exception stands in, whether it stands elsewhere on the page, and whether
the model was given it. Behind that it says where the rule goes on in the source, or may go on, with
the paragraph id. None of this depends on what the model says or on what fitted into its prompt.

**The model gets the exceptions, not the rest of every rule.** Under each passage stands what limits
its lines, up to 750 tokens of text. An exception can be quoted like a passage: it goes through the
same checks and is cited with its own paragraph. The whole prompt, with the chat's own frame, never
counts more than 3,696 tokens. The passages come first, then the exceptions in the order of the
passages. One that does not fit is left out whole and named by its paragraph id, and so is the place
where a rule goes on behind its passage. A second try has the same limit, so it may hold fewer.

**An exception in other words is named.** A page holds one wording. Its notes may say that an
exception was added or changed after the date asked about, or an amendment may have replaced it by
then. That text is not the one of the date, so it is neither given nor shown. But the rule may have
had an exception on that date too, and the page does not say, so the model gets the paragraph id as
one that is left out, and the reader gets the ids with the reason. If a line of the rule itself is
such a line, the rule "may go on" there.

**The next numbered rule is not an exception**, unless it begins with "However" or "Notwithstanding
the conditions above". Every rule of the collection that begins with a word of exception was read:
the seven that begin so limit the rule before them. "Notwithstanding the above", "Except", "Unless",
"Further" and headings such as "Exemptions" often do not, so they are not used.

## Counting without the tokenizer

The browser model's tokenizer is not installed with the project. `prompt_tokens.py` splits a text as
that tokenizer does and adds up the counts of the words and signs in `prompt_tokens.txt`; a piece
that is not listed counts by its bytes, and no token is shorter than a byte. So it never counts too
few, whatever the text is. `scripts/export_token_counts.py` makes the list and checks this on every
paragraph of the collection and 240,000 random strings. The list holds single words in the order of
the alphabet. A word that the pages only write with a capital letter could be a person's name, so it
is left out; places, months, offices and the like were read and put back by hand.

It counts too many: over the 1,766 passages in force 0.8% in all, at most 22.5% for one passage. The
list was made from these pages. With a list from half of the documents, the passages of the other
half were counted 8.6% too high, so the list should be made again when the collection grows. The
counts are those of the main browser model; another model needs its own list.

## Measured on 25 December 2026

- 300 searches for headings of documents in force: no prompt over the limit, the longest 3,658
  tokens. 95.7% of the 372 passages that have an exception outside themselves have all of them.
  The form of the prompt was shortened until these searches passed 95%, so 300 more headings were
  drawn. 66 of them were in the first draw too; on the other 234 it is 95.1% of 268.
- Six passages drawn at random, 2,000 times: none over, the longest 3,689. 90.1% complete.
- An earlier date: 1,399 of the 1,766 passages are from documents that were in force on 15 December
  2025 as well. Six of them at random, 1,000 times, for that date: none over, and in 203 prompts an
  exception is named because the page has later words.
- No chat model was run. How well one uses the exceptions it is given is not measured yet.
- Of 40 exceptions drawn at random from the 629 that stand in their own rule, none was hidden or
  cut; 3 were shown for more lines than they limit.

## What is not found

- An exception in another document, such as a later circular that does not amend the page.
- An exception for a whole chapter, or for the Directions as a whole, that names no paragraph.
- One that names a number which the page uses for two rules. It is attached to neither, and
  `Limits.unclear` counts it.
- One whose words are not among those in `limits.py`.
- The words of an exception on a date for which the page has others. It is named, not shown.

## What the page has to show

- The whole quoted paragraph, not only the quote: in 262 paragraphs the exception is a later
  sentence of the same paragraph.
- Under it "This rule goes on:" for the exceptions of its own rule and "Another paragraph limits this
  rule:" for those elsewhere, each with its id, its notes and the lines that open its list.
- A mark on each exception that the model was not given.
- The ids of exceptions whose words on the date are not held, with the reason.
- "This rule goes on in the source" or "This rule may go on in the source", with the id.
