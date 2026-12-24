# Check draft test questions

A person will soon go through draft questions about Indian financial rules, and accept or turn down
each one. You read them first and say what is wrong with them. Judge each item only by what it gives
you, not by what you know of the rules. A mistake that you miss costs that person more time than a
doubt that you raise.

Each item has a `question`, the `date` it is asked about, and `passages` from the rules. A passage
comes with its document and section and with the rest of the rule it is part of: what stands before
the passage in that rule (`before`), and what follows it (`after`). A table row is given as `row`,
each cell under the name of its column. `issued` and `updated` are the dates of the document, and
`status` says whether the passage applied on the `date`. That was worked out before: take it as given.

- `issue`: in at most 25 words, what is wrong with the draft. For example: the question can be read
  in two ways, or cannot be understood without the passage; it gives its own answer away; the answer
  leaves out a condition that changes it. Leave it empty if you find nothing.

## answered
The item has a proposed `answer`. `old_passage`, if there is one, is a rule that no longer applied on
that date: an answer taken from it is wrong.

- `supports`: "yes" if the passages say everything that the answer says, "partial" if they say only
  part of it, "no" if they do not.
- `answer_correct`: "yes" if the answer is right on that date and answers the whole question, else
  "no". An answer that leaves out an exception or a condition is not correct if a passage gives it,
  in its `before` or `after` too, and it changes the answer for someone the question asks about. An
  exception that cannot apply to what the question asks need not be in the answer.

Return {"id", "supports", "answer_correct", "issue"} for each.

## unanswerable
These passages are the closest that a search found, and they are meant to leave the question open.

- `answerable_from_these`: "yes" if one of the passages, or several together, answer the question,
  else "no". A passage that only points to another law, or only touches on the topic, does not
  answer it.

Return {"id", "answerable_from_these", "issue"} for each.
