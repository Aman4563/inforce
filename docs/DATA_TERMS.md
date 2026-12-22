# Data and terms

This project reproduces text from the Reserve Bank of India (RBI). This page records the terms it relies on, quoted from the sources, and what the project does about them.

## Terms (quoted)

**RBI**, from its Disclaimer and Website Policies (`https://www.rbi.org.in/Scripts/Disclaimer.aspx`, given as text because linking to RBI internal pages needs prior permission):

- Material "may be reproduced accurately and without modification, subject to appropriate acknowledgement of the RBI as the source".
- But: "caching and links to, and the framing of this Web Site or any of the contents are prohibited".
- Linking to an internal page needs prior permission. Linking to the home page needs written notice.

**SEBI**, from its [Website Policy](https://www.sebi.gov.in/website-policy.html):

- Material "may be reproduced free of charge after taking proper permission by sending a mail to us", with the source acknowledged.
- Deep links need "no prior permission", but SEBI asks to be informed.
- No framing; SEBI pages must open in a new window.

## What this project does

- RBI text is reproduced verbatim, with the attribution "Source: Reserve Bank of India. Reproduced without modification; not endorsed by RBI." on every page.
- No framing. The site sends `frame-ancestors 'none'`.
- No links into RBI pages until RBI gives permission. Until then the site shows RBI reference numbers instead of links. The home-page link stays off until the written notice has been sent.
- SEBI is not published. The first release contains RBI only.
- The processed snapshot (the parsed text of the RBI pages) is not in this repo. It is built locally with `inforce parse` and stays local: RBI allows accurate reproduction with credit, but it also restricts caching and links, and the snapshot holds the text in another format. It will not be published unless that is settled, for example by a written reply from RBI. Raw files are never committed.
- The repo does hold short excerpts of RBI's pages, because the tests need RBI's real wording. The MIT licence does not cover them ([NOTICE](../NOTICE)). The excerpts of a page are together under half of its text, and each file that has one names RBI as the source and gives the page's address. A test fails if one does not (`tests/test_credits.py`). Earlier versions in the git history held more of two short notices, 13170 and 13755.

## robots.txt

- RBI: `robots.txt` returns HTTP 418 "Unauthorised Access", so there is no crawl policy to read. HTML pages return 200 to an honest user agent. The project fetches slowly, with conditional requests, and stops at any challenge page.
- SEBI: `robots.txt` disallows only `/js` and `/css`.
- Neither site sends CORS headers, and both forbid framing.

## Not legal advice

Whether copyright exceptions apply was not verified. Nothing here is legal advice.

## Permission status

| Source | Requested on | Reply | Date |
|---|---|---|---|
| RBI | not yet sent | none | none |
| SEBI | not yet sent | none | none |
