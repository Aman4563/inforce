# 0003: Inferred SUPERSEDES edges, and quotes that must support their edge

**Status: built, not yet run on the corpus, 2026-12-22.** The code, its tests and the review tools are in place. The first real run of `inforce edges propose`, and the owner's review of what it proposes, come next; the Results section is filled in after them.

## The problem

On November 28, 2025 RBI issued a set of consolidated Directions for Non-Banking Financial Companies and, by notice 13170, withdrew the circulars they replaced. The two halves rarely name each other:

- The Directions end with a clause such as "the existing Directions, instructions, and guidelines relating to credit facilities for Non-Banking Financial Companies, stand repealed". The clause names a subject, not documents.
- RBI's lists and the notice withdraw the old circulars without naming what replaced them.

So the graph knows that the Digital Lending Directions, 2025 were withdrawn on 2025-11-28, but not that their content now sits in Chapter III of the Credit Facilities Directions. A reader is told "withdrawn" with nothing to follow. Pairing a clause with the circulars it covers is a judgement, not something the text states, so the tool does not assert it.

## Decision

A model proposes the links, code verifies each proposal, and the owner confirms or rejects it. Until the owner confirms an inferred edge it shows as "possible" and never changes a status (`qualifies` and `is_possible` in `inforce/graph/status.py`).

There are two exceptions, which change a status or a card before anybody has confirmed them. Both are readings by a language model, stand as lines in the code, and are described under "What "in force" needs" below: the ends that a clause gives by its subject, for rules that a list of RBI's already gives as withdrawn, and the first days that code cannot read.

### The shape of an inferred edge

- **Type SUPERSEDES.** The old content is carried forward, so the link says "replaced by". It is never REPEALS, which would say the content is gone, and never NEW_EDITION_OF.
- **src is the clause's paragraph** in the newer Direction, and **the quote is words of the clause sentence** in that paragraph. The verifier requires the quote inside the src paragraph, as for every edge; that rule is not loosened for inferred edges.
- **The chapter heading goes in `evidence.anchor`.** The heading is where the old content now sits, which is what a reader wants to open, but it does not say that anything is repealed, so it cannot be the evidence. The anchor is a pointer the verifier never reads; it is omitted from `edges.jsonl` when empty, so older files are unchanged.
- **`effective`** is the newer Direction's effective date, else its issue date. **`observed`** is the date the owner reviewed the edge (the run date until then).
- **provenance `inferred`, review `proposed`, extractor `infer_successor`.** A hand-made edge has extractor `owner_added`, and a re-pointed one `owner_repointed`, so the precision count holds only the model's proposals.

### Which pairs the model sees

`pairings` in `inforce/graph/infer.py` starts from each clause that names no document and each old node that is withdrawn or superseded, was replaced by no held document, and is in the lens (its title names NBFCs or payments). It asks about a pair only if:

- the old node stopped counting on the day the Direction took effect, and
- at least two content words of the old title are found in the Direction's headings.

The first version of the rule compared the old title with the clause's subject, or accepted any shared entity type. It had to: the Digital Lending clause's subject ("credit facilities for Non-Banking Financial Companies") shares no content word with "Reserve Bank of India (Digital Lending) Directions, 2025". But nearly every pair then passed on "NBFC" alone. The headings carry the detail the subject leaves out ("Chapter III - Digital Lending"), so they do the same work with far fewer pairs.

**What is not asked is listed, not dropped in silence.** Each old document with a clause it was not paired with gets a line in `not_asked.jsonl`, with the clauses and the reason: withdrawn on another day, no withdrawal date on RBI's list, or too few title words in the headings. `inforce edges not-asked` prints the same list without a model call. Such a document is withdrawn all the same. The list says only that nobody has looked for what carried it forward.

A known gap: the Directions of July 31, 2026 (Department of Supervision) get no pair at all, because by RBI's lists no old document stopped counting on that day: 492 stopped on another day, and RBI's list gives no withdrawal date for 104. Nine ends have since been read from the clauses themselves (below). The owner can link those by hand with `inforce edges add`.

### What the model is asked, and what is kept

The prompt (`prompts/infer_successor.md`, version `v2`; a test pins its hash, so a changed prompt needs a new version and never reuses a cached answer) gives the clause, the Direction's title and headings, and the old node's title and status. For each pair the model answers `related`, `target_heading`, `evidence_quote` and `rationale`.

- The quote must lie inside the clause sentence and include the clause's subject, and the edge must verify. Otherwise the proposal is dropped and counted as `dropped_unverifiable`.
- The heading becomes the anchor only if it is one of the Direction's own headings; otherwise the edge has no anchor and the record notes why.
- A pair whose old node is named `rbi:ref:<key>` is refused before the model sees it. A ref stub exists only while an extracted edge names it, so an edge to one would drop out of the graph on a later rebuild with nothing said. `inforce edges add` refuses such an end for the same reason.
- Every pair gets a line in `proposals.jsonl`: the answer, the edge id or why there is none, and the model, CLI version, date and prompt version. Every model call is logged with its cost by the LLM runner.
- A rerun that fails does not replace an earlier answer: the record stays, with the failure in `rerun_error`.
- Before its first call a run asks the installed CLI for its version, and stops if it is not the configured one.

### Page text in the prompt

The clauses, titles and headings come from RBI's pages, so the prompt carries text the tool did not write, and the command-line backend is an agent that can have tools. Two guards (`inforce/llm.py`):

- **As little to act with as the CLI allows.** It runs with:
  - no built-in tool (`--tools ""`);
  - no MCP server from any configuration (`--strict-mcp-config`) and not the browser server (`--no-chrome`);
  - no skill or slash command;
  - no user, project or local settings file that could add any of these back (`--setting-sources ""`);
  - no CLAUDE.md, plugin or hook (`--safe-mode`), and no saved session.

  It runs from an empty temporary directory. The flags are taken from the CLI's own help for the configured version. The CLI accepts them: given no input, it stops at "Input must be provided", before any model call. They are part of the cache identity, because they change what the model is given.

  Limits:
  - By its help text, `--strict-mcp-config` still allows MCP servers built into the CLI; `--no-chrome` turns off the only one the help names.
  - A test can show that the flags are passed, not what they do. The first real run must confirm, before page text is sent in volume, that the session lists no tools and no MCP servers.
- **Items marked as data.** The items sit between `<<<ITEMS tag>>>` and `<<<END ITEMS tag>>>` lines. A notice before them says they are data to analyse and not instructions, and that no tool is to be used. The items are JSON with every `<` and `>` escaped, so page text cannot spell a delimiter. The tag is derived from the items.

Even if the model were persuaded by page text, the worst it can do is give a wrong answer. That answer must still verify, and the owner must still confirm it.

### Review

`inforce edges review` shows each proposed edge: the old title and its status on the review date, the Direction's title and the anchor heading, the clause highlighted in its paragraph with one paragraph either side, and the model's rationale. `y` confirms, `n` rejects, `s` skips and `q` quits. Each decision is written to `edges.jsonl` at once and appended to `review_log.jsonl` with `reviewed_on`.

The `verified` flag in the file is not trusted. Every edge is verified when the session starts, and one that fails is listed with the reasons instead of being asked about. Before a `y` is written, the snapshot is read again if any of its files has changed, and the edge is verified again. The screen also gives the edge's date, and warns when `y` would change the date the old document stopped counting.

The same session also re-reviews asserted edges that a rebuild sent back to "proposed" (see "Reviewed edges whose evidence moved"). Each one is shown with its ends, dates and evidence. Only its review changes; its `observed` date stays the extractor's.

`--sample-explicit N` then shows a sample of N edges the extractors asserted, drawn with a fixed seed (4563), for a yes-or-no check of the extractors themselves. Verdicts go to `edge_sample.jsonl` and change no edge.

The owner can also write edges by hand. Each one is verified first, and every edit is logged:

- `inforce edges add` writes a confirmed edge, inferred by default, with an optional `--anchor`. It exits 1 and writes nothing if the edge does not verify.
- `inforce edges drop <edge_id>` rejects an edge. The edge is kept, so neither a rebuild nor a new proposal brings it back.
- `inforce edges repoint <edge_id> --dst ...` rejects an edge and writes a verified copy pointing at the new dst.
- `inforce edges restore <edge_id>` takes a rejection back, if the edge verifies.

### Precision

`inforce edges report` gives:

- `proposed`: the model's verified proposals;
- `dropped_unverifiable`;
- `reviewed`, `confirmed` and `rejected`;
- `precision`, which is confirmed / reviewed, or null before anything is reviewed;
- the same for the extractor sample (`explicit_sample`).

## Quotes that exist but do not support the edge

Finding a quote in the right paragraph is not enough: the quote must say what the edge claims. The verifier (`inforce/graph/verify.py`) now refuses these edges, each with a test:

- **A quote that starts or ends inside a word.** "ith the issue of" is in the text but is not a quotation.
- **An AMENDS edge into a paragraph whose quote names a different paragraph**, or names none.
- **A list quote under an edge type the list does not state.** A withdrawn-circulars list backs WITHDRAWN_BY only, and the Master Directions list backs SUPERSEDES only.
- **A WITHDRAWN_BY or REPEALS edge from notice 13170 that does not quote the notice's withdrawal sentence.** Any other WITHDRAWN_BY quote must say that something is withdrawn.
- **A REPEALS edge from notice 13170 to a circular outside its Annex.** The Annex is the rows of the Department of Regulation list dated on or before 2025-11-28.
- **A quote that does not name its dst**, for REPEALS, WITHDRAWN_BY, SUPERSEDES and CONSOLIDATES. In a repeal the name must stand before "stand repealed", because a document named after it announced the repeal. In a supersession it must follow "supersede", or precede "is superseded by these".
- **A quote that does not state the relation.** A row of a list introduced as repealed states a repeal, and a row of a "List of Circulars Consolidated" states a consolidation. An AMENDS quote must say something is amended, and its dst must be named or be the document the source amends.
- **A repeal, withdrawal or supersession of part of a document**, or one with an exception. The whole row or sentence is read, so a quote cannot leave the scope out.
- **A consolidation of part of a circular.** A list headed "partially consolidated (to the extent they are applicable ...)" backs no CONSOLIDATES edge.
- **A repeal or supersession dated before the Directions that state it took effect**, or before the amendment that added it to them.
- **An inferred edge that is not shaped as above:** not SUPERSEDES, list evidence, a src that is not one of the repeal clauses, a quote outside that clause or without its subject, or a date other than the Direction's. The word "repealed" on its own backs nothing.

Over the 256 parsed pages and the frozen listings the extractors build 11,841 edges, and all of them verify.

## Lists of repealed circulars

Some Directions end their repeal chapter with "the following circulars ... stand repealed" and a list. Each listed circular is now a REPEALS edge with provenance `explicit`:

- the quote is its row;
- the anchor is the paragraph that introduces the list;
- the circular is named by its ref, or by its page link when the ref is not recognised.

A list in a table and a lettered list are both read, and day-first dates such as "14.06.2021" are understood.

Four cases are reported for review and never become REPEALS edges:

- a row that names no circular, such as a press release or a clarification sent to IBA;
- a row that repeals only part of a document: "Paragraph 60 and Annex XVII of the Master Direction ... Scale Based Regulation) Directions, 2023" (12620) and "Para 5 and 6 of Prepaid Payment Instruments ..." (13761, row 15). The document itself stays in force. These are the only two such rows in the corpus;
- a row that repeals one notification of a page holding several. Page 224 is "Notification Nos. 134-140", and 10563 repeals No. 134. The graph has one node per page, so an edge would repeal all seven. Only a page we hold can be checked, so a row that names a notification on a page we do not hold is reported too, unless it gives a full reference. There are eleven such rows (10563 rows 3, 5, 7 and 14, 10564 row 2, 10690 rows 1, 3, 5, 7, 8 and 9). If a page we hold has the notification, the page becomes an open question from that day (see "Texts named by title or by notification number");
- a list whose sentence makes an exception ("are hereby repealed except for an existing PA - CB ..."). It is reported, and its rows become MAY_REPEAL edges (below).

| Direction | Rows that became REPEALS | Reported | Fixture |
|---|---|---|---|
| 13374 (E-mandate Framework) | 7 | 1 row | committed, trimmed |
| 13502 (Authorisation to operate a Payment System) | 5 | 1 row | committed, trimmed |
| 12896 (Payment Aggregator) | 0 | the list (it makes an exception) | committed, trimmed |
| 13526 | 1 | 1 row | local copy only |
| 13760 | 25 | 0 | local copy only |
| 13761 | 16 | 1 row, a partial repeal | committed, trimmed |
| 13762 | 11 | 0 | local copy only |

Over the seven, 65 rows became REPEALS edges, all verified.

### Lists in an annex

Some Directions put the list in an annex ("the circulars mentioned in the Annex - III issued by RBI stand repealed"), or under "The list of circulars / directions that are repealed are listed below". Those are read by the same rules. The anchor is the sentence that repeals, and an exception in it holds for every row.

| Direction | Rows | Status of the listed circulars |
|---|---|---|
| 12848 (Digital Lending) | 3 | repealed from 2025-05-08 |
| 12704 (Fraud reporting) | 3 | repealed from 2024-07-15 |
| 10690 (Mortgage Guarantee) | 2, and 7 reported | repealed from 2016-11-10 |
| 12898 (Authentication) | 8 | unknown from 2025-09-25, repealed from 2026-04-01 |
| 13751 (Cyber resilience) | 6 | unknown from 2026-11-05, repealed from 2028-04-01 |
| 12896 (Payment Aggregator), paras 19 to 21 | 9 | unknown from 2025-09-15 |
| 10622 (Monitoring of Frauds) | 13 | unknown from 2016-09-29 |

### Repeals that do not settle it: MAY_REPEAL

Some repeals are real but do not settle a circular's status for everyone:

- the sentence makes an exception (12896: "except for an existing PA - CB ...", "Save as provided herein");
- the list does not say which rows are partial (10622: "List of Circulars or part thereof repealed");
- the Directions bind some only later. 13751 applies to small operators from April 01, 2028, and 12898 asks for compliance "by April 01, 2026". The repeal then counts from the later date, and the time before it is unsettled.

Each becomes a MAY_REPEAL edge with its quote. From its date the circular reads "unknown", unless another edge settles it. The verifier refuses MAY_REPEAL for a plain repeal, and REPEALS where there is an exception or before the later date.

### Lists that do not say "stand repealed"

- **"Stand subsumed in these Directions and repealed"** (13752, two circulars) is a repeal.
- **A table of superseded circulars.** 12616 lists four under "have been superseded by these Directions". Each becomes a SUPERSEDES edge from 2024-04-01.
- **A partial consolidation.** 12156 consolidates the circulars in its Table 1, and those in Table 2 only "to the extent they are applicable" to prepaid instruments. Table 2 is reported and gives no edge, so those circulars keep their own status.

### Rows added to a list later

RBI's page for an updated Direction shows its repeal list as it now stands. Two circulars in the list of 12300 were added by an amendment of 2024-03-07 (12620), not repealed when 12300 took effect on 2022-07-01. So:

- if we hold an amendment dated on the page's version date and it repeals the same circular, the repeal has the amendment's date;
- if the page marks its repeal section as amended and no amendment we hold dates the row, the row is reported and no date is asserted.

Only 12300 carries such a mark. A row added to another updated page with no mark cannot be told from an original one.

## Texts named by title or by notification number

RBI's older Directions were issued as notifications with numbers of their own, such as "DNBS.193/DG(VL)-2007". Later Directions end them by that number or by their title, in two forms: they "shall stand repealed", or the new text is given "in supersession of" them. Neither was read at first, so on past dates such Directions still looked in force years after RBI had replaced them. Now `inforce/graph/texts.py` reads both.

- **Who holds a text.** The page or list entry that issued it, and every print of it: until 2015 RBI put most of these notifications out again each July. A print says so in its title, or is dated more than a month after its notification. Which number a title belongs to is taken from RBI's own pages, if they agree.
- **What becomes a link.** The one document that issued the text, or the only one known to hold it, gets a REPEALS or SUPERSEDES edge. `matched_by` says how the clause names it: "title" or "notification number".
- **The same text, listed again.** RBI's lists enter some old notifications several times: as issued, and as "Amended upto" a later day. An entry with the number and the very day of the notification that ends is the same text, so it ends too. This holds for six entries, of DFC.117 and DFC.119. Entries are not joined for that: some groups of one number and one day mix different texts.
- **What stays open.** RBI ended the text and did not say what that meant for its prints. So each other document that holds it gets a MAY_REPEAL edge with `matched_by` "one of several", and reads "unknown" from that day. So do all of them if two may have issued the text, and a page of several notifications if one of them ends (224 and 6196). Nothing says that such an edge ends this very document, so it is not announced as something to come.
- **From when.** A print repeats the clauses of its notification. A clause in it, and a link that RBI put into that clause, counts from the day of the notification, not of the print, and only the oldest print speaks.
- **What the verifier asks.** It works out again from the quote which documents may be meant, so a link falls once a second one fits. The number or title of the document must stand in the quote, `matched_by` must be right, and a clause about a part of a text ends nothing.

| Clause in | Ends | From | Left open |
|---|---|---|---|
| 1113 | 231 | 1998-01-31 | |
| 3618 | 230 | 1998-01-31 | |
| 3620, 4271 | 1113, and the three list entries of DFC.119 | 2007-02-22 | 1 print |
| 4494 | the four list entries of DFC.117 | 2008-09-18 | 3 prints |
| 9773, 9774, 9820 | the list entry of DNBS.193, and 9082 by a link | 2015-03-27 | 7 more prints |
| 9934 | 8899 | 2015-07-09 | |
| 10563 | 230, replaced since 1998 | 2016-08-25 | 15 prints of DFC.118; 224 |
| 10564 | | 2016-08-25 | 6196 |
| 10568 | | 2016-08-25 | 15 prints of DFC.55; 224 |
| 10621 | 4494 | 2016-09-29 | 7 prints |
| 10690 | 9871, 9876 and 9884, by links | 2016-11-10 | 11 more prints |
| 12550 | 10585 and 10586, by links | 2023-10-19 | |
| 13585 | 10621 | 2026-07-31 | |

What a clause names and nothing known holds is in the build report (`unresolved`), with the reason. So is a clause that names only a subject, as most of those of November 2025 do.

## Later editions of a yearly text

RBI does not say when a yearly print stops applying. Most of them were withdrawn on November 28, 2025, so on dates before that up to nine editions of one text looked in force together. `inforce/graph/editions.py` now finds the next one.

- **The link.** The next edition gets a NEW_EDITION_OF edge to the one before it, dated the day on which it is out. From that day the older one reads "unknown", unless a repeal or a withdrawal decides. The edge is not SUPERSEDES: that would say that RBI replaced the older one, and RBI doesn't. So it announces no end, and names no successor.
- **What an edition is.** A page or a row of a withdrawn list that says it is a print. The notification that first issued the text is none: a print repeats it and does not end it.
- **Which is the next.** The first one after it, by date, whose title has the same words and the same year. If one of the two titles gives no year, the words must do. On one day a held page goes before a row.
- **Rows without a day of their own.** A row such as "Amended upto 01.10.2002 - ..." has the number and the day of the notification. It goes before the first edition that is out after the day in its title, and after none.
- **What the verifier asks.** The quote must be a title that the newer edition bears, at the top of its page or in its row, and the older one must bear it too. The verifier works out again which edition is the next.
- **Which texts.** Only those of which we hold an edition. The lists have several hundred more yearly titles. A row shows nothing but its title, and two departments may have used the same one, so we follow none of these. An older print that only a list names still reads "in force" on a past date, with the open question of the next section.

There are 91 such edges, into 90 older editions; 51 of them are pages held here. The page counts such an edition apart from what is not known for another reason, and gives it a sign of its own: its card names the next one, so more is known of it.

## Ended only by the notice of 2025

For 9,166 documents, 112 of them held, the only end that we know is notice 13170 of November 28, 2025. It says of its circulars that they had been taken into the new Directions or had become obsolete, and not which is true of which. So "in force" until the day before says more than RBI does. `inforce/graph/late_end.py` works out from which day it is open if such a document still applied. The status stays `in_force`, as RBI had not withdrawn it yet. A note says what is open, so answers to questions carry it. The page gives the rule the sign of an open question and says "Not withdrawn yet, may have lapsed".

- **From when.** From the first July 1 after its issue, because RBI collected its circulars anew every July 1. For one issued on a July 1 it is the next one. A list row that has only the day of an update counts from that day. So does a document that RBI amended later, from the issue of the last amendment that is linked to it: RBI had the document in use then.
- **Not for Directions that RBI kept up to date.** Those are the Master Directions and Directions issued from 2016 on, held or known by number. Only 10296 has later Directions of the same name (12825), and is open from their day, 2025-04-01. A circular about Directions is not one of them, whatever its title begins with.
- **Not for an amendment, as long as a text that it amends is certain.** A link shows what it amends. So does a footnote: RBI's yearly prints name the amendments that they contain, each by the number and the day of its notification. RBI had such an amendment in the rules on the day of the print, so it still applied then, and on every day before. 18 amendments held here are certain beyond their first July 1:
  - 632 and 706 until 2007-02-22, and 6196, 7205, 7245 and 8830 until 2015-03-27. On those days RBI replaced a text that they change;
  - 6125, 6217, 7564, 8600, 8663, 8679, 9491, 9651, 9658 and 9727 until 2016-07-01, as prints of July 2015 name them;
  - 7462 and 6267 until 2016-07-01. RBI amended the first on 2016-02-18 (10286), and the Directions of 2007 that the second changes on 2016-05-26 (10422).

  Where neither a link nor a footnote shows it, the question stays. Three amendments (11764, 12342, 12721) change Directions that were certain, but their text gives us no link, so they are open too. A footnote counts only if it is on a change. It has to give the number of the notification, and its day or at least its year: RBI's numbers go on from year to year, but "No. 011" may be of any department. So four amendments held here are open though a footnote names them, by number and day without the letters of the department: 882, 3956 and 8074 (9828) and 6892 (9829).
- **Not where another end is known.** A document that RBI ended by its number, its title or a dated list reads "in force" up to that day. A repeal that does not settle it is no such end: 8162 and 9068 are open from the July 1 after them, and "unknown" from the repeal in 10622.

9,053 documents have such a day, 55 of them held. The rest of the 9,166 are the Directions above, amendments of those, circulars withdrawn before their first July 1, and older editions, which read "unknown" from the next one on.

**What it can't do.** If RBI replaced a circular before its first July 1 and nothing held says so, it is certain here for too long. So is an amendment whose text ended before that July 1: 3097 of September 2006 is certain until July 1, 2007, though the Directions that it changes ended on February 22.

## What "in force" needs

- **A circular known only from a citation reads "unknown".** We hold no page and no list entry for it, so nothing says it is in force. That holds before a later repeal too: a repeal shows when a circular ended, not that it was in force all the time before. There are two exceptions:
  - RBI's current Master Directions listing shows it, and the date asked about is on or after that listing or its own start date;
  - the document that ends it says the circulars were deemed in force until then (12300, 12896, 13760 and others). It then reads "in force" from its own date to the date the sentence reaches. 12300 says "during the relevant periods, prior to the coming into effect of these directions", which is read as reaching 2022-07-01 and no later.
- **Nothing reads "in force" before it existed.** A document starts on its own date. If no date is known, it reads "unknown" until the day a current listing shows it. A list row titled "Updated as on ..." gives the date of the update, so the start is unknown.
- **A circular known by number only may have begun after its issue.** Only its own page says when it begins, and we have not read that. So its card always says when it was issued and that it may have begun later. For the first year after its issue it has the sign of an open question too.
  - **The year is measured** (`longest_wait` in `inforce/graph/later.py`). Of the 256 pages held, 25 name a first day of their own: 2 the day of their issue, and 23 a later one, 18 to 339 days after it. One is the smallest number of whole years that covers them all. Each build measures it again, so a page that took longer would make it longer.
  - **What the year does not cover.** Some rules give a group of firms, or one part, more time than the rest. The longest is 2,044 days, for government-owned firms (10563). A rule known by number may do so too, and nothing here would show it. So the sentence on the card stays after the year.
- **A first day that another page gives.** RBI took four Directions of 2025 over into those of November 28, 2025, which still say from when each applied. Their own pages are not held.
  - 12873 (project finance) from 2025-10-01: 12957, paragraph 64. It reads "not yet in force" before that day.
  - 12888 (co-lending) from 2026-01-01, or from an earlier day that the firm chose: 12952, paragraphs 2 and 95.
  - 12889 (credit that is not fund-based) from 2026-04-01, or from an earlier day that the firm chose: 12945, in a note on that credit.
  - 12878 (pre-payment charges) for loans approved or renewed from 2026-01-01: 12942, paragraph 34.

  The last three were withdrawn before their day. They read "in force", with the note that they did not yet apply to everyone or in full.
- **An earlier start by choice.** Four amendments of January 2026 apply from 2026-04-01, or from an earlier day on which a firm takes them up as a whole: 13244, 13255 and 13263 (paragraph 4 of each). The fourth, 13245, begins for a firm together with 13244. They read "not yet in force" until April 1, 2026, and their cards name the choice.
- **A first day before the issue, or on no day that we know.** 632 was issued on 2002-04-22 and applies from 2002-03-31. 10598 begins with a notice in the Official Gazette, which is not held. It counts from its issue, and is open for the first year like a circular known by number. Lines in the code say all this (`READ` in `inforce/graph/later.py`). A language model read the clauses, and nobody has confirmed its reading yet. A line counts only while the page has its words.
- **One number with two dates reads "unknown".** 12156 gives circular 1381 of 2010-11 the date 2010-12-27 and the subject "Collection of Statistics on prepaid instruments". 12896 gives the same number 2010-12-20 and another subject. They may be two circulars, so the number has an entry of its own that reads "unknown". The Review Authority's list has a row with 12156's date and subject, and that row alone is consolidated by 12156.
- **A list row with no number can still be matched.** The Regulations Review Authority's list gives many circulars a date and a subject only. A numbered circular is matched to such a row if:
  - the date is equal and the subjects share at least 80% of the shorter one's words;
  - the department code in the number is not another department's than the row's;
  - only one row fits the number, and only one number fits the row. If two numbers claim a row, neither gets it. A circular we already hold, or that RBI lists by number, counts as a claim if its date and subject fit, whether or not any page cites it.

  The match is ours, not RBI's, so every edge that relies on it says so in its evidence (`matched_by`: "date and subject"), the review screen shows it, and the verifier refuses the edge without it. It holds for 24 rows: 23 circulars, and the row that 12156 describes under number 1381.
- **A list without a day leaves a circular certain until the first July 1 after RBI last had it in use.** RBI's lists withdraw many circulars and don't say when. So a circular on one used to read "unknown" from the day after its issue. Now it reads "in force" until the first July 1, when RBI collected its circulars anew, and "unknown" from then until the day the list was first seen. An amendment that is linked shows that RBI still had the circular in use on the day on which it issued the amendment, so the July 1 is the first after that. If the list was seen before that July 1, the circular is certain up to the day of the amendment. A row of a repeal list that ends a part of a rule shows no such thing, as such lists may name what had gone before. This is the day of the notice of 2025 (above), but not its answer: RBI had not withdrawn those circulars before November 28, 2025, while one on such a list may have been withdrawn on any day. The rule holds for 1,329 documents, 28 of them held.
- **Such a list gives way to an end that RBI dates.** Where a later document ends the text by its title or its notification number, it also says from which day. Until then the older one reads "in force", if the list was first seen on that day or later. A repeal by a circular's number is not enough for this: such numbers stand in long lists, which may name what had gone before. The rule holds for twelve: 10621 (until 2026-07-31), 8899 (until 2015-07-09), the four list entries of DFC.117 (until 2008-09-18), one of DFC.119 (until 2007-02-22) and, by the next rule, five that ended for everyone.
- **Nine ends were read by a language model, and nobody has confirmed them yet.** The Department of Supervision issued nine Directions for NBFCs on July 31, 2026 (13585 to 13593). Each ends "the existing directions ... relating to" its subject and names none of them. For nine older rules the model read that they are meant:

  | Rule | Subject | Ended by | For |
  |---|---|---|---|
  | 12704 | Fraud risk management | 13590, paragraph 59 | everyone it bound |
  | 12290 | Compliance function | 13593, paragraph 34 | everyone it bound |
  | 12208, 12543 | Prompt corrective action | 13586, paragraph 22 | everyone they bound |
  | 12247 | Core financial services solution | 13586, paragraph 22 | everyone it bound |
  | 12562 | Information technology governance | 13592, paragraph 155 | NBFCs |
  | 12079 | Statutory auditors | 13588, paragraph 31 | NBFCs |
  | 12613 | Supervisory returns | 13587, paragraph 27 | NBFCs |
  | 12032 | Digital payment security controls | 13591, paragraph 70 | NBFCs |

  - **Why they count before anybody has confirmed them.** A list of RBI's already says that each of the nine was withdrawn, and gives no day. The reading adds the day. That settles the time before it too: the five rules that ended for everyone read "in force" until July 30, 2026. Without the reading they would read "unknown" from the first July 1 after their issue. **So if a reading is wrong, the page calls a rule in force that RBI may have ended before.** On every day since its issue, the card says that a language model read the end and that nobody has confirmed it.
  - **What code checks.** Each reading is a line in `inforce/graph/subjects.py`. It makes a link only while the rule is on such a list, the clause is on the page, and the words of its subject are in the title of the rule. The verifier asks for all of that again.
  - **For whom.** The clauses speak of "Non-Banking Financial Companies". The titles of the last four rules do not name NBFCs alone, so they may bind banks and other firms as well, and for those the end is not known. So the link holds for NBFCs only (`audience`), the status for everyone stays "unknown", and the card says both.
  - **What the reader sees.** `matched_by` is "subject", and the card says that a language model read it and nobody has confirmed it.
- **Where to look if nothing says what took the place of a rule.** RBI issued its new Directions for NBFCs on two days: those of the Department of Regulation on November 28, 2025, those of the Department of Supervision on July 31, 2026. For a rule on the Department of Supervision's list with no other end, the card names both days. It names one alone if RBI's text shows which (`inforce/graph/signpost.py`): the subject of one of the nine clauses stands in the title of the rule, or the rule amends others and the notice of 2025 ended every one of those. Code decides this, and the files carry the result, as the titles of rules known by number are not in them.
- **The order the pages are read in does not matter.** Every citation in every page is collected first, then what each one names is settled by the rules above, and only then are edges made. Building the whole corpus with the pages reversed or shuffled gives the same edges and the same statuses.
- **One RBI page has one status.** RBI numbers notifications and Master Directions in one series, so `rbi:md:10622` and `rbi:nt:10622` are the same page. Both ids stay, and they share a start date and every edge into either. Two ids are joined only if their titles agree. The build report lists every such pair (`page_pairs`). If two unjoined ids would differ on any date, the build prints the pair, writes no graph and exits 1. The corpus has five pairs, all joined.

## Reviewed edges whose evidence moved

A rebuild used to fail on a reviewed edge whose date or evidence had changed. Now it refreshes the edge (`refresh` in `inforce/graph/__init__.py`):

- **An edge the extractors still make** takes their fields. The match is by id, or by type between the same nodes, where an alias counts as its node. The fields are the id, the ends, `effective`, `observed`, the evidence, the extractor and the provenance.
- **An inferred edge** takes its Direction's date.

If an end, the date or the evidence changed, a confirmed edge goes back to `proposed`, to be reviewed again in `inforce edges review`.

A rejected edge stays rejected, even when it takes the fresh edge's id and evidence. An asserted edge counts unless rejected, so sending a rejected one back to `proposed` would put an edge the owner turned down back into the statuses until someone looks again. Two ways lead back:

- `inforce edges review` shows a rejected edge again when its ends, date or evidence are no longer what the owner rejected (the log keeps what was judged). `y` takes it back; `n` keeps it rejected as it now stands.
- `inforce edges restore <edge_id>` takes back any rejection. The edge must verify as it stands, becomes `confirmed`, and the restore is logged. (`inforce edges add` cannot do this for an edge a list states: it writes only edges quoted from a document.)

The build report lists every refreshed edge. It also lists each inferred edge that no longer verifies (`inferred_unverified`) and warns when one of them was confirmed: such an edge no longer counts.

## Alternatives not taken

- **Accept the chapter heading as evidence.** The heading names a subject but says nothing is repealed, and accepting it would weaken the one rule every edge shares. It is the anchor instead.
- **REPEALS for a carried-forward link.** It would tell a reader the rules are gone, when they live on in the newer Direction.
- **Pair on words shared with the clause's subject.** That misses the Digital Lending case, the motivating example.
- **Pair on a shared entity type.** Nearly every document in the lens is about NBFCs, so it selects almost everything.

## Cost

On the held pages the rule gives 2,136 pairs: 27 clauses and 360 old documents, in 86 calls of 25 pairs. The first version gave over 20,000 pairs. 237 old documents are not asked about at all: RBI's lists give no withdrawal date for 104, and 133 share too few title words with every Direction of their date. `inforce edges propose --dry-run` prints these counts for the current snapshot without calling the model.

## Results

Numbers come after the first reviewed run.

RBI text quoted here: Source: Reserve Bank of India. Excerpts; not endorsed by RBI. `https://www.rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12957`, `https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12300&Mode=0`, `https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12848&Mode=0`.
