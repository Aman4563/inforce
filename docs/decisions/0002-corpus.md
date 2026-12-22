# 0002: RBI corpus fetch (gate G2)

**Status: parked for the owner, 2026-12-22.** The dry run selected 266 pages, more than the 250-page cap (`max_pages`), so `inforce fetch rbi --dry-run` stopped with exit 4 before fetching any document. The cap limits how many pages one run may request from RBI. Raising it is the owner's decision, so it was not raised. **Gate G2 is not decided.** G2 asks whether repealed Directions are still served as HTML pages. No Direction page was requested, so nothing here answers that.

## What was fetched

- **Date:** 2026-12-22 (Asia/Kolkata).
- **Requests:** the four listing pages only, one request each. The user agent is `inforce-research/0.1 (non-commercial research project)`, with at least 3 s between requests to a host. There was no challenge and no error.

| Listing | Lock key | URL |
|---|---|---|
| Master Directions | `rbi:list:md` | `https://www.rbi.org.in/Scripts/BS_ViewMasterDirections.aspx` |
| Amendment Directions by DoR | `rbi:list:amend` | `https://www.rbi.org.in/Scripts/Fs_AmendmentDirections.aspx` |
| Notifications feed (as linked from `rss.aspx`) | `rbi:list:rss` | `https://rbi.org.in/notifications_rss.xml` |
| Circulars withdrawn (all three lists) | `rbi:list:wd` | `https://www.rbi.org.in/Scripts/NotificationUserWithdrawnCircular.aspx` |

`corpus.lock` records these four pages with their hashes; `first_seen` is 2026-12-22 for each. The raw pages stay in `data/raw/`, which is not committed.

### Amendment: content-hash fallback order

`content_sha256` decides whether a page changed between fetches. It hashes page text, not raw bytes, because RBI pages carry scripts and menus that change on every fetch.
- **The earlier rule:** hash the text of `div[role=main]`, or the whole `<body>` text if there is no such div.
- **This amendment:** hash `div[role=main]`, else `div.content_area`, else `<body>`.

**Why.** The Master Directions listing is the only one of the four listings without `div[role=main]`, so under the earlier rule its hash included the site menu and footer. This fetch was compared with a copy of the same page from 2026-12-21. The listing itself, in `div.content_area`, was identical, with the same rows and the same text. Only the footer had changed: "More Links" gained a colon, and "(652 kb)" became "(652 KB)". Under the earlier rule, that footer edit would have counted as a changed listing. Pages that have `div[role=main]` hash exactly as before. Under the amended rule, all four listings hash the same on 2026-12-21 and 2026-12-22.

**The lock entry.** The `rbi:list:md` entry was re-hashed offline from the raw file already held. Only `content_sha256` changed; the raw hash, validators and dates are as fetched.
- The re-hash was first done with `inforce fetch import`. That changed nothing else here, because the page had sent no validators.
- `inforce fetch rehash <doc_key>` now does this without touching anything else, and it reports all four entries as current.

## Pages per reason (the dry run's selection)

| Reason | Pages |
|---|---|
| `md_current`: Master Directions in the Non-Banking Financial Companies and Payment and Settlement System sections | 56 |
| `md_superseded` | 0 |
| `amendment`: Amendment Directions with a lens title | 40 |
| `rss`: feed items with a lens title | 0 |
| `repealed_direction`: withdrawn Directions with a page and a lens title | 169 |
| `pinned`: the mass-withdrawal notice `rbi:nt:13170` | 1 |
| **Total** | **266** (cap 250) |

Both G2 pages are in the selection, as `repealed_direction`: `rbi:nt:12848` (Reserve Bank of India (Digital Lending) Directions, 2025) and `rbi:nt:12550` (the NBFC Scale Based Regulation Direction, 2023).

The report, verbatim (`data/cache/fetch-report.json`):

```json
{
  "blocked": 0,
  "blocked_url": null,
  "changed": 0,
  "dry_run": true,
  "errors": [],
  "fetched_on": "2026-12-22",
  "g2": null,
  "gone": 0,
  "new": 4,
  "not_html": 0,
  "not_modified": 0,
  "repealed_html": [],
  "repealed_stub_only": [],
  "repealed_words": {},
  "requested": 4,
  "selected": {
    "amendment": 40,
    "md_current": 56,
    "pinned": 1,
    "repealed_direction": 169
  },
  "too_many": {
    "max_pages": 250,
    "n": 266
  },
  "unchanged": 0
}
```

## Repealed Directions: HTML or stubs

None fetched yet. 169 repealed Directions are selected; none is held as HTML or as a stub.

## Gate G2

**Not decided (parked).** G2 needs the full run.

How the outcome is read once the full run happens (`g2_outcome` in `inforce/ingest/fetch.py`). A page counts as served only if it comes back as an HTML page (status `ok` or `not_modified`, not a challenge) and the text of its main region (`div[role=main]`) has at least 500 words.
- **H1:** both `rbi:nt:12848` and `rbi:nt:12550` are served. The full text of every repealed Direction that is served is indexed, labelled with its status.
- **H1-partial:** exactly one is served. What is served is indexed, the other becomes a title stub, and the owner is told.
- **H0:** neither is served. Repealed Directions are kept as title stubs only, and tests that need a repealed Direction use the stubs from the withdrawn lists. The owner is told: the point of indexing repealed text is that answers can quote a superseded rule, and that falls away.
- **Undecided:** either page was not selected, or its fetch failed (a server error, for example). A failed request says nothing about whether the page is served.

Every repealed Direction that is not served becomes a title stub.

## For the owner

What a full run would involve:
- 4 listing requests plus 266 pages is 270 requests, about 13.5 minutes at 3 s each (**estimate**: 270 × 3 s, not measured);
- 169 of the 266 pages are repealed Directions.

The choices:
1. **Raise the cap to at least 266.** The selection rules and the G2 test stay as they are. The run is then `uv run inforce fetch rbi --max-pages <n>`, followed by a second run to check that nothing changed.
2. **Keep 250 and narrow the repealed-Direction rule** (rule 4 in `inforce/ingest/scope.py`), for example by circular date. This is a change to the lens, so it is a design decision. G2 still needs `rbi:nt:12848` and `rbi:nt:12550` in the selection.

Until one of these is chosen, the acceptance check has not been run. It needs a second full run that finds 0 new and 0 changed pages.

Source: Reserve Bank of India. Reproduced without modification; not endorsed by RBI.
