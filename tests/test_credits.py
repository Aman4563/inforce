"""Every excerpt of RBI text in the repository says that it is RBI's, and from which page."""

from __future__ import annotations

import html
import json
import re
import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests" / p) for p in ("", "graph", "index")]

from credits import address, credit, credited
from excerpts import excerpts
from graph_fixtures import ALL, EXTRA, parse
from index_fixtures import golden_docs

from inforce.ingest.fetch import RBI_LISTINGS
from inforce.ingest.http import main_text
from inforce.store import SNAPSHOT_DIR, read_snapshot

RBI = ROOT / "tests" / "fixtures" / "rbi"
HELD = ("tests/fixtures/", "tests/golden/", "tests/shared/")

# Files here that hold no RBI text. A new file in HELD fails until it is credited or listed.
NO_RBI_TEXT = {
    "tests/fixtures/llm/claude_result.json": "a model's reply to a made-up question",
    "tests/fixtures/rbi/challenge.html": "the head of a bot challenge, no rule or notice",
    "tests/fixtures/rbi/faq_nbfc.html": "a clearly synthetic FAQ page, invented, not RBI text",
    "tests/fixtures/snapshot/unread.jsonl": "empty",
    "tests/shared/bm25_cases.json": "made-up texts",
    "tests/shared/bm25_top10.json": "our questions, passage ids and scores",
    "tests/shared/claims_schema.json": "a JSON schema",
    "tests/shared/dense_cases.json": "made-up vectors",
    "tests/shared/highlight_cases.json": "made-up texts",
    "tests/shared/quote_cases.json": "made-up texts",
    "tests/shared/token_cases.json": "made-up texts",
    "tests/shared/tokenize_cases.json": "single words, reference numbers and made-up phrases",
}
# These have the exact form that the code writes, so the README beside them credits each page.
BESIDE = ("tests/golden/", "tests/fixtures/snapshot/")
# Names documents by title, number and date, and quotes nothing else.
NAMES_ONLY = {"config/amendments.md"}
LISTINGS = {"amend.html": "amend", "md_list.html": "md", "notif_rss.xml": "rss",
            "withdrawn.html": "wd"}


@cache
def tracked() -> tuple[str, ...]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                         cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return tuple(f for f in out.splitlines() if (ROOT / f).is_file())


def read(f: str) -> str:
    return (ROOT / f).read_text(encoding="utf-8", errors="replace")


def credits_of(f: str) -> set[str]:
    beside = (ROOT / f).parent / "README.md"
    if f.startswith(BESIDE) and f != beside.relative_to(ROOT).as_posix():
        return credited(beside.read_text(encoding="utf-8"))
    return credited(read(f))


@pytest.mark.parametrize("f", [f for f in tracked() if f.startswith(HELD)])
def test_a_file_of_excerpts_is_credited(f):
    if f in NO_RBI_TEXT:
        assert "NotificationUser" not in read(f) and "BS_View" not in read(f)
    else:
        assert credits_of(f), f"{f}: say that the text is RBI's, and give the page's address"


def test_the_list_of_files_without_rbi_text_is_current():
    assert set(NO_RBI_TEXT) <= set(tracked())


@pytest.mark.parametrize("path", sorted(RBI.glob("*.*ml")), ids=lambda p: p.name)
def test_a_cut_page_gives_its_own_address(path):
    if path.name in ("challenge.html", "faq_nbfc.html"):
        return  # not a cut RBI page: challenge head, or the synthetic FAQ stand-in
    m = re.match(r"(md|nt?)(\d+)", path.stem)
    own = (RBI_LISTINGS[LISTINGS[path.name]] if path.name in LISTINGS
           else address(f"rbi:{'md' if m[1] == 'md' else 'nt'}:{m[2]}"))
    assert credited(path.read_text(encoding="utf-8")[:400]) == {own}


def test_each_document_in_a_file_of_many_gives_its_own_address():
    rows = json.loads((RBI / "amendments.json").read_text(encoding="utf-8"))
    cases = json.loads(read("tests/fixtures/inserted_paragraphs.json"))["cases"]
    for doc_id, row in [(r["doc_id"], r) for r in rows] + [(c["doc"], c) for c in cases]:
        assert credited(row["source"]) == {address(doc_id)}, doc_id
    for name in ("tests/golden", "tests/fixtures/snapshot"):
        given = credited(read(f"{name}/README.md"))
        docs = (golden_docs() if name == "tests/golden" else read_snapshot(ROOT / name).docs)
        assert {address(d.doc_id) for d in docs} <= given


@pytest.mark.parametrize("name", ["graph_fixture", "status_cases", "pipeline_cases"])
def test_shared_cases_credit_every_text_they_quote(name):
    data = json.loads(read(f"tests/shared/{name}.json"))
    quoted = set()

    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("evidence"), dict):
                source, quote = x["evidence"]["doc_id"], x["evidence"]["quote"]
                if source.startswith("rbi:wd:"):  # a row of a list has no page that could be quoted
                    assert quote.startswith("constructed")
                else:
                    quoted.add(source)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(data)
    assert quoted
    assert {address(i) for i in quoted - {"rbi:nt:1"}} <= credited(data["source"])  # 1: made up


# ------------------------------------------------------------------ RBI's words anywhere else

RUN = 12  # this many of RBI's words in a row are an excerpt


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


@cache
def rbi_words() -> dict[tuple[str, ...], frozenset[str]]:
    """Each run of RUN words in RBI's text, and the documents that have it: those of the
    excerpts here, and of the parsed corpus where it has been built."""
    docs = [*golden_docs(), *(parse(n) for n in (*ALL, *EXTRA)), *excerpts().values()]
    if (ROOT / SNAPSHOT_DIR / "docs.jsonl").exists():
        docs += read_snapshot(ROOT / SNAPSHOT_DIR).docs
    docs += read_snapshot(ROOT / "tests" / "fixtures" / "snapshot").docs
    texts = [(doc.doc_id, p.text) for doc in docs for p in doc.paragraphs]
    for case in json.loads(read("tests/fixtures/inserted_paragraphs.json"))["cases"]:
        texts += [(case["doc"], p["text"]) for p in case["paragraphs"]]
    out: dict[tuple[str, ...], set[str]] = {}
    for doc_id, text in texts:
        w = words(text)
        for i in range(len(w) - RUN + 1):
            out.setdefault(tuple(w[i : i + RUN]), set()).add(doc_id)
    return {k: frozenset(v) for k, v in out.items()}


def uncredited(f: str, text: str) -> list[tuple[str, list[str]]]:
    """The runs of RBI's words in ``text`` with no credit for a page that has them."""
    if f.endswith(".py"):  # one string or comment over several lines
        text = re.sub(r"\n\s*#", " ", re.sub(r"[\"']\s*\n\s*[rfb]*[\"']", "", text))
    given, w, out = credited(text), words(text), []
    i = 0
    while i <= len(w) - RUN:
        docs = rbi_words().get(tuple(w[i : i + RUN]))
        if docs and not given & {address(d) for d in docs}:
            out.append((" ".join(w[i : i + RUN]), sorted(docs)))
            i += RUN
        else:
            i += 1
    return out


def test_rbi_text_in_code_and_documents_is_credited():
    found = {}
    for f in tracked():
        if f.startswith(HELD) or f in NAMES_ONLY or f.endswith((".lock", "package-lock.json")):
            continue
        if missing := uncredited(f, read(f)):
            found[f] = missing
    assert not found, "\n".join(f"{f}: {m}" for f, m in found.items())


@cache
def names() -> str:
    """The titles and numbers of the documents here, and the rows of RBI's lists. To name a
    document is not to quote it."""
    docs = [*golden_docs(), *(parse(n) for n in (*ALL, *EXTRA)), *excerpts().values()]
    rows = [html.unescape(re.sub(r"<[^>]+>", " ", read(f"tests/fixtures/rbi/{f}"))) for f in LISTINGS]
    stubs = json.loads(read("tests/shared/graph_fixture.json"))["stubs"]
    return " | ".join(" ".join(words(x)) for x in [
        *(d.title for d in docs), *(" ".join(d.refs) for d in docs), *rows, *(s["title"] for s in stubs)])


@pytest.mark.parametrize("f", [
    f for f in tracked() if f.startswith(HELD) and f not in NO_RBI_TEXT and not f.endswith(("html", "xml"))])
def test_each_excerpt_here_gives_the_address_of_a_page_that_has_it(f):
    """The cut pages give one address, their own: ``test_a_cut_page_gives_its_own_address``."""
    beside = Path(f).parent / "README.md"
    given = read(str(beside)) if f.startswith(BESIDE) and f != str(beside) else ""
    assert not [run for run in uncredited(f, f"{read(f)}\n{given}") if run[0] not in names()]


def test_an_excerpt_without_its_credit_is_found():
    rule = next(p.text for p in parse("md12951").paragraphs if p.number == "26")
    line = f'RULE = "{rule}"\n'
    assert uncredited("a.py", line)[0][1] == ["rbi:md:12951"]
    assert uncredited("a.py", f"# {credit('rbi:nt:13170')}\n{line}")  # another page's
    assert uncredited("a.py", f"# {address('rbi:md:12951')}\n{line}")  # does not say whose
    assert not uncredited("a.py", f"# {credit('rbi:md:12951')}\n{line}")
    split = 'RULE = ("' + rule[:30] + '"\n        "' + rule[30:] + '")'
    assert uncredited("a.py", split)


# ------------------------------------------------------------------ how much is kept

# characters of each page's main text (`main_text`), as fetched
WHOLE = {
    "md10563.html": 87164, "md10567.html": 120369, "md12156.html": 83190, "md12616.html": 10798,
    "md12896.html": 43522, "md12896_annex.html": 43522, "md12898.html": 10465,
    "md12938.html": 118110, "md12943_a.html": 122676, "md12943_b.html": 122676,
    "md12951.html": 83974, "md12957.html": 84655, "md12958.html": 59291, "md12965.html": 56113,
    "md13374.html": 6750, "md13502.html": 19116, "md13590.html": 33627, "md13751.html": 55722,
    "md13752.html": 6587, "md13761.html": 12974, "n12300.html": 73086, "n12620.html": 20681,
    "n12848.html": 39114, "n13170.html": 1298, "n13755.html": 2555, "n224.html": 17865,
    "n480.html": 3765, "n5084.html": 35888, "n7.html": 868, "n7203.html": 2369,
    "n7205.html": 2605, "n7392.html": 13865, "n882.html": 4757, "nt12848.html": 39114,
}
# "rbi:nt:2671" is served with a title and no text at all. No fetched copy of the other two is
# held, so how much of them this is has not been measured.
NOT_MEASURED = {"n2671.html", "md12799.html", "n13778.html"}


def test_under_half_of_each_cut_page_is_kept():
    pages = {p.name for p in RBI.glob("*.html") if re.match(r"(md|nt?)\d", p.name)}
    assert pages == set(WHOLE) | NOT_MEASURED  # a new page must be measured
    over = {f: n for f, n in WHOLE.items() if 2 * len(main_text((RBI / f).read_bytes())) >= n}
    assert not over


def test_under_half_of_a_page_is_kept_in_all_files_together():
    """Where the parsed corpus has been built: the cut pages, their parsed form and
    the excerpts, for each page the corpus has."""
    if not (ROOT / SNAPSHOT_DIR / "docs.jsonl").exists():
        pytest.skip("the parsed corpus is not in the repo: `inforce parse` writes it locally")
    whole = {d.doc_id: d for d in read_snapshot(ROOT / SNAPSHOT_DIR).docs}
    kept: dict[str, set[str]] = {}
    for doc in [*golden_docs(), *(parse(n) for n in (*ALL, *EXTRA)), *excerpts().values()]:
        kept.setdefault(doc.doc_id, set()).update(p.text for p in doc.paragraphs)
    over = {i: (sum(map(len, texts)), len(whole[i].text)) for i, texts in kept.items()
            if i in whole and 2 * sum(map(len, texts)) >= len(whole[i].text)}
    assert not over
