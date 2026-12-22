# RBI test fixtures

Trimmed pages from www.rbi.org.in, reproduced for testing with acknowledgement to the Reserve Bank of India.

- `challenge.html`: the `<head>` of a bot-challenge response (carries `bobcmn` and `/TSPD/`).
- `md12943_a.html`, `md12943_b.html`: the same Master Direction page, cut to the top of its main region, from two fetches that differ only in the rotating `f5_cspm` script.
- `md_list.html`: the Master Directions listing, cut to the intro and a few rows, with its own `f5_cspm` script.
- `md_list.html` also carries the full Non-Banking Financial Companies and Payment and Settlement System sections, the Priority Sector Lending rows (ids 12799 and 11959, the latter superseded), and the first three Financial Market rows. Rows are copied unchanged from the live page.
- `amend.html`: the first 20 listing rows of the Amendment Directions by DoR page (this includes id 13755).
- `notif_rss.xml`: all 10 items of the notifications feed; the item descriptions are emptied, titles, links and dates are unchanged.
- `withdrawn.html`: the three withdrawn lists, each under its own `<h3>`. RRA 2.0: rows 1-5. Department of Regulation: rows 1-5, 44-45, 46-50 and 208 (an "@" row), 13 rows, plus the "@" footnote row. Department of Supervision: rows 1-5.
- `nt12848.html`: the Digital Lending Directions, 2025 (id 12848), cut to the title, reference, date and paragraphs 1-3 of Chapter I, with the first year of the page's archive menu (which sits inside the main region). Text is copied unchanged from the fetched page.
