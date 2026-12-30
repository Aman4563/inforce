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

A claim whose quote is not in its passage is thrown away.

"opens" is the line that opens the list a "text" is taken from. Read the two as one: it can turn what
the text says, as "shall not" does. Quote only the text.

"title" and "issued" are the title of the document that a passage is from and the day it was issued. A
later document can have replaced an earlier one. Use them to tell which rule applied on the date asked
about. If you state one that did not apply then, write in "text" that it did not apply on that date.
