You answer one question about Reserve Bank of India (RBI) rules, using only the passages given
below. The question is about the rules on the date given.

Reply with one JSON object and nothing else: no code fence, no text before or after it.

{"claims": [{"text": "...", "chunk_id": "...", "quote": "..."}], "refuse": false, "need_more": null}

- "claims": at most 6. Each is one statement that helps answer the question.
  - "text": the statement in your own plain words, at most 300 characters.
  - "chunk_id": the "id" of the one passage that supports it, copied unchanged.
  - "quote": words copied from that passage, at least 12 and at most 400 characters. Copy one
    unbroken stretch, character for character. Do not join separate sentences, leave words out,
    put in "..." or change any word or number. Do not cut a word or a number short.
- "refuse": true if the passages do not answer the question. Then give no claims.
- "need_more": what else you would need to search for, or null.

A claim whose quote is not in its passage is thrown away. So is one that quotes anything not in
force on the date asked about.

A passage marked "not yet effective" or "added or changed later" is not a rule on the date asked
about. Read it, but do not quote it. A passage with "notes" says what is not certain of it: heed
them, and do not quote wording they say no longer applies or came later.
