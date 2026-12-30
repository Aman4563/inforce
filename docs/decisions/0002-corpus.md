# 0002: RBI corpus fetch (gate G2)

Gate G2 asks whether RBI still serves the text of repealed Directions. Its outcomes: H1 (both test pages served), H1-partial (one) and H0 (neither); see "Gate G2" below.

**Status: the owner allowed 266 pages on 2026-12-22.** The dry run selected 266 pages, more than the earlier 250-page cap (`max_pages`). The owner decided to allow 266 pages. The selection rules are unchanged, and the default `max_pages` is now 266. The cap still works as a stop: if the selection ever grows past 266, the run stops with exit 4 before it fetches any document. (Before this decision, `inforce fetch rbi --dry-run` stopped with exit 4 at 250.)

## What was fetched

- **Date:** 2026-12-22 (Asia/Kolkata).
- **Requests:** the four listing pages and 266 document pages. The user agent is `inforce-research/0.1 (non-commercial research project)`, with at least 3 s between requests to a host. There was no challenge and no error.
- **Runs**, all on 2026-12-22 (times UTC):

| Run | Time | Result |
|---|---|---|
| Dry run (listings only) | 00:31:32 to 00:31:42 | 4 requests; stopped at the earlier 250-page cap |
| Full run, first part | started 07:15:56 | Interrupted when the session running it restarted. It wrote no report. It had saved 200 lock entries and 209 raw pages, so it made at least 209 requests |
| Full run, completion | 07:32:28 to 07:54:25 | 270 requests: 70 new, 200 unchanged, 0 changed, 0 errors |
| Second run | 07:54:34 to 08:11:52 | 270 requests: 0 new, **0 changed**, 270 unchanged, 0 errors |

The full corpus was therefore built over two runs, not one. Before the completion run, every saved lock entry was checked against its raw file (`raw_sha256` and `content_sha256` both matched); the 9 pages saved after the last lock write were fetched again. No `.aspx` page answered a conditional request with 304 (`not_modified` is 0 in both runs), so each run downloaded every page in full.

| Listing | Lock key | URL |
|---|---|---|
| Master Directions | `rbi:list:md` | `https://www.rbi.org.in/Scripts/BS_ViewMasterDirections.aspx` |
| Amendment Directions by DoR | `rbi:list:amend` | `https://www.rbi.org.in/Scripts/Fs_AmendmentDirections.aspx` |
| Notifications feed (as linked from `rss.aspx`) | `rbi:list:rss` | `https://rbi.org.in/notifications_rss.xml` |
| Circulars withdrawn (all three lists) | `rbi:list:wd` | `https://www.rbi.org.in/Scripts/NotificationUserWithdrawnCircular.aspx` |

`corpus.lock` records 270 entries (4 listings, 204 notification pages, 62 Master Direction pages), all `ok`, with `first_seen` 2026-12-22. The raw pages (45 MB) stay in `data/raw/`, which is not committed.

### Amendment: content-hash fallback order

`content_sha256` decides whether a page changed between fetches. It hashes page text, not raw bytes, because RBI pages carry scripts and menus that change on every fetch.
- **The earlier rule:** hash the text of `div[role=main]`, or the whole `<body>` text if there is no such div.
- **This amendment:** hash `div[role=main]`, else `div.content_area`, else `<body>`.

**Why.** The Master Directions listing is the only one of the four listings without `div[role=main]`, so under the earlier rule its hash included the site menu and footer. This fetch was compared with a copy of the same page from 2026-12-21. The listing itself, in `div.content_area`, was identical, with the same rows and the same text. Only the footer had changed: "More Links" gained a colon, and "(652 kb)" became "(652 KB)". Under the earlier rule, that footer edit would have counted as a changed listing. Pages that have `div[role=main]` hash exactly as before. Under the amended rule, all four listings hashed the same on 2026-12-21 and at the dry run on 2026-12-22.

**The lock entry.** The `rbi:list:md` entry was re-hashed offline from the raw file already held. Only `content_sha256` changed; the raw hash, validators and dates are as fetched.
- The re-hash was first done with `inforce fetch import`. That changed nothing else here, because the page had sent no validators.
- `inforce fetch rehash <doc_key>` now does this without touching anything else, and it reports all four entries as current.

**The Master Directions listing hash changed later the same day.** It was `e4b18e85…` in the dry run's lock and is `d21bdc7a…` now. The 2026-12-21 copy of the page still hashes to `e4b18e85…`, so it has the same text as the dry run's page and can be compared with the page held now. The listing parses to the same 368 rows, none added or removed. The only differences are two PDF size labels: "773 kb" became "792 kb", and "397 kb" became "401 kb". The hash counts such labels, so they read as a change.

### Amendment: the archive menu is not hashed

Every document page keeps an "Archives" menu inside its main region: years and months on the 204 notification pages (541 words), years only on the 62 Master Direction pages (13 words). RBI adds a year to it each year, so a hash that included it would have reported every one of the 266 document pages as `changed` in 2027 with no change to their text. `content_sha256` now hashes the page without that menu. Across all 266 pages, the menu is the only text left out, and no text follows it in the main region.

The 266 document entries in `corpus.lock` were re-hashed offline with `inforce fetch rehash`, after checking that all 270 raw files matched their `raw_sha256`. Only `content_sha256` changed. The four listing hashes did not move. No request was made.

## Pages per reason

| Reason | Pages |
|---|---|
| `md_current`: Master Directions in the Non-Banking Financial Companies and Payment and Settlement System sections | 56 |
| `md_superseded` | 0 |
| `amendment`: Amendment Directions with a lens title | 40 |
| `rss`: feed items with a lens title | 0 |
| `repealed_direction`: withdrawn Directions with a page and a lens title | 169 |
| `pinned`: the mass-withdrawal notice `rbi:nt:13170` | 1 |
| **Total** | **266** (cap 266) |

Both G2 pages are in the selection, as `repealed_direction`: `rbi:nt:12848` (Reserve Bank of India (Digital Lending) Directions, 2025) and `rbi:nt:12550` (the NBFC Scale Based Regulation Direction, 2023).

The second run's report (`data/cache/fetch-report.json`), without the per-page lists `repealed_html` (169 ids) and `repealed_words`:

```json
{
  "blocked": 0,
  "blocked_url": null,
  "changed": 0,
  "dry_run": false,
  "errors": [],
  "fetched_on": "2026-12-22",
  "g2": "H1",
  "gone": 0,
  "new": 0,
  "not_html": 0,
  "not_modified": 0,
  "repealed_stub_only": [],
  "requested": 270,
  "selected": {
    "amendment": 40,
    "md_current": 56,
    "pinned": 1,
    "repealed_direction": 169
  },
  "too_many": null,
  "unchanged": 270
}
```

Both runs reported `"g2": "H1"`. That value is wrong; see below.

## Repealed Directions: HTML or stubs

All 169 repealed Directions were served as HTML pages, so the fetch itself made none a stub. A page being served does not mean it carries the Direction's text: for 27 of the 169, the page has fewer than 500 words of its own (the smallest has 12). Each of those 27 pages links a PDF, which is not fetched.

The 500-word rule decides G2 only, and G2 looks at two pages. What can be quoted depends on whether a page has text beyond its title:

- **Stubs: eight pages.** Two stop where the Direction should start: `rbi:nt:12550` (see "Gate G2" below) and `rbi:nt:12030` (the Housing Finance Company Directions, 2021). After the title they have only the paragraph that issues the Directions "hereinafter specified", and `rbi:nt:12030` a note on how it was updated. The other six hold only a title and a PDF link, 12 to 21 words each: `rbi:nt:2671`, `rbi:nt:2963`, `rbi:nt:2964`, `rbi:nt:2966`, `rbi:nt:2967` and `rbi:nt:3002`. A stub is listed with its status and link, and is never quoted. Until RBI permits links to its pages, the reference stands in for the link (see `docs/DATA_TERMS.md`).
- **Quoted: the other 19.** They have text of their own, and some are complete short letters. They were not read one by one.

The index finds the first two by a rule, not by name (`opening_only` in `inforce/index/passages.py`): one paragraph after the title, which issues the Directions "hereinafter specified", and nothing else but a heading marked "*". Above the title only reference, date, address and salutation lines may stand. When in doubt, the page is kept. Of the 256 documents, 87 have such a paragraph and only these two have nothing after it. `rbi:nt:12030` was first recorded here as a page to quote; that was wrong.

## Gate G2

**Outcome: H1-partial.**

| Page | Words of its own text | Served (at least 500) |
|---|---|---|
| `rbi:nt:12848` (Digital Lending Directions, 2025) | 6,386 | yes |
| `rbi:nt:12550` (NBFC Scale Based Regulation Directions, 2023) | 280 | no |

The HTML page for `rbi:nt:12550` holds the title, the update dates and the opening paragraph. The HTML has no chapters; the PDF was not fetched. So every page with text is to be indexed, and `rbi:nt:12550` is treated as a stub. The index applies this (see "Index size"): the fetch report still lists the page under `repealed_html`. **For the owner:** answers cannot quote the text of the 2023 Scale Based Regulation Direction from this corpus.

**Why the runs reported H1.** A notification page keeps a year-and-month "Archives" menu inside its main region, and the word count included it. That menu alone is over 500 words, so no page could fail the 500-word test (`rbi:nt:12550` counted 821). The count now leaves the menu out (`main_text` in `inforce/ingest/http.py`). The figures above were recomputed offline with the corrected code from the pages the second run held; no further request was made.

**The rule** (`g2_outcome` in `inforce/ingest/fetch.py`). A page counts as served only if it comes back as an HTML page (status `ok` or `not_modified`, not a challenge) and its own text (the main region without the archive menu) has at least 500 words.
- **H1:** both pages are served. The full text of every repealed Direction whose page has text is indexed, labelled with its status; a page with only a title is a stub.
- **H1-partial:** exactly one is served. Every page with text is indexed, the other G2 page and any page with only a title become stubs (listed with status and link, never quoted), and the owner is told.
- **H0:** neither is served. Repealed Directions are kept as stubs only, and the owner is told.
- **Undecided:** either page was not selected, or its fetch failed. A failed request says nothing about whether the page is served.

## Corpus size

Measured on 2026-12-22 with `inforce parse` and `inforce stats` over the held pages, offline. 256 of the 266 pages parse. The other 10 are listed with the reason: the six title-only pages above, and four that have text but no header the parser can read (`rbi:nt:7`, `rbi:nt:231`, `rbi:nt:3619` and `rbi:nt:5084`). Those four cannot be quoted until it can.

| Measure | 56 Directions (browser spike) | This corpus |
|---|---|---|
| Documents | 56 | 256 |
| Words | not measured | 1,091,457 |
| Chunks (at most 350 tokens) | 1,717, mean 315 tokens | 4,811, mean 305.6 tokens |
| Chunk text | 2.58 MB, 0.68 MB gzip | 6.84 MB, 1.77 MB gzip |
| `chunks.json` | 2.73 MB, 0.71 MB gzip | 7.26 MB, 1.83 MB gzip |
| Dense index, int8 | 0.67 MB | 1.87 MB (estimate) |
| 1-bit late-interaction index | 3.01 MB | 8.82 MB (estimate) |

- MB is 1,000,000 bytes. The corpus is about 2.7 times the 56 Directions, because it also holds amendments and repealed Directions.
- 23 paragraphs are over 350 tokens and are split. One chunk ends in a heading: it is the last chunk of the one document that ends that way.
- Late interaction stays offline (`config/browser.json`), so the size of its index changes no decision.

## Index size

Measured on 2026-12-23 with `inforce index sizes`, offline, on the same corpus. Bytes are gzip -9.

**What is indexed: 4,807 chunks from 254 documents.** The rule above leaves out `rbi:nt:12030` and `rbi:nt:12550`, 2 chunks each. The pages listed with a reason under "Corpus size" are not documents, so they give no chunk.

| File | Text only | With breadcrumb (the web app's variant) |
|---|---|---|
| `chunks.json` | 2,154,000 | 2,154,000 |
| `bm25.bin` | 456,441 | 475,498 |
| `bm25-vocab.json` | 48,552 | 48,808 |
| `dense.bin` | 1,460,096 | 1,472,437 |
| **Index, gzip** | **4,119,089** | **4,150,743** |
| Index, raw | 12,959,047 | 13,187,616 |

**A breadcrumb names every section its passage holds.** 2,380 of the 4,807 passages hold text of more than one (up to eight), and the breadcrumb used to name only the first, so a rule further down carried another section's name in both indexes. The names are listed in order, a new chapter before its own sections: "Chapter II › G Other adjustments; H Leverage Ratio; Chapter III › A Risk Weight Assets". None is left out. If the names take over 300 characters, each one over 50 is cut and ends in "…" (79 passages). Breadcrumb and passage together then leave room for a question of 40 tokens in the 512 that the models read, in every passage held. Passages, their ids and their sizes did not change. It adds 26,042 bytes.

The third variant adds model-written context. It is not measured, because no model has written any. It is for an offline comparison and is never downloaded.

**Since then:** the web app's files are built, and hold no passage text. Their sizes are in [0005-web-files.md](0005-web-files.md); the table above and the estimates below were made for an app that has the text.

The web app will also download files that are not built yet. Their size is an **estimate**, from gzipping the same records of the snapshot; the range is with and without fields that can be left out:

| Part | Bytes, gzip (**estimate**) |
|---|---|
| Stubs | 464,344 to 498,233 |
| Edges | 310,213 to 405,024 |
| Paragraph numbers | 146,406 |
| Reference map | 132,466 |
| Documents | 9,976 |
| **Together** | **1,063,405 to 1,192,105** |

| Cap | Limit | Index alone | With the other files (**estimate**) | Left (**estimate**) |
|---|---|---|---|---|
| Data files the web app downloads, gzip | 6,000,000 | 4,150,743 | 5,214,148 to 5,342,848 | 657,152 to 785,852 |
| Everything per visit, WebGPU | 100,000,000 | 80,937,924 | about 82.0 to 82.1 MB | about 18 MB |
| Everything per visit, WASM | 100,000,000 | 58,472,110 | about 59.5 to 59.7 MB | about 40 MB |

- The per-visit rows take the models, runtime and page JS from the browser spike (`0001-browser-spike.md`).
- **Not in the estimate:** the thresholds, the manifest and the evaluation file, which are not built yet either.
- **The figures assume every file is compressed in transit, the `.bin` files too.** A host may not compress `.bin` files. Sent as they are, they would bring the whole to about 6.8 to 6.9 MB (**estimate**), over the cap.
- **`bm25.bin` stores counts, not scores.** It holds how often each term is in each chunk and how long each chunk is, and the scores are worked out when the file is loaded. With finished scores it was 2,138,023 bytes, and the whole was estimated at 6.9 to 7.0 MB, over the cap. The layout and the formula are in `inforce/index/bm25.py`.
- **The scores are the same.** On this corpus, the top-10 scores of 20 questions equal those of bm25s, with no difference at all (the test allows one part in a million). 17 of the 20 lists have the same chunks in the same order; the other three differ only among chunks with equal scores. Node, reading the same two files, gives exactly the same top 50. A browser has not been tested yet.

## Circulars withdrawn by notice 13170

The notice of November 28, 2025 says that it withdraws 9,445 circulars. Its Annex is a link to the withdrawn list of the Department of Regulation, which we read on December 22, 2026. We can tell 9,207 of the 9,445 apart:

| | Circulars |
|---|---|
| RBI's own count, in the notice | 9,445 |
| Not found. The list had 9,441 rows dated before that day, and nothing we hold shows which 4 are missing | -4 |
| On the same page as another row, mostly a circular and the notification under it. One page is one entry here | -233 |
| The same row twice: same day, title and number | -1 |
| **Told apart** | **9,207** |

Of these, 9,181 ended on November 28, 2025. 16 ended on January 1, 2026: the list marks them, and its footnote gives that day. The other 10 are pages held here on which RBI prints a circular with the notifications that it encloses. The Annex names only a notification of each, and the list of the Department of Supervision, which gives no day, has the same page by another number. So the notice did not withdraw what the page is about, and doesn't end it here. For nine of the ten it is not known from when they no longer applied; RBI had repealed the tenth in 2016. `inforce graph build` prints all these numbers, and the page takes both counts, RBI's and ours, from `timeline.json`.

**A circular's number is part of what it is.** RBI issued many texts to several kinds of lenders on one day, each time under another number, and most of these have no page. At first a row without a page was known by its list, day and title only. That made 780 circulars of this list disappear into another one, and 23 of the Department of Supervision's. The gap was then put down to rows for several versions of one circular, which was wrong.

**Eight rows are dated on the day of the notice itself.** They are Directions for banks that RBI issued that day, so the notice didn't withdraw them. They have moved from RBI's current list to the withdrawn one since, on a day that no list gives. Until June 30, 2026 they read "in force" with an open question, as their own pages are not held and they may have begun later. From July 1, 2026 it is not known whether they still applied (the first July 1 after their issue, see [0003](0003-inferred-edges.md)). From December 22, 2026, when the lists were read, they count as withdrawn, as every row does that has no date.

## Known limit: a resumed run starts over

A run that is interrupted and started again requests every page, including pages already saved by the interrupted run. The lock records a fetch date but not which run fetched a page, so skipping them safely needs a record of the run that does not exist yet. A skip based on the date alone would also skip the same-day second run that checks for changes.

## Acceptance check

Passed: the second run found 0 new and 0 changed pages, and every `content_sha256` was identical between the two runs' locks (compared before the re-hash described above).

Source: Reserve Bank of India. Reproduced without modification; not endorsed by RBI.
