"""The web app's files: they hold no RBI text, and answer as the local index does without it."""

from __future__ import annotations

import dataclasses
import gzip
import json
import random
import re
import subprocess
import sys
from datetime import date
from functools import cache
from itertools import batched
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "pipeline"))

import pipeline_fixtures as px
from excerpts import excerpts

from inforce import browser_config
from inforce.cli import app
from inforce.config import load_sources
from inforce.graph import build_graph
from inforce.graph.clauses import sentences
from inforce.graph.status import Graph
from inforce.index import bundle
from inforce.index.bm25 import build_bm25, postings_bytes, read_bm25, vocab_bytes
from inforce.index.build import IndexBundle, build_index, ref_map
from inforce.index.bundle import CAP_BYTES, build_bundle, read_bundle, read_files
from inforce.index.bundle_check import BundleError, Quote, copied, sha256
from inforce.index.chunker import embedder_role
from inforce.index.dense import read_dense
from inforce.index.passages import index_text
from inforce.index.sizes import RECORD_PATH
from inforce.index.tokenize import tokenize
from inforce.models import Chunk, Stub
from inforce.pipeline.retrieve import Query, retrieve, web_retrieval_config
from inforce.store import SNAPSHOT_DIR, Snapshot, read_snapshot

SCHEMA = json.loads((ROOT / "web/src/shared/bundle-schema.json").read_text(encoding="utf-8"))
CORPUS = ROOT / SNAPSHOT_DIR
DATES = (date(2003, 1, 1), date(2025, 6, 1), date(2026, 1, 15), date(2026, 12, 22), date(2027, 1, 1),
         date(2027, 3, 1), date(2027, 4, 1), date.max)
QUESTIONS = (
    "minimum ticket size for securitisation notes",
    "which paragraphs on securitisation notes are substituted from April 2027",
    "What must a digital lending app disclose to borrowers?",
    "What is the maximum loan-to-value ratio for loans against gold jewellery?",
    "RBI/2025-26/36", "DOR.CRE.REC.69/07.10.002/2024-25 gold loans", "zzzz",
)


@dataclasses.dataclass(frozen=True)
class Source:
    name: str
    folder: Path

    @cache  # noqa: B019  (two of them, for the whole run)
    def snap(self):
        return read_snapshot(self.folder)

    @cache  # noqa: B019
    def graph(self):
        return Graph(self.snap())

    @cache  # noqa: B019
    def index(self):
        return px.index() if self.name == "fixture" else build_index(self.snap())

    def write(self, out, **kw):
        sources = kw.pop("sources", load_sources())
        return build_bundle(self.snap(), self.graph(), self.index(), sources, out, **kw)


class Amended(Source):
    """The committed excerpts of amendments and of what they amend, with made-up links and stubs,
    so that every fact the files carry decides something. Passages are five paragraphs each, and
    the vectors are random."""

    @cache  # noqa: B019
    def snap(self):
        docs = []
        for d in excerpts().values():  # numbered on from 1, as a whole page is
            paras = [dataclasses.replace(p, ordinal=n, para_id=f"{d.doc_id}/{n:04d}")
                     for n, p in enumerate(d.paragraphs, 1)]
            docs.append(dataclasses.replace(d, paragraphs=paras))
        snap = Snapshot(docs=docs)
        snap.edges = build_graph(snap, [], previous=[]).edges
        md = snap.doc("rbi:md:12942")

        def stub(i, **kw):
            return Stub(i, **{"source": "ref", "ref": None, "title": "", "date": None,
                              "department": None, "page_id": None, **kw})
        snap.stubs += [
            stub("rbi:nt:12942", source="wd_dor", title=md.title, date=date(2024, 5, 1)),
            stub("rbi:ref:RBI/2010-11/901", ref="RBI/2010-11/901", date=date(2010, 7, 1),
                 dates_differ=True),
            stub("rbi:md:99901", source="link", date=date(2026, 5, 1), updated=True,
                 listed_on=date(2026, 6, 1)),
            stub("rbi:ref:RBI/2010-11/902", ref="RBI/2010-11/902", date=date(2010, 7, 2)),
            stub("rbi:nt:99903", source="wd_dor", date=date(2010, 7, 3)),
        ]
        snap.edges += [
            px.constructed_edge("REFERS_TO", "rbi:md:12939", "rbi:md:99901", None),
            dataclasses.replace(
                px.constructed_edge("REPEALS", "rbi:md:12939", "rbi:ref:RBI/2010-11/902",
                                    date(2026, 6, 1)), deemed_until=date(2026, 6, 1)),
            # amendments that end after they have taken effect
            *(px.constructed_edge("REPEALS", "rbi:md:12939", f"rbi:nt:{n}", date(2027, 3, 1))
              for n in (1173, 13379, 13493, 13494, 13567, 13575)),
        ]
        return snap

    @cache  # noqa: B019
    def index(self):
        snap = self.snap()
        chunks = [
            Chunk(f"{d.doc_id}#{n:04d}", d.doc_id, n, [p.para_id for p in own],
                  d.text[own[0].start : own[-1].end], own[0].start, own[-1].end, 0, d.title)
            for d in sorted(snap.docs, key=lambda d: d.doc_id)
            for n, own in enumerate(batched(d.paragraphs, 5), 1)]
        texts = [index_text(c, "breadcrumb") for c in chunks]
        bm25 = build_bm25(texts)
        codes = np.random.default_rng(0).integers(-127, 128, (len(chunks), 384)).astype(np.int8)
        return IndexBundle(
            variant="breadcrumb", chunks=chunks, texts=texts, reads=[], bm25=bm25,
            idf={}, codes=codes, scales=np.full(len(chunks), 0.01, np.float32),
            embedder=px.index().embedder, reranker=None, colbert=None, refs=ref_map(snap))


FIXTURE = Source("fixture", px.SNAPSHOT)
SOURCES = [FIXTURE, Amended("amended", px.SNAPSHOT), Source("corpus", CORPUS)]


@pytest.fixture(scope="module", params=SOURCES, ids=lambda s: s.name)
def source(request):
    if not (request.param.folder / "edges.jsonl").exists():
        pytest.skip("the parsed corpus is not in the repo: `inforce parse` writes it locally")
    return request.param


@pytest.fixture(scope="module")
def built(source, tmp_path_factory):
    out = tmp_path_factory.mktemp("bundle") / source.name
    source.write(out)
    return out


@pytest.fixture(scope="module")
def read(source, built):
    return read_bundle(built, source.index().embedder)


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    out = tmp_path_factory.mktemp("small") / "bundle"
    FIXTURE.write(out)
    return out


def raw_files(folder: Path) -> dict[str, bytes]:
    """The unpacked files by name, as the word check takes them."""
    manifest, raw = read_files(folder)
    return {f"{k}.{manifest['files'][k]['path'].rsplit('.', 1)[1]}": v for k, v in raw.items()}


def every_file(folder: Path) -> dict[str, bytes]:
    return {**raw_files(folder), "manifest.json": (folder / "manifest.json").read_bytes()}


# ------------------------------------------------------------------ the files


def test_two_builds_are_identical(source, built, tmp_path):
    source.write(tmp_path / "again")
    first, second = ({p.name: p.read_bytes() for p in d.iterdir()}
                     for d in (built, tmp_path / "again"))
    assert first == second


def test_every_file_fits_the_schema(built):
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    manifest = json.loads((built / "manifest.json").read_bytes())
    jsonschema.validate(manifest, SCHEMA)
    for name, data in raw_files(built).items():
        stem, ext = name.rsplit(".", 1)
        if ext == "json":
            jsonschema.validate(
                json.loads(data), {"$ref": f"#/$defs/{stem}", "$defs": SCHEMA["$defs"]})


def test_names_hashes_and_nothing_else_in_the_folder(built):
    manifest = json.loads((built / "manifest.json").read_bytes())
    listed = {f["path"] for f in manifest["files"].values()}
    assert {p.name for p in built.iterdir()} == {"manifest.json", *listed}
    for stem, f in manifest["files"].items():
        assert f["path"].startswith(f"{stem}.{f['sha256'][:12]}.")
        assert (f["encoding"] == "gzip") == f["path"].endswith(".bin")
        assert ((built / f["path"]).read_bytes()[:2] == b"\x1f\x8b") == f["path"].endswith(".bin")


def test_the_arrays_come_back(source, built):
    raw = raw_files(built)
    idx = source.index()
    got = read_bm25(raw["bm25.bin"], raw["bm25-vocab.json"])
    assert got.vocab == idx.bm25.vocab
    for name in ("idf", "offsets", "doc_ids", "counts", "lengths", "scores"):
        assert np.array_equal(getattr(got, name), getattr(idx.bm25, name)), name
    codes, scales = read_dense(raw["dense.bin"])
    assert np.array_equal(codes, idx.codes)
    assert np.array_equal(scales, idx.scales)


def test_packing_leaves_no_time(small):
    for p in small.glob("*.bin"):
        assert p.read_bytes()[4:8] == bytes(4), p.name  # the header's time


def test_a_browser_can_unpack_them(built):
    run = subprocess.run(["node", str(ROOT / "tests/node/bundle.mjs"), str(built)],
                         capture_output=True, text=True, check=True)
    manifest = json.loads((built / "manifest.json").read_bytes())
    assert json.loads(run.stdout) == {k: f["raw_sha256"] for k, f in manifest["files"].items()}


def test_size(source, built):
    total = sum(len(gzip.compress(data, 9, mtime=0)) for data in raw_files(built).values())
    assert total <= CAP_BYTES
    if source.name == "corpus":
        assert total > 1_000_000  # it is the whole corpus
    # with the embedder, the runtime and the page's code as the browser spike measured them
    record = json.loads(RECORD_PATH.read_text(encoding="utf-8"))
    for backend in browser_config.BACKENDS:
        parts = browser_config.download_parts(record, backend, embedder_role())
        (_, embedder), (reranker, _) = parts["models"]
        assert reranker.startswith("reranker")
        visit = embedder + parts["runtime"] + parts["page_js"] + total
        assert visit <= browser_config.CAP_BYTES


def test_too_large_a_bundle_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(bundle, "CAP_BYTES", 1000)
    with pytest.raises(BundleError, match="over 1000"):
        FIXTURE.write(tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_the_manifest_says_what_the_search_is(built):
    got = json.loads((built / "manifest.json").read_bytes())
    cfg = web_retrieval_config()
    assert cfg.rerank_depth is None and not cfg.late_interaction
    assert got["retrieval"] == {
        "method": "keyword search and vector search, joined by rank", "variant": "breadcrumb",
        "bm25_k": 50, "dense_k": 50, "rrf_k": 60, "final_k": 8, "eval_k": 10, "superseded_k": 3,
        "reranker": False, "late_interaction": False, "highlight": False, "out_of_scope": False}
    assert set(got["models"]) == {"embedder"}


def test_no_time_and_no_commit(small):
    text = (small / "manifest.json").read_text(encoding="utf-8")
    assert not re.search(r"\d{4}-\d{2}-\d{2}|\d{2}:\d{2}:\d{2}", text)
    known = json.dumps(json.loads(text)["models"])
    rest = {x for x in re.findall(r"\b[0-9a-f]{40}\b", text) if x not in known}
    assert not rest


def test_a_damaged_file_is_refused(small, tmp_path):
    for p in small.iterdir():
        (tmp_path / p.name).write_bytes(p.read_bytes())
    path = next(tmp_path.glob("dense.*"))
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(BundleError, match="dense"):
        read_files(tmp_path)
    path.unlink()
    with pytest.raises(BundleError, match="cannot be read"):
        read_files(tmp_path)


def test_only_a_bundle_is_replaced(small, tmp_path):
    (tmp_path / "mine.txt").write_text("keep")
    with pytest.raises(BundleError, match="something other"):
        FIXTURE.write(tmp_path)
    assert (tmp_path / "mine.txt").read_text() == "keep"
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "manifest.json").write_text("{}")
    (tmp_path / "old" / "chunks.000000000000.json").write_text("[]")
    FIXTURE.write(tmp_path / "old")
    assert {p.name for p in (tmp_path / "old").iterdir()} == {p.name for p in small.iterdir()}


# ------------------------------------------------------------------ RBI's text and addresses


def test_no_words_of_rbi(source, built):
    assert copied(every_file(built), source.snap()) == []


def test_only_known_fields_hold_text(built):
    """No field for a passage, a breadcrumb, a heading or a quote of the evidence."""
    raw = raw_files(built)
    assert {k for row in json.loads(raw["chunks.json"]) for k in row} == {
        "id", "doc", "first", "last"}
    graph = json.loads(raw["graph.json"])
    assert {k for p in graph["paragraphs"].values() for k in p} == {"numbers", "rules"}
    assert all(len(n) <= 12 for p in graph["paragraphs"].values() for n in p["numbers"] if n)
    assert {k for e in graph["edges"] for k in e["evidence"]} == {
        "doc_id", "para_id", "chunk_id", "anchor", "matched_by"}
    assert not any("title" in s for s in json.loads(raw["stubs.json"]))
    assert json.loads(raw["quotes.json"]) == []


def test_the_order_of_words_leaves_no_trace(source):
    """The keyword files of passages with their words shuffled are the same, byte for byte."""
    rng = random.Random(0)
    texts, shuffled = [], []
    for text in source.index().texts:
        own = tokenize(text)
        texts.append(" ".join(own))
        rng.shuffle(own)
        shuffled.append(" ".join(own))
    assert texts != shuffled
    a, b = build_bm25(texts), build_bm25(shuffled)
    assert postings_bytes(a) == postings_bytes(b) == postings_bytes(source.index().bm25)
    assert vocab_bytes(a) == vocab_bytes(b) == vocab_bytes(source.index().bm25)


def test_addresses_are_not_links_unless_the_flag_is_on(small, tmp_path):
    docs = json.loads(raw_files(small)["docs.json"])
    assert not any("url" in d for d in docs)
    assert all(d["address"].startswith("www.rbi.org.in/Scripts/") for d in docs)
    every = b"".join([*raw_files(small).values(), (small / "manifest.json").read_bytes()])
    assert b"://www.rbi" not in every and b"rbidocs" not in every

    held = load_sources()
    on = dataclasses.replace(held, rbi=dataclasses.replace(held.rbi, deepLinks=True))
    FIXTURE.write(tmp_path / "on", sources=on)
    docs = {d["id"]: d for d in json.loads(raw_files(tmp_path / "on")["docs.json"])}
    base = "https://www.rbi.org.in/Scripts/"
    assert docs["rbi:md:12951"]["url"] == f"{base}BS_ViewMasDirections.aspx?id=12951"
    assert docs["rbi:nt:13755"]["url"].startswith(f"{base}NotificationUser.aspx?Id=13755")


def test_a_source_that_may_not_be_shown_is_refused(tmp_path):
    held = load_sources()
    off = dataclasses.replace(held, rbi=dataclasses.replace(held.rbi, redistribute=False))
    with pytest.raises(BundleError, match="redistribute"):
        FIXTURE.write(tmp_path / "off", sources=off)


def test_quotes_are_checked_and_written(tmp_path):
    """One that breaks no limit is written; one that does stops the build."""
    source = SOURCES[1]
    doc = max(source.snap().docs, key=lambda d: len(d.text))
    p, text = next((p, p.text[a:b]) for p in doc.paragraphs for a, b in sentences(p.text)
                   if 8 <= len(p.text[a:b].split()) <= 20)
    good = Quote("q1", doc.doc_id, p.para_id, sha256(p.text.encode("utf-8")), text)
    got = source.write(tmp_path / "out", quotes=[good])
    assert got["counts"]["quotes"] == 1
    assert json.loads(raw_files(tmp_path / "out")["quotes.json"]) == [good.to_dict()]
    with pytest.raises(BundleError, match="quotes: q1"):
        source.write(tmp_path / "bad", quotes=[dataclasses.replace(good, text=text[:-3])])


def test_a_document_with_paragraphs_left_out_is_refused(tmp_path):
    """Their ids would be read wrongly: the files give numbers by place."""
    snap = FIXTURE.snap()
    doc = snap.docs[0]
    cut = dataclasses.replace(snap, docs=[
        dataclasses.replace(doc, paragraphs=doc.paragraphs[1:]), *snap.docs[1:]])
    with pytest.raises(BundleError, match="not numbered from 1"):
        build_bundle(cut, Graph(cut), FIXTURE.index(), load_sources(), tmp_path / "out")


def test_no_sebi(built):
    assert not any(b"sebi:" in data for data in raw_files(built).values())


def test_an_evaluation_file_goes_in_and_is_checked(tmp_path):
    path = tmp_path / "web_eval.json"
    path.write_text('{"questions": 20}')
    got = FIXTURE.write(tmp_path / "out", eval_json=path)
    assert "eval" in got["files"]
    jsonschema.validate(got, SCHEMA)
    assert json.loads(raw_files(tmp_path / "out")["eval.json"]) == {"questions": 20}

    long = max(FIXTURE.snap().doc("rbi:md:12951").paragraphs, key=lambda p: len(p.text))
    path.write_text(json.dumps({"answer": long.text}))
    with pytest.raises(BundleError, match="words from RBI's pages: eval.json.answer"):
        FIXTURE.write(tmp_path / "bad", eval_json=path)
    assert not (tmp_path / "bad").exists()


# ------------------------------------------------------------------ the same answers


def test_the_graph_says_the_same(source, read):
    here, web = source.graph(), read[1]
    nodes = [*web.docs, *web.stubs]
    assert set(web.docs) == set(here.docs)
    paragraphs = [p.para_id for d in here.docs.values() for p in d.paragraphs]
    assert [p.para_id for i in here.docs for p in web.docs[i].paragraphs] == paragraphs
    if source.name == "corpus":  # all that change, and some of the rest
        paragraphs = [*here.paragraph_changes, *paragraphs[::25]]
    assert web.paragraph_changes == here.paragraph_changes
    assert {i: web.wording_date(i) for i in web.docs} == {i: here.wording_date(i) for i in web.docs}
    adds = {e.edge_id: here.only_adds(e) for e in source.snap().edges if e.type == "AMENDS"}
    assert {i: a for i, a in web.adds.items() if i in adds} == adds
    if source.name == "amended":  # the made-up cases are there
        assert any(adds.values()) and web.numbered_twice()
        assert any(c.by_ended for cs in web.paragraph_changes.values() for c in cs)
        assert any(a.ended for i in web.docs for a in web.document_amendments(i, date.max))
    for on in DATES:
        for audience in (None, "nbfc"):
            for n in (*nodes, *paragraphs):
                assert web.status_on(n, on, audience) == here.status_on(n, on, audience), (n, on)
        for n in nodes:
            assert web.document_amendments(n, on) == here.document_amendments(n, on), (n, on)
        for n in (*nodes, *paragraphs):
            assert ([e.edge_id for e in web.successor_edges(n, on)]
                    == [e.edge_id for e in here.successor_edges(n, on)]), (n, on)
    for n in (*nodes, *paragraphs):
        assert ([(e.edge_id, web.doc_of(e.dst)) for e in web.references(n)]
                == [(e.edge_id, here.doc_of(e.dst)) for e in here.references(n)]), n


def test_stubs_left_out_are_only_those_nothing_leads_to(source, read, built):
    here, web = source.graph(), read[1]
    out = {i for i in here.stubs if here.resolve(i) == i} - set(web.stubs)
    assert json.loads((built / "manifest.json").read_bytes())["counts"]["stubs_left_out"] == len(out)
    named = {here.doc_of(i) for ids in source.index().refs.values() for i in ids}
    assert not out & named
    assert not out & {i for pair in web.numbered_twice() for i in pair}
    for e in source.snap().edges:
        if e.type != "WITHDRAWN_BY" and here.resolve(e.dst) is not None:
            assert here.doc_of(e.dst) not in out, e.edge_id


def answer(q: Query, idx, graph) -> dict:
    """The result, less what an index without text cannot have."""
    got = retrieve(q, web_retrieval_config(), idx, graph, {}).to_dict(ms=False)
    for name in ("in_force", "upcoming", "superseded"):
        for hit in got[name]:
            hit["highlight"] = None
    for span in got["trace"]["spans"]:
        span["cache_hit"] = None
    return got


@pytest.mark.parametrize("on", [d for d in DATES if d != date.max], ids=str)
def test_search_gives_the_same_hits(source, read, on):
    for text in QUESTIONS:
        for entity in (None, "nbfc"):
            q = Query(text, on, entity)
            want = answer(q, source.index(), source.graph())
            assert answer(q, *read) == want, (text, entity)


def test_the_hits_compared_have_what_the_app_must_show(small):
    """That the comparison above is not one of empty lists."""
    idx, graph = read_bundle(small, FIXTURE.index().embedder)
    got = [answer(Query(t, on), idx, graph) for t in QUESTIONS for on in DATES[:-1]]
    hits = [h for r in got for name in ("in_force", "upcoming", "superseded") for h in r[name]]
    assert any(h["paragraphs"] for h in hits)
    kinds = {a["kind"] for h in hits for a in h["attached"] if a["chunk_id"]}
    assert {"amended_by", "replaced_by"} <= kinds
    assert all(a["status"]["status"] for h in hits for a in h["attached"])
    assert all(h["highlight"] is None for h in hits)


# ------------------------------------------------------------------ the command


def test_command(tmp_path):
    out = tmp_path / "bundle"
    args = ["bundle", "build", "--snapshot", str(px.SNAPSHOT), "--out", str(out)]
    run = CliRunner().invoke(app, args)
    assert run.exit_code == 0, run.output
    said = json.loads(run.stdout)
    assert said["index_hash"] == json.loads((out / "manifest.json").read_bytes())["index_hash"]
    assert set(said["files"]) == set(json.loads((out / "manifest.json").read_bytes())["files"])

    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "x").write_text("x")
    run = CliRunner().invoke(app, [*args[:-1], str(tmp_path / "other")])
    assert run.exit_code == 1 and "nothing written" in run.output
    run = CliRunner().invoke(app, [*args[:3], str(tmp_path / "none"), *args[4:]])
    assert run.exit_code == 1 and "inforce parse" in run.output
