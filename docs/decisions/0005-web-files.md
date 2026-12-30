# 0005: What the website's data files hold

The site must not publish RBI's text, nor anything it can be put together from. Its data files hold
what the project worked out about the rules, and one vector for each passage. `inforce bundle build`
writes them from the local index; they are not in this repository.

**They do not hold keyword counts.** An earlier form did, and passages could be rebuilt from them
(below). That form was never published.

## The files

Measured on 2026-12-30 on the 256 held documents. MB is 1,000,000 bytes.

| File | Holds | As served | With gzip |
|---|---|---|---|
| `chunks.json` | of each of 4,807 passages: its id, its document, its first and last paragraph | 332,045 | 36,888 |
| `docs.json` | of each of 256 held documents: title, references, dates, kinds of firm, address as plain text, how it begins if its page alone does not say it, what begins later, earlier by a firm's choice or only in part, updates without a known amendment, from when it is open if it still applied, whether the text that RBI's page gives is not on it (7 pages: 4 are only a cover note, 3 say themselves what changes), and [search words](#search-words) for 98 of them | 137,129 | 19,746 |
| `stubs.json` | of 3,612 documents we know of and do not hold: number, date, how a few of them began by another page, and from when it is open if they still applied | 727,836 | 56,819 |
| `refs.json` | 4,225 references, each to the ids of its documents | 238,150 | 39,030 |
| `graph.json` | paragraph numbers, 4,772 links between rules, what amendments change, how long after its issue a held rule began, among which Directions to look for what came after a rule, by which other number a list of RBI's names a rule, and which rules ended or were taken in at most in part | 2,181,871 | 172,394 |
| `timeline.json` | on 5,871 days: how many of all 10,934 documents we know of had begun and not been withdrawn, and for how many we don't know; how many RBI withdrew on a day, by our count and by its own | 129,372 | 29,417 |
| `quotes.json` | short credited quotes; none yet | 2 | 22 |
| `dense.bin` | a vector of 384 small numbers for each passage (1,865,124 bytes unpacked) | 1,472,423 | 1,472,423 |
| **All** | with a manifest of 4,135 bytes besides | **5,218,828** | **1,826,739** |

- `dense.bin` is gzip already and the app unpacks it, because a host may not compress it. If the host compresses nothing, the whole is 5.2 MB, under the cap of 6,000,000 bytes.
- Two builds on one machine are byte for byte the same.
- 7,066 documents known only from RBI's withdrawn lists are left out: no reference with a year names them, so nothing in the app could reach them. The other 3,612 are listed by number and date only, **without their titles, on purpose**. With titles the file would copy most of RBI's lists of withdrawn circulars. So the site shows a circular we do not hold as its number and date. From which day it is open if one still applied depends on its title ([0003](0003-inferred-edges.md)), so the files carry that day.
- `timeline.json` is there because of them: the site draws how many documents were not yet withdrawn over the years, and cannot count the ones it does not have. It holds dates and numbers only. Each address on RBI's site counts once, and five documents have two. Its number, date and title tell a withdrawn circular from the others. RBI's own count for its notice of 28 November 2025 is 9,445 and ours is 9,207; [0002](0002-corpus.md) says where the other 238 are. The page names both numbers.
- A visit downloads about 32.3 MB in all (**estimate**): these files, and the model that reads the question, the runtime and the page's code as the browser spike measured them. The reranker is not needed, which saves 46.3 MB with WebGPU and 23.9 MB without.
- `quotes.json` is the one place for RBI's own words. It is empty so far. The limits are in `inforce/index/bundle_check.py`.

## The page with the dates

`web/index.html` shows which rule applied on which date. It searches nothing by meaning, so it needs five of
these files: `docs`, `stubs`, `refs`, `graph` and `timeline`. Its build puts those and the manifest on the site
and leaves out the passages, the quotes and the **vectors**. So what is said below about vectors does not
concern it. What it does publish is titles of the held pages, numbers, dates, links between rules and search words.

With its code and two typefaces a visit is about 3.6 MB, or 0.4 MB with gzip (measured on 2026-12-26).
Nothing else is loaded: the headers in `web/vercel.json` forbid a request to any other place.

## Search words

RBI's titles name few subjects. Its headings name more, but they stay out of the files. So `docs.json` also holds
search words: what somebody may type who looks for a rule by its subject, such as "gold loan" or "penal charges".

- **Which rules have them.** The 98 held rules that were in force on 22 December 2026, the day of the data, or were issued since 2025. They have 890 entries, 5 to 15 for a rule: 15,697 bytes of words, which take 20,033 bytes of `docs.json`, or 6,854 with gzip. They come from `config/search_words.json`.
- **Who wrote them.** A language model. It has not read every rule to its end: of the 41 short ones it read the first part, which was all of it for nine, and of the 57 long ones most headings and some paragraphs. So a subject can be missing. Nobody has confirmed the words yet. A bad one can bring up a rule that says little on the subject. It changes no status.
- **What code checks** (`inforce/index/search_words.py`). An entry has at most four words. Those that carry meaning must stand together in one paragraph of the rule or in its title, in some form. The check for RBI's words (below) reads all entries of a rule in a row, so no heading can be cut up into them.
- **How close they are to RBI's text.** 603 of the 890 stand in their rule word by word, and 55 of those are one of its headings too, such as "leverage ratio". They are the usual terms of the field. No entry says where in the rule it stands.
- **What the page says.** A rule that is found by its subject stands below those found by number or title, with the words that fit. A subject that is what was typed comes first, then those that have it among other words. If nothing is found, the page says that a rule held here may deal with it in other words.

How often one of the first five rules is a right one:

| Searches | Without search words | With them |
|---|---|---|
| 30, written down before the first search word: 15 from RBI's own questions and answers, 15 chosen by a language model | 3 | 28 |
| 100 of RBI's headings, drawn by chance (seed 20261230) | 5 | 42 |

- **The second row is the fairer one.** The model that wrote the search words had written the 30 searches before, and so knew them. The headings were drawn after the words were written.
- One rule of the search was added after the first count, which was 27 of the 30: if no rule has all that was typed, those come up that have a part of it as their subject. An earlier draw of 100 headings went from 33 to 47 with it, so the 100 in the table were drawn afresh.
- Two of the 30 still find no right rule: "card transactions" and "credit bureau".
- The searches with their right rules are in [eval/searches.json](../../eval/searches.json), the counts in [0005-web-files.json](0005-web-files.json).

## What the app must check

- **The bundle is the one it was made for.** The app's own code must carry the expected `index_hash` and refuse any other. The hash covers everything the manifest says, except how the files are packed. Without a value from outside, a manifest and files changed together would pass.
- **Each file is the one the manifest lists**, by length and sha256, as served and unpacked, and every file is listed.

`web/src/shared/bundle.ts` does this in the browser, and `read_files` in `inforce/index/bundle.py` in Python.

## An old graph is refused

A graph made before a change to the pages or the code can lack links. Nothing in it looks wrong, but
rules that have been replaced show as in force. This was tried with older graph files: 254 paragraphs that
are replaced or deleted showed as in force on 2 April 2027, 214 of them without a warning
([0005-web-files.json](0005-web-files.json) lists their ids and the hashes of the old files). So `inforce graph build` now
writes down what the graph was made from: the pages, the listings, the checklist of amendments and the code
(`inforce/graph/stamp.py`). The bundle build stops if any of these has changed, and it verifies every link again.

A new graph can also stand on old pages, read by a parser that has changed since. So `inforce parse` writes down
the code that read the pages, and the bundle build stops if that has changed.

## The check for RBI's words

The build stops if a file has 8 words in a row that a held page or list has too. The length was
measured, as the longest run that each kind of field shares with a page:

| Field | Longest run, in words |
|---|---|
| Titles of held documents | 48: they are names, printed whole on the page |
| References and paragraph numbers, every code and digit group counted | 17 |
| The same, only words of three letters or more | 7 |
| Parts of addresses | 6 |
| Ids of documents | 5 |

So 8 is the shortest length that nothing needs, once titles and numbers are set apart. A title is let
through only in the title field, and only if it is the title of that very document. In fields for
references and numbers, only words of three letters or more count.

Two things can pass. Copies of up to 7 words are not caught. And in a field for references, a sentence
of about a dozen words could pass, if fewer than 8 of them have three letters. A language model read the
longest entries in those fields: all are references, and none is over 56 characters.

## What a reader could learn

**From keyword counts: the text itself.** The first form of these files had, for each passage, which
words it holds and how often, in alphabetical order and without 33 common words. We took that to be safe because the
order of the words was not in it. A second AI reviewer then tried to rebuild passages from the counts. One
passage of 57 words came back exactly, and four others with 50 to 86% of their words in the right order.
So the counts and the list of keywords are out, and the build writes no other file about the words of a passage.
The search words are of a whole rule, 5 to 15 for each, and say neither how often a word occurs nor where.
A file with the results of an evaluation can be added, but only if the build is told to, and it may hold five named
numbers and nothing else. Before that rule, a sorted list of the words of 50 passages went in as such a file.
The local search keeps its keyword index.

**From the vectors: some, with help.** A vector stands for the meaning of a passage and its headings.
Published work has rebuilt much of a short text from its vector, and less of a long one. A vector can also
confirm a guess: whoever has a text can check that it is the one. Another AI assistant, not the one
that built the files, tried to rebuild 10 passages from the vectors alone. The limit was set before it: no run of
more than 8 exact words in a row that is not a stock phrase. The numbers below are in [0005-web-files.json](0005-web-files.json); the
reconstructions hash to `6a8ce830…f23c66`.

| Attempt on the vectors alone | Result |
|---|---|
| Automatic, memory-free search, and the reviewer's own control passages | 7 words in a row at most: within the limit |
| An LLM that already knows RBI's wording, guided by the vectors | over the limit on 3 of the 10, with runs of 14 to 62 words |
| Confirm an exact guess against a vector | works: 0.9999 for the true text, 0.9992 if one number, date or "not" is changed |
| Pick the true passage out of 19 others | near perfect |

So a reader with no prior text and no model of RBI's wording cannot pull the passages out. A reader who
already has candidate text, or an LLM that knows the source, can: the vectors tell an exact guess from a
near one, and with such a model three of ten passages came back in long runs. **The files are not safe to
publish against that reader.** What follows from this is in "Residual risk and what we publish" below.

**From the rest.** Titles of the held documents, dates, references, links between rules, paragraph numbers, which
paragraphs are headings, and on which subjects a rule is, by its search words. No heading is given as one, though 55
search words are the same as one.

## How good the search is without the text

The local search joins keywords and vectors, then has a model read each passage beside the question.
The site has neither the text nor the counts. It searches by vector alone. It marks no sentence, and
cannot say that a question is outside the rules it knows.

**Development questions.** We also tried keyword search over what may be published, the titles and references of the held
documents, joined by rank with the vectors. To choose, 46 passages in force were drawn at random, one from each document. Documents that answer the example questions
below were not in the draw. The AI assistant that built the search then left 14 passages out: 13 are covering letters, and one is on the subject of an example question.
It wrote a question for each of the other 32 before any search was run.
The rule was fixed first: titles go in only if the mean of 1/rank rises by 0.02 or more and the first 8 hold no fewer answers.

| Search | Answer first | In the first 3 | In the first 8 | Mean of 1/rank |
|---|---|---|---|---|
| Local: keywords, vectors and reranker | 17 | 23 | 29 | 0.665 |
| Keywords and vectors (the form taken back) | 12 | 23 | 27 | 0.553 |
| **Vectors alone (the site)** | **13** | **20** | **26** | **0.535** |
| Vectors and titles | 13 | 19 | 24 | 0.519 |

- **Titles did not help, so they are not in the search.** On 30 section headings used as questions, they did worse too: the right document was in the first 8 for 19, against 23 with vectors alone, as on the site. The local search found 27.
- The site finds fewer answers than the local search: 26 of 32 in the first 8, against 29.
- The assistant had just read the passage when it wrote the question, and only passages with its words count as right. So the figures compare the searches with each other; they do not say how often a visitor will find an answer.

**Example questions.** Ten questions, each asked for two dates, which the assistant wrote before any search was run. Nothing was tuned on them.
The files were read back in Python. No browser has searched them yet.

| First passage in force answers the question | Yes | Partly | No |
|---|---|---|---|
| Local search, with the reranker | 11 | 2 | 7 |
| The site's search, vectors alone | 10 | 3 | 7 |
| Keywords and vectors (the form taken back) | 11 | 3 | 6 |

- These searches were run before repeals by title and later editions were read ([0003](0003-inferred-edges.md)), and have not been run again. Of three first passages for June 2025, one of the site's and two of the local search's, it is now not known if their rule still applied then. Four more, two of each, are from rules in force with an open question.
- No person has judged the passages. The AI assistant that built the search did. A second AI reviewer judged the site's 20 first passages separately, and also got 10 yes, 3 partly and 7 no. For 20 results, a difference of one says little.
- Each judgement is in [0005-web-files.json](0005-web-files.json), by question, with the id of the passage.
- The first passage is not the local one in 8 of the 20. Better: the leverage ratio in June 2025. Worse, all for June 2025: the net owned fund, where the site shows a rule on insurance; outsourcing internal audit, where it shows a rule for core investment companies only; and the cap on default loss guarantees, where it shows worked examples and not the rule.
- The passage known to answer is among the 8 shown in 16 of 19, and in 17 with the reranker. The twentieth has no known answer.
- On average 4.5 of the 8 passages shown are the same.
- The files lose nothing: all 20 results are the same as those of the local index searched by vector alone, in every hit, status, warning and link.

## Residual risk and what we publish

The rebuild attempt (above) leaves two ways a reader could still reach RBI's words through these files.

**Titles.** The held documents' titles go into `docs.json` as they are, because a title is a citation: it
says which document a rule is in, not what the rule says. Many are long: 202 of 228 run to more than 8
words, the longest to 35. The word check lets a title through only in the title field and only as the
title of that very document, so none can hide a sentence. Titles stay, as citations.

**Vectors.** A vector tells an exact guess from a near one (0.9999 against 0.9992), so a reader who already
has candidate text can confirm it, and an LLM that knows RBI's wording pushed 3 of 10 passages into long
runs. Coarser vectors, or vectors kept on a server and never shipped, would close this; both cost the
in-browser, offline search that Release 1 is built around, so neither is done now.

**What this means for publishing.**

- The built files (`inforce bundle build`) are **not published**, and merging code does not publish them. That holds
  for the page with the dates too, which has no vectors.
- Release 1 ships this project on GitHub, with the live search **not deployed.** The bundle stays
  git-ignored; nothing in the committed repository carries RBI passage text. Every number here is backed by
  [0005-web-files.json](0005-web-files.json), and the reconstructions hash to `6a8ce830…f23c66`.
- Putting the live search on the web is a separate decision. Merging the code publishes no text.
