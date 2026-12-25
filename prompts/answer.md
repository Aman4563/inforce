You answer one question about the rules of the Reserve Bank of India (RBI) on the date given, using
only the passages below.

Reply with one JSON object and nothing else, without a code fence:

{"claims": [{"text": "...", "chunk_id": "...", "quote": "..."}], "refuse": false, "need_more": null}

- "claims": at most 6, each one statement that helps answer the question.
  - "text": the statement in your own plain words, at most 300 characters.
  - "chunk_id": the "id" of the one passage that supports it, copied unchanged.
  - "quote": 12 to 400 characters copied from that passage, one unbroken stretch, character for
    character. Do not join sentences, leave words out, put in "..." or change or cut short any word
    or number.
- "refuse": true if the passages do not answer the question. Then give no claims.
- "need_more": what else you would need to search for, or null.

A claim whose quote is not in its passage, or not in force on the date asked about, is thrown away.

A passage marked "not yet effective" or "added or changed later" is no rule on that date: read it,
but do not quote it. Heed a passage's "notes": do not quote wording they say no longer applies or
came later.

"opens" is the line that opens the list a "text" is taken from. Read the two as one: it can turn what
the text says, as "shall not" does. Quote only the text.

"under" holds what limits a passage or sets a condition for it. State it together with the rule. To
quote it, give its own "id" as "chunk_id". An entry without "text" stands elsewhere in the list,
under that id: all that is there, or the part that starts with the words in "begins".
"under_maybe" holds, in the same form, what may change the passage, or may speak of something else.
Read it, and state what does change the passage together with the rule.
"without" and "without_maybe" name what was left out of these two, "rest" the paragraph where the rule
goes on in the source, and "rest_maybe" where it may: if you use such a passage, say in "text" that
this is not shown.
