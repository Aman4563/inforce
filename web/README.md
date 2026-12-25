# The page

`index.html` shows which RBI rule applied on which date: drag a date, look a rule up, see what replaced it
and what changes next. Plain TypeScript, no framework. It works out every status in the browser, from files
that `inforce bundle build` writes, and asks no other site for anything.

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

A rule must never look as if it were in force when that is wrong or in doubt. The status is worked out twice,
in `inforce/graph/status.py` and in `src/shared/status.ts`, and the two must agree on every rule and every date
on which something changes:

```
uv run python scripts/web_test_data.py corpus   # Python writes its answers
npm test                                        # the page's code gives its own, and compares
```

Only then put the new hash into `bundle.lock.json`.

## Tests

| Command | What it does |
|---|---|
| `npm run check` | types |
| `npm test` | the code that works out dates, statuses, names and sentences, against Python |
| `npm run test:page` | the page in real browsers, built with small data files made of the cut pages in `tests/fixtures` |
| `npm run test:real` | the page with its own data files: five known cases, every tile on many days, and how long it takes |

GitHub runs the first three, in Chromium, Firefox and WebKit. `uv run python scripts/web_test_data.py` makes the
small files they need.

`spike/` and `vite.config.ts` belong to an earlier test of models in the browser
([0001](../docs/decisions/0001-browser-spike.md)).
