# 0005: What the website's data files hold

The site must not publish RBI's text. Its data files hold what the project worked out about the
rules, how often each keyword is in each passage, and a vector for each passage. `inforce bundle
build` writes them from the local index; they are not in this repository.

## The files

Measured on 2026-12-23 on the 256 held documents. MB is 1,000,000 bytes.

| File | Holds | As served | With gzip |
|---|---|---|---|
| `chunks.json` | of each of 4,807 passages: its id, its document, its first and last paragraph | 332,045 | 36,888 |
| `docs.json` | of each of 256 held documents: title, references, dates, kinds of firm, address as plain text | 111,638 | 11,665 |
| `stubs.json` | of 3,549 documents we know of and do not hold: reference and date | 632,341 | 52,690 |
| `refs.json` | 4,226 references, each to the ids of its documents | 238,201 | 38,795 |
| `graph.json` | paragraph numbers, 4,508 links between rules, and what amendments change | 1,954,431 | 144,244 |
| `quotes.json` | short credited quotes; none yet | 2 | 22 |
| `bm25.bin` | how often each keyword is in each passage (1,684,034 bytes unpacked) | 475,498 | 475,498 |
| `bm25-vocab.json` | the 10,466 keywords and their weights | 205,163 | 48,808 |
| `dense.bin` | a vector of 384 small numbers for each passage (1,865,124 bytes unpacked) | 1,472,437 | 1,472,437 |
| **All** | with a manifest of 4,502 bytes besides | **5,421,756** | **2,281,047** |

- The `.bin` files are gzip already and the app unpacks them, because a host may not compress them. If the host compresses nothing, the whole is 5.4 MB, still under the cap of 6,000,000 bytes.
- The manifest has a hash of each file as served and of what it unpacks to. Two builds on one machine are byte for byte the same.
- 6,323 documents known only from RBI's withdrawn lists are left out: no reference with a year names them, so nothing in the app could reach them. The other 3,549 are listed by reference and date, without their titles. With titles the file would have been most of RBI's lists of withdrawn circulars.
- A visit downloads about 32.7 MB in all (**estimate**): these files, and the model that reads the question, the runtime and the page's code as the browser spike measured them. The reranker is not needed, which saves 46.3 MB with WebGPU and 23.9 MB without.
- `quotes.json` is the one place for RBI's own words. It is empty so far. The limits are in `inforce/index/bundle_check.py`.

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
| Keywords, in alphabetical order | 5 (section numbers, "901 902 903 904 905") |

So 8 is the shortest length that nothing needs, once titles and numbers are set apart. A title is let
through only in the title field, and only if it is the title of that very document. In fields for
references and numbers, only words of three letters or more count.

Two things can pass. Copies of up to 7 words are not caught. And in a field for references, a sentence
of about a dozen words could pass, if fewer than 8 of them have three letters. The longest entries in
those fields were read, and all are references; none is over 56 characters.

## What a determined reader could learn

**From the keyword counts.** For each passage, which words it holds and how often, but not where.

- About a third of the words are missing: 33 common ones such as "the" and "of", and single letters. "Not" is one of them, so the counts cannot tell "shall" from "shall not".
- A passage has a median of 134 words, usually from several paragraphs, and the words of its title and section names are mixed in. Terms are listed in alphabetical order and passages in the order of the document. A build from passages with their words shuffled gives the same bytes, so the order of the words is not in the file.
- **Very short passages can be guessed.** 3 of 4,807 have 8 words or fewer, and 11 have 20 or fewer: a signature, a footnote, the end of a table.
- **Numbers can be read.** "15", "crore" and "2027" in one passage hint at a limit without saying what it is.
- Two versions of a Direction can be compared: where one passage differs by a sentence, the difference is that sentence's words, unordered.
- Names of officials who signed a page are among the keywords.

**From the vectors.** A vector stands for the meaning of a passage. Published work has rebuilt much of a short text from its vector, and less of a long one. With the counts as a guide, a language model could write something close in meaning and words to a short passage. This was not tried here, so how close is not known. The vectors cannot be left out without losing the search by meaning.

**From both.** Someone who has a text can confirm that it is the one: the counts and the vector would match. RBI's pages are public, so this gives away nothing new.

**From the rest.** Dates, references, links between rules, paragraph numbers, and which paragraphs are headings. No heading's words are given.

So the text cannot be read out of the files, and nothing in them is a copy of a passage. A rough paraphrase of some passages could be made with effort.

## How good the search is without the text

The local search ends with a model that reads each passage beside the question. The site cannot, as
it has no text. It joins the keyword and the vector ranking by rank and stops there. It also
marks no sentence, and cannot say that a question is outside the rules it knows.

Measured once, on 2026-12-23, on ten example questions, each asked for two dates. They were written
before any search was run, and nothing was tuned on them for this. The files were read back in
Python and searched with the site's settings.

| First passage in force answers the question | Yes | Partly | No |
|---|---|---|---|
| Local search, with the reranker | 11 | 2 | 7 |
| The site's search, without it | 11 | 3 | 6 |

- **On these questions it is no worse at the first place.** That is a small sample, and one person judged it. It does not show that the reranker is useless.
- The first passage differs in 9 of the 20. Two that did not fully answer now do: releasing property documents, and the cap on default loss guarantees. Two that did now only partly do, both for June 2025: outsourcing internal audit (a rule for peer-to-peer lenders only) and the same cap (worked examples, not the rule). The other five answer no better and no worse.
- The passage known to answer is among the 8 shown in 18 of 20, and in 17 with the reranker.
- **The lists differ more than the first places do.** On average 5 of the 8 passages shown are the same.
- The files lose nothing: all 20 results are the same as those of the local index with its reranker off, in every hit, status, warning and link.
