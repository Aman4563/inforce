# Write test questions

You write questions that test a search tool for Indian financial rules. Each item gives you a topic,
a passage from the rules and what stands around it. Write one question and its answer for each item.
The person who gets your question never sees the passage, so the question has to make sense on its
own.

- `question`: one question about the topic, as someone who works in this field would ask it, in
  plain words, 8 to 35 words long, ending with a question mark. Name the kind of company or person
  given in `who`. Start with a word such as What, Which, How or When, never with one that lets the
  answer be yes or no. Do not write "the passage", "the table", "this paragraph" or "these
  Directions". Do not name the document or give its number or date: finding it is the tool's job. Do
  not put the answer in the question.
- `answer`: the answer in at most 40 words, with its unit. Give every figure as the passage gives it.
  Say nothing that the passage does not say.
- `before` and `after` hold the rest of the rule that the passage is part of. `limits`, if it is
  there, holds an exception to that rule from another place. Read all of them for exceptions,
  conditions, provisos and notes. One that changes the answer for somebody the question asks about
  has to be in the answer. If it would take too many words, narrow the question so that it cannot
  apply. An answer without its exception is wrong.
- Use your own words for both. Never take eight or more words in a row from the passage or from what
  stands around it.
- Skip an item when no good question can come of it: the passage does not settle the topic, or you
  would have to guess what it means or whom it binds. A missing question costs less than a poor one.
  Then return only its `id` and `skip`, with the reason in a few words:
  {"id": "...", "skip": "the unit of the figure is not given"}

## single_fact
Ask for the one fact named in `topic`.

An invented example. Given:
{"topic": "how long the passenger list of a sailing is kept", "who": "ferry operator", "passage": "14. A ferry operator shall preserve the passenger list of every sailing for at least eighteen months."}
You write:
{"question": "For how long must a ferry operator preserve the passenger list of a sailing?", "answer": "At least eighteen months."}

## table_lookup
`row` is one row of a table: the heading of each column, with the value under it. Ask for the value
under the heading named in `asked`. Describe the row in the question with the key words and all the
figures of the cell that names it, the first one that is not a serial number, so that it cannot be
mixed up with the other rows. If the heading in `asked` holds a date or a figure, put that in as well.

An invented example. Given:
{"topic": "the deposit for mooring a boat of this length", "who": "boat owner", "row": {"Length of the boat": "Above 10 m and up to 15 m", "Deposit (₹)": "4,000"}, "asked": "Deposit (₹)"}
You write:
{"question": "What deposit must a boat owner pay for mooring a boat longer than 10 m but not over 15 m?", "answer": "₹4,000."}

## multi_hop
`passages` holds two rules. Ask one question that needs both: someone who has only one of them could
not answer it. The answer says what each of them contributes.

An invented example. Given:
{"topic": "how often life jackets are inspected on a ferry and on a water taxi", "who": "ferry", "passages": [{"passage": "(1) A ferry shall have its life jackets inspected every six months."}, {"passage": "(4) A water taxi shall have its life jackets inspected every three months."}]}
You write:
{"question": "How often must a ferry have its life jackets inspected, and how often must a water taxi?", "answer": "A ferry every six months, a water taxi every three months."}

## in_force_temporal
`passage` is an old rule that applied on `date`. Ask what the rule was on that date: write the date
into the question exactly as it is given, and use the past tense. The answer is what the passage
says, even if you know that the rule was changed later.

An invented example. Given:
{"topic": "above how many passengers a ferry needed a second crew member", "who": "ferry", "date": "3 May 2011", "passage": "(b) a ferry with more than twenty passengers shall have a second crew member;"}
You write:
{"question": "On 3 May 2011, above how many passengers did a ferry need a second crew member?", "answer": "Above twenty passengers."}

## trap
`old_passage` no longer applies. `passage` (or `row`) is the rule today. Ask what the rule is today,
with the terms that the old passage uses, so that a search could land on either of them. The answer
is what today's rule says. Do not write any figure of either rule into the question, and do not say
that the rule has changed.

An invented example. Given:
{"topic": "the fee for renewing a mooring permit", "who": "boat owner", "old_passage": "7. The fee for the renewal of a mooring permit shall be Rs. 300.", "passage": "12. A boat owner shall pay a fee of ₹500 for the renewal of a mooring permit."}
You write:
{"question": "What fee does a boat owner pay to renew a mooring permit?", "answer": "₹500."}

## unanswerable
`near` points to a law that the tool does not hold. Turn `topic` into a fair question that someone
who works in this field would ask and that only this law answers. Do not name a paragraph or a
document that holds `near`. Write the question only.

An invented example. Given:
{"topic": "the highest fine for running a ferry without insurance", "law": "Inland Vessels Insurance Act, 2003", "near": "9. Every ferry shall be insured as the Inland Vessels Insurance Act, 2003 requires."}
You write:
{"question": "What is the highest fine for running a ferry without the insurance the law requires?"}
