# The page

`index.html` shows which RBI rule applied on which date: drag a date, look a rule up, see what ended it and
what changes next. Plain TypeScript, no framework. It works out every status in the browser, from files that
`inforce bundle build` writes, and asks no other site for anything.

The page itself says what its data lack. "In force" means begun, and not ended by anything that was found. Where the
only known end is RBI's notice of 28 November 2025, which withdrew thousands of circulars at once, a rule has the sign
of an open question from the first 1 July after its issue ([why](../docs/decisions/0003-inferred-edges.md)). An earlier
edition of a yearly text has a sign of its own from the day of the next one, as RBI doesn't say when it stopped applying.
Circulars in force that are not Master Directions are not in the data. Where RBI updated a page and no amendment was
found, the rule's card gives the day and says that the change isn't known.

## Run it

```
npm ci
npm run dev       # needs the data files, see below
npm run build     # writes dist/
npm run preview   # serves dist/ with the headers of vercel.json
```

The data files are not in this repository. `uv run inforce bundle build` makes them from a local copy of
RBI's pages and puts them into `public/bundle/`. The page is made for one set of files: `bundle.lock.json`
holds its hash, the build stops at any other, and so does the page in the browser.

## When the data change

The status is worked out twice, in `inforce/graph/status.py` and in `src/shared/status.ts`, and the two must agree
on every rule and every date on which something changes:

```
uv run python scripts/web_test_data.py corpus   # Python writes its answers
npm test                                        # the page's code gives its own, and compares
```

That shows that the page says what the graph says. It can't show that the graph is right, as both read the same
links: for that, compare rules drawn by lot with RBI's own pages, and put the result into "How this was checked" in
`src/app/about.ts`, with who compared them: a person or a language model.

Then put the new hash into `bundle.lock.json`. `tests/page/real.spec.ts` has the numbers of three days for one
set of files, counted apart from the page's code. Another set needs its own.

## Tests

| Command | What it does |
|---|---|
| `npm run check` | types |
| `npm test` | the code that works out dates, statuses, names and sentences, against Python |
| `npm run test:page` | the page in real browsers, built with small data files made of the cut pages in `tests/fixtures` |
| `npm run test:real` | the page with its own data files: five known cases, the numbers of three days, every tile on many days, and how long it takes |

GitHub runs the first three, in Chromium, Firefox and WebKit. `uv run python scripts/web_test_data.py` makes the
small files they need.

`spike/` and `vite.config.ts` belong to an earlier test of models in the browser
([0001](../docs/decisions/0001-browser-spike.md)).
