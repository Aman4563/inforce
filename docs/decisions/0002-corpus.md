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

- **Stubs: seven pages.** `rbi:nt:12550` (see "Gate G2" below) and six pages that hold only a title and a PDF link, 12 to 21 words each: `rbi:nt:2671`, `rbi:nt:2963`, `rbi:nt:2964`, `rbi:nt:2966`, `rbi:nt:2967` and `rbi:nt:3002`. A stub is listed with its status and link, and is never quoted. Until RBI permits links to its pages, the reference stands in for the link (see `docs/DATA_TERMS.md`).
- **Quoted: the other 20.** They have text of their own, and some are complete short letters. They were not checked one by one.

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

Measured on 2026-12-22 with `inforce index sizes`, offline, on the same corpus. Bytes are gzip -9.

**What is indexed: 4,809 chunks from 255 documents.** The stub rule leaves out `rbi:nt:12550` and its 2 chunks (`TITLE_ONLY` in `inforce/index/passages.py`). The pages listed above with a reason are not documents, so they give no chunk.

| File | Text only | With breadcrumb (the web app's variant) |
|---|---|---|
| `chunks.json` | 2,131,544 | 2,131,544 |
| `bm25.bin` | 1,863,426 | 2,138,023 |
| `bm25-vocab.json` | 50,322 | 50,631 |
| `dense.bin` | 1,460,567 | 1,473,256 |
| **Index, gzip** | **5,505,859** | **5,793,454** |
| Index, raw | 15,150,838 | 15,761,241 |

The third variant adds model-written context. It is not measured, because no model has written any. It is for an offline comparison and is never downloaded.

| Cap | Limit | With breadcrumb | Result |
|---|---|---|---|
| Data files the web app downloads, gzip | 6,000,000 | 5,793,454 for the index alone; about 6.9 to 7.0 MB with the other files (**estimate**) | Index alone fits. **The whole is expected to be over by about 0.9 to 1.0 MB** |
| Everything per visit, WebGPU | 100,000,000 | 82,580,635; about 83.8 MB with the other files (**estimate**) | Fits |
| Everything per visit, WASM | 100,000,000 | 60,114,821; about 61.3 MB with the other files (**estimate**) | Fits |

- The other files are the documents, stubs, reference map, edges and paragraph numbers. They are not built yet. The estimate, 1.06 to 1.22 MB, gzips the same records from the snapshot.
- The per-visit rows take the models, runtime and page JS from the browser spike (`0001-browser-spike.md`).
- No cap was changed.

**Option for the owner, recommended:** store each term's count and each chunk's length in `bm25.bin` instead of finished scores, and work the scores out in the browser. In a one-off trial in Python (not a repo command yet), the file went from 2,138,023 to 470,716 bytes, and all 544,437 scores came back exactly. The whole would then be about 5.2 to 5.3 MB (**estimate**), under the cap. That the browser gets the same scores is still to be tested. The alternatives are to raise the cap or to index fewer documents.

## Circulars withdrawn by notice 13170

The notice of November 28, 2025 says it withdraws 9,445 circulars. RBI's Department of Regulation list, as fetched, has **9,449** rows dated on or before that day, 4 more than stated. They name 8,435 distinct circulars, because some have a row for each version. The reason for the 4 is not known. All 9,449 rows are treated as withdrawn by the notice.

## Known limit: a resumed run starts over

A run that is interrupted and started again requests every page, including pages already saved by the interrupted run. The lock records a fetch date but not which run fetched a page, so skipping them safely needs a record of the run that does not exist yet. A skip based on the date alone would also skip the same-day second run that checks for changes.

## Acceptance check

Passed: the second run found 0 new and 0 changed pages, and every `content_sha256` was identical between the two runs' locks (compared before the re-hash described above).

Source: Reserve Bank of India. Reproduced without modification; not endorsed by RBI.
