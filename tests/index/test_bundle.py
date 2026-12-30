"""The web app's files: they hold no RBI text, and answer as the local index does without it."""

from __future__ import annotations

import dataclasses
import gzip
import json
import re
import shutil
import subprocess
import sys
from bisect import bisect_right
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import jsonschema
import numpy as np
import pytest
from typer.testing import CliRunner

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests" / d) for d in ("pipeline", "index")]

from bundle_sources import FIXTURE, REFUSED, SOURCES, WAITING, WORDS

from inforce import browser_config
from inforce.cli import app
from inforce.config import load_sources
from inforce.graph.clauses import sentences
from inforce.graph.cover import encloses
from inforce.graph.signpost import SUPERVISION_LIST, signpost
from inforce.graph.stamp import parsed, stamp
from inforce.graph.status import Graph
from inforce.graph.updates import updates
from inforce.index import bundle
from inforce.index.bundle import CAP_BYTES, build_bundle, read_bundle, read_files
from inforce.index.bundle_check import BundleError, Quote, copied, sha256, words
from inforce.index.chunker import embedder_role
from inforce.index.dense import read_dense
from inforce.index.sizes import RECORD_PATH
from inforce.index.timeline import timeline
from inforce.models import UnreadDoc
from inforce.pipeline.retrieve import Query, retrieve, web_retrieval_config
from inforce.store import (
    read_snapshot,
    write_edges,
    write_graph,
    write_snapshot,
)

SCHEMA = json.loads((ROOT / "web/src/shared/bundle-schema.json").read_text(encoding="utf-8"))
DATES = (date(2003, 1, 1), date(2023, 7, 1), date(2025, 6, 1), date(2025, 11, 27), date(2026, 1, 15),
         date(2026, 12, 22), date(2027, 1, 1), date(2027, 3, 1), date(2027, 4, 1), date.max)
QUESTIONS = (
    "minimum ticket size for securitisation notes",
    "which paragraphs on securitisation notes are substituted from April 2027",
    "What must a digital lending app disclose to borrowers?",
    "What is the maximum loan-to-value ratio for loans against gold jewellery?",
    "RBI/2025-26/36", "DOR.CRE.REC.69/07.10.002/2024-25 gold loans", "zzzz",
)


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


def test_the_numbers_over_the_years_are_those_of_every_day(source, built):
    """The page draws them. They are of every circular known, also of those the files leave out, so
    the app cannot work them out for itself."""
    snap, graph = source.snap(), source.graph()
    line = json.loads(raw_files(built)["timeline.json"])
    known = [i for i in (*graph.docs, *graph.stubs) if graph.resolve(i) == i]
    counts = json.loads((built / "manifest.json").read_bytes())["counts"]
    assert line["known"] == len(known) == sum(
        counts[k] for k in ("documents", "stubs", "stubs_left_out"))
    days = [date.fromisoformat(d) for d in line["days"]]
    assert days == sorted(set(days)) and len(days) == len(line["in_force"]) == len(line["unknown"])

    said = {d for e in snap.edges for d in (e.effective, e.observed, e.deemed_until) if d}
    said |= {d for x in snap.docs for d in (x.issued, x.effective, x.version_date) if d}
    said |= {x.day for x in graph.firsts.values() if x.day}
    said |= {date(year, 7, 1) for year in range(days[0].year, days[-1].year + 1)}
    if source.name != "corpus":  # there it would take minutes, and every date on a link is enough
        said |= {d for x in snap.stubs for d in (x.date, x.listed_on) if d}
    asked = sorted({min(days), *days[1::len(days) // 5 + 1], *(
        d + timedelta(n) for d in said for n in (-1, 0, 1))})
    for on in (d for d in asked if d >= days[0]):
        held = Counter(graph.status_on(i, on).status for i in known)
        row = bisect_right(days, on) - 1
        assert (line["in_force"][row], line["unknown"][row]) == (
            held["in_force"], held["unknown"]), on
    earlier = {graph.status_on(i, days[0] - timedelta(1)).status for i in known}
    assert earlier <= {"not_yet_effective", "unknown"}, "something held before the first day"

    ended = Counter(e.effective.isoformat() for e in snap.edges
                    if e.type == "WITHDRAWN_BY" and e.effective and graph.resolve(e.dst) in known)
    assert {x["day"]: x["circulars"] for x in line["withdrawn"]} == ended
    assert line["withdrawn"] == sorted(line["withdrawn"], key=lambda x: x["day"])
    # RBI's own number stands beside ours, on the day of the notice that gives it and only there
    assert {x["day"]: x["rbi_count"] for x in line["withdrawn"] if "rbi_count" in x} == (
        {"2025-11-28": 9445} if graph.docs.get("rbi:nt:13170") else {})


def test_rbis_own_count_is_the_one_its_notice_gives():
    """Not a number written here: another notice gives another one, and one without a number none."""
    snap = FIXTURE.snap()
    notice = snap.doc("rbi:nt:13170")

    def said(change):
        paras = [dataclasses.replace(p, text=change(p.text)) for p in notice.paragraphs]
        docs = [dataclasses.replace(d, paragraphs=paras) if d is notice else d for d in snap.docs]
        changed = dataclasses.replace(snap, docs=docs)
        rows = timeline(changed, Graph(changed))["withdrawn"]
        return {x["day"]: x.get("rbi_count", "none") for x in rows}

    assert said(lambda t: t) == {"2025-11-28": 9445, "2026-01-01": "none"}
    assert said(lambda t: t.replace("9445", "1,234"))["2025-11-28"] == 1234
    assert said(lambda t: t.replace("9445", "Some"))["2025-11-28"] == "none"


def test_the_files_say_from_which_day_they_are(source, built):
    """What RBI has published since is not in them, and the page has to say so. If its lists were
    read on different days, the first one counts."""
    said = json.loads(raw_files(built)["timeline.json"])["as_of"]
    assert said == {"amended": None}.get(source.name, "2026-12-22")
    snap = FIXTURE.snap()
    for days, expected in (((3, 1, None, 2), "2026-12-01"), ((None,), None), ((), None)):
        lists = [dataclasses.replace(snap.lists[0], list_id=str(n),
                                     fetched_on=date(2026, 12, d) if d else None)
                 for n, d in enumerate(days)]
        assert timeline(dataclasses.replace(snap, lists=lists), FIXTURE.graph())["as_of"] == expected


def test_the_files_say_what_begins_later_and_what_rbi_changed(source, built, read):
    """The page can't read either of them in the graph. A rule without them has no such field."""
    snap, graph = source.snap(), source.graph()
    raw = raw_files(built)
    rows = {d["id"]: d for name in ("docs.json", "stubs.json") for d in json.loads(raw[name])}
    later, changed = {i: x for i, x in graph.later.items() if i in rows}, updates(snap, graph)
    assert {i for i, d in rows.items() if "later" in d} == set(later)
    assert {i for i, d in rows.items() if "updates" in d} == set(changed)
    for i, found in later.items():
        assert rows[i]["later"] == [
            {k: v for k, v in (("group", x.group), ("part", x.part), ("by", x.said_in)) if v}
            | {"from": x.day.isoformat()} for x in found]
    for i, days in changed.items():
        assert rows[i]["updates"] == [d.isoformat() for d in days]
    assert read[1].later == later
    if source.name == "corpus":
        assert rows["rbi:md:13751"]["later"] == [{"group": "small operators", "from": "2028-04-01"}]
        assert rows["rbi:nt:12888"]["later"] == [{
            "group": "firms that chose no earlier day", "from": "2026-01-01", "by": "rbi:md:12952"}]
        assert {"rbi:md:12939", "rbi:md:12156"} <= set(changed)


def test_the_files_say_how_a_rule_begins_if_its_page_alone_does_not(source, built, read):
    """And how long after its issue one may begin whose page nobody here has read."""
    graph, raw = source.graph(), raw_files(built)
    rows = {d["id"]: d for name in ("docs.json", "stubs.json") for d in json.loads(raw[name])}
    firsts = {i: x for i, x in graph.firsts.items() if i in rows}
    assert {i for i, d in rows.items() if "begins" in d} == set(firsts)
    for i, x in firsts.items():
        day = x.day.isoformat() if x.day else None
        assert rows[i]["begins"] == {
            k: v for k, v in (("from", day), ("with", x.event), ("by", x.said_in)) if v}
    assert read[1].firsts == firsts
    assert json.loads(raw["graph.json"])["wait"] == dataclasses.asdict(graph.wait)
    assert read[1].wait == graph.wait
    if source.name == "amended":
        assert len(firsts) == 3 and set(graph.later) <= set(rows)
    for i in rows:
        for on in DATES:
            assert read[1].may_begin_later(i, on) == graph.may_begin_later(i, on), (i, on)


def test_the_files_say_of_which_rules_a_firm_may_choose_an_earlier_day(source, built, read):
    graph = source.graph()
    rows = {d["id"]: d for d in json.loads(raw_files(built)["docs.json"])}
    assert {i: d["early"] for i, d in rows.items() if "early" in d} == {
        i: {"along": x.along} if x.along else {} for i, x in graph.early.items()}
    assert read[1].early == graph.early
    if source.name != "fixture":
        assert max(d["early"].get("along", "") for d in rows.values() if "early" in d).startswith("rbi:nt:")


def test_the_files_have_the_search_words_as_they_were_given(source, built):
    rows = {d["id"]: d for d in json.loads(raw_files(built)["docs.json"])}
    assert {i: d["search_words"] for i, d in rows.items() if "search_words" in d} == WORDS.get(source.name, {})


def test_search_words_that_the_rule_does_not_have_stop_the_build(tmp_path):
    words = {"rbi:md:12957": [*WORDS["fixture"]["rbi:md:12957"], "penal charges"]}
    with pytest.raises(BundleError, match="rbi:md:12957: no paragraph has 'penal charges'"):
        FIXTURE.write(tmp_path / "out", search_words=words)
    assert not (tmp_path / "out").exists()


def test_a_heading_cut_into_search_words_stops_the_build(tmp_path):
    """Each entry has four words of the page at most, and together they are its text again."""
    text = next(p.text for p in FIXTURE.graph().docs["rbi:nt:12848"].paragraphs if len(words(p.text)) > 24)
    cut = [" ".join(words(text)[n:n + 4]) for n in range(0, 24, 4)]
    with pytest.raises(BundleError, match=r"runs of 8 words from RBI's pages: docs\.json\[\]\.search_words"):
        FIXTURE.write(tmp_path / "out", search_words={"rbi:nt:12848": cut})


def test_the_files_say_where_to_look_for_what_took_the_place_of_a_rule(source, built):
    """That rests on titles too. Only of rules that the files have."""
    raw, sign = raw_files(built), signpost(source.graph())
    rows = {d["id"] for name in ("docs.json", "stubs.json") for d in json.loads(raw[name])}
    said = json.loads(raw["graph.json"])["signpost"]
    if sign is None:
        assert said is None and source.name != "corpus"
        return
    assert said == {"list": SUPERVISION_LIST, "day": sign.day.isoformat(),
                    "only": {i: day.isoformat() for i, day in sorted(sign.only.items()) if i in rows}}
    if source.name == "corpus":
        assert said["day"] == "2026-07-31" and len(set(said["only"].values())) == 2


def test_the_files_say_which_pages_give_a_text_that_is_not_on_them(source, built, read):
    rows = json.loads(raw_files(built)["docs.json"])
    gives = {d.doc_id: kind for d in source.snap().docs if (kind := encloses(d)) is not None}
    assert {d["id"] for d in rows if "cover" in d} == {i for i, kind in gives.items() if kind == "cover"}
    assert {d["id"] for d in rows if "encloses" in d} == {i for i, kind in gives.items() if kind == "letter"}
    assert read[1].covers == gives
    assert all(d.get("cover", True) is True and d.get("encloses", True) is True for d in rows)
    if source.name == "corpus":
        assert Counter(gives.values()) == {"cover": 4, "letter": 3}


def test_the_files_say_what_ended_or_was_taken_in_at_most_in_part(source, built, read):
    graph, said = source.graph(), json.loads(raw_files(built)["graph.json"])
    part = {e["id"] for e in said["edges"] if "in_part" in e}
    assert part == {e.edge_id for e in source.snap().edges if graph.maybe_in_part(e)} == read[1].in_part
    assert said["taken_in_part"] == graph.partly_taken_in == read[1].partly_taken_in
    if source.name == "corpus":
        assert Counter(e["src"] for e in said["edges"] if "in_part" in e) == {"rbi:nt:10622": 13, "rbi:nt:10621": 1}
        assert len(said["taken_in_part"]) == 8 and {x for by in said["taken_in_part"].values() for x in by} == {"rbi:md:12156"}


def test_a_number_that_a_list_gives_with_a_wrong_link_is_in_no_file(source, built):
    if source.name == "corpus":
        assert b"DBR.LEG.BC.25." not in raw_files(built)["refs.json"]
        assert "DNBR(PD)CC.NO.045/03.10.119/2015-16" in json.loads(raw_files(built)["refs.json"])


def test_the_files_say_by_which_number_a_list_has_a_rule(source, built, read):
    """Only of rules that the files have, and only where the list has none of the rule's own numbers."""
    raw, graph = raw_files(built), source.graph()
    rows = {d["id"] for name in ("docs.json", "stubs.json") for d in json.loads(raw[name])}
    named = {k: v for k, v in graph.listed_as.items() if k[1] in rows}
    said = json.loads(raw["graph.json"])["listed_as"]
    assert {(source_id, i): refs for source_id, x in said.items() for i, refs in x.items()} == named == read[1].listed_as
    if source.name == "corpus":
        # one more is known by number only, and no file has it
        assert {k: len(v) for k, v in said.items()} == {"rbi:list:wd_dos": 14, "rbi:nt:13170": 47}
        assert said["rbi:list:wd_dos"]["rbi:nt:9180"] == ["DNBS(PD).277/PCGM(KKV)/2014-15"]


def test_the_files_say_from_when_it_is_open_if_a_rule_still_applied(source, built, read):
    """That rests on titles, and those of documents that we do not hold are in no file."""
    graph = source.graph()
    files = raw_files(built)
    rows = [d for name in ("docs.json", "stubs.json") for d in json.loads(files[name])]
    days = {d["id"]: graph.question_from[d["id"]] for d in rows if d["id"] in graph.question_from}
    assert {d["id"]: d["question_from"] for d in rows if "question_from" in d} == {
        i: day.isoformat() for i, day in days.items()}
    assert read[1].question_from == days
    assert bool(days) == (source.name != "amended")  # that one lacks the notice


def test_names_hashes_and_nothing_else_in_the_folder(built):
    manifest = json.loads((built / "manifest.json").read_bytes())
    listed = {f["path"] for f in manifest["files"].values()}
    assert {p.name for p in built.iterdir()} == {"manifest.json", *listed}
    for stem, f in manifest["files"].items():
        assert f["path"].startswith(f"{stem}.{f['sha256'][:12]}.")
        assert (f["encoding"] == "gzip") == f["path"].endswith(".bin")
        assert ((built / f["path"]).read_bytes()[:2] == b"\x1f\x8b") == f["path"].endswith(".bin")


def test_the_vectors_come_back(source, built):
    codes, scales = read_dense(raw_files(built)["dense.bin"])
    assert np.array_equal(codes, source.index().codes)
    assert np.array_equal(scales, source.index().scales)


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


def test_the_cap_is_on_all_files_packed(small, tmp_path, monkeypatch):
    total = sum(len(gzip.compress(data, 9, mtime=0)) for data in raw_files(small).values())
    monkeypatch.setattr(bundle, "CAP_BYTES", total)
    FIXTURE.write(tmp_path / "at")
    monkeypatch.setattr(bundle, "CAP_BYTES", total - 1)
    with pytest.raises(BundleError, match=f"are {total} bytes with gzip"):
        FIXTURE.write(tmp_path / "over")


def test_the_manifest_says_what_the_search_is(built):
    got = json.loads((built / "manifest.json").read_bytes())
    cfg = web_retrieval_config()
    assert cfg.rerank_depth is None and not (cfg.late_interaction or cfg.bm25)
    assert got["retrieval"] == {
        "method": "vector search", "keywords": False, "variant": "breadcrumb",
        "dense_k": 50, "final_k": 8, "eval_k": 10, "superseded_k": 3,
        "reranker": False, "late_interaction": False, "highlight": False, "out_of_scope": False}
    assert set(got["models"]) == {"embedder"}


def test_no_time_and_no_commit(small):
    text = (small / "manifest.json").read_text(encoding="utf-8")
    assert not re.search(r"\d{4}-\d{2}-\d{2}|\d{2}:\d{2}:\d{2}", text)
    known = json.dumps(json.loads(text)["models"])
    rest = {x for x in re.findall(r"\b[0-9a-f]{40}\b", text) if x not in known}
    assert not rest


def copy(folder: Path, out: Path) -> Path:
    out.mkdir(exist_ok=True)
    for p in folder.iterdir():
        (out / p.name).write_bytes(p.read_bytes())
    return out


def sign(folder: Path, change) -> None:
    """Change the manifest, and give it the hash that then fits."""
    path = folder / "manifest.json"
    manifest = json.loads(path.read_bytes())
    change(manifest)
    manifest["index_hash"] = bundle.index_hash(manifest)
    path.write_text(json.dumps(manifest))


def put(folder: Path, stem: str, raw: bytes, whole: bool = True) -> None:
    """Put ``raw`` in the place of a file, with a manifest that fits it; not ``whole``: that
    still has the hash of what the old one unpacked to."""
    def change(manifest):
        f = manifest["files"][stem]
        (folder / f["path"]).unlink()
        body = gzip.compress(raw, 9, mtime=0) if f["encoding"] else raw
        f.update(path=f"{stem}.{sha256(body)[:12]}.{f['path'].rsplit('.', 1)[1]}",
                 bytes=len(body), sha256=sha256(body))
        if whole:
            f.update(raw_bytes=len(raw), raw_sha256=sha256(raw))
        (folder / f["path"]).write_bytes(body)
    sign(folder, change)


def refused(folder: Path, match: str, reader=read_files, **kw) -> None:
    with pytest.raises(BundleError, match=match):
        reader(folder, **kw)


def test_a_damaged_file_is_refused(small, tmp_path):
    path = next(copy(small, tmp_path / "a").glob("dense.*"))
    path.write_bytes(path.read_bytes()[:-1])
    refused(tmp_path / "a", "is not the file")
    path.unlink()
    refused(tmp_path / "a", "cannot be read")


def test_one_changed_byte_is_refused(small, tmp_path):
    """A date moved by a day: as long as before, and good JSON."""
    path = next(copy(small, tmp_path).glob("graph.*"))
    data = path.read_bytes()
    at = data.index(b'"effective":"2') + len('"effective":"2026-01-0')
    new = data[:at] + (b"1" if data[at : at + 1] != b"1" else b"2") + data[at + 1 :]
    assert len(new) == len(data) and new != data and json.loads(new)
    path.write_bytes(new)
    refused(tmp_path, "graph.* is not the file the manifest lists")


@pytest.mark.parametrize("stem", ["graph", "dense"])
def test_the_unpacked_file_has_its_own_check(small, tmp_path, stem):
    data = read_files(small)[1][stem]
    new = data[:-3] + bytes([data[-3] ^ 1]) + data[-2:]
    put(copy(small, tmp_path), stem, new, whole=False)
    refused(tmp_path, f"{stem}.* does not unpack to what")


def test_a_manifest_that_is_missing_or_cut_is_refused(small, tmp_path):
    path = copy(small, tmp_path) / "manifest.json"
    data = path.read_bytes()
    for n in (0, 1, len(data) // 2, len(data) - 3):
        path.write_bytes(data[:n])
        refused(tmp_path, "damaged")
    for other in (b"[]", b"3", b"{}", b"\xff", *(b'{"schema": %d, "files": %s}' % (bundle.SCHEMA, files)
                                                for files in (b"[]", b'{"chunks": 1}'))):
        path.write_bytes(other)
        refused(tmp_path, "manifest")
    path.unlink()
    refused(tmp_path, "cannot be read")


def test_a_manifest_must_fit_its_hash(small, tmp_path):
    path = copy(small, tmp_path) / "manifest.json"
    manifest = json.loads(path.read_bytes())
    held = manifest["index_hash"]
    path.write_text(json.dumps({**manifest, "index_hash": "0" * 64}))
    refused(tmp_path, "does not fit its index_hash")
    path.write_text(json.dumps({**manifest, "counts": {**manifest["counts"], "stubs_left_out": 9}}))
    refused(tmp_path, "does not fit its index_hash")

    path.write_text(json.dumps(manifest))
    assert read_files(tmp_path, expected=held)
    refused(tmp_path, "this is bundle", expected="0" * 64)
    refused(tmp_path, "this is bundle", read_bundle, expected="0" * 64)


def paths_in(value, at=()):
    """The place of everything in ``value`` that holds nothing further."""
    if isinstance(value, dict) and value:
        for k, v in value.items():
            yield from paths_in(v, (*at, k))
    elif isinstance(value, list) and value:
        for n, v in enumerate(value):
            yield from paths_in(v, (*at, n))
    else:
        yield at


def test_everything_but_the_packing_is_in_the_hash(small):
    held = (small / "manifest.json").read_bytes()
    manifest = json.loads(held)
    seen = set()
    for path in paths_in(manifest):
        other = json.loads(held)
        inner = other
        for k in path[:-1]:
            inner = inner[k]
        inner[path[-1]] = "changed"
        packing = path[0] == "files" and path[-1] in ("path", "bytes", "sha256")
        same = bundle.index_hash(other) == manifest["index_hash"]
        assert same == (packing or path == ("index_hash",)), path
        seen.add((path[0], path[-1]))
    assert {("files", "raw_sha256"), ("retrieval", "dense_k"), ("sources", "attribution"),
            ("models", "revision"), ("counts", "chunks")} <= seen
    for part in manifest.keys() - {"index_hash"}:  # nor may a part be left out
        assert bundle.index_hash({k: v for k, v in manifest.items() if k != part} | (
            {"files": {}} if part == "files" else {})) != manifest["index_hash"], part


def test_packing_is_not_in_the_hash(small, tmp_path):
    raw = read_files(small)[1]["dense"]
    other = gzip.compress(raw, 1, mtime=0)

    def change(manifest):
        manifest["files"]["dense"].update(
            path=f"dense.{sha256(other)[:12]}.bin", bytes=len(other), sha256=sha256(other))
        (tmp_path / manifest["files"]["dense"]["path"]).write_bytes(other)
    before = json.loads((copy(small, tmp_path) / "manifest.json").read_bytes())
    sign(tmp_path, change)
    after = read_files(tmp_path)[0]
    assert after["files"]["dense"]["path"] != before["files"]["dense"]["path"]
    assert after["index_hash"] == before["index_hash"]


@pytest.mark.parametrize("stem", ["chunks", "docs", "stubs", "refs", "graph", "quotes", "dense"])
def test_every_file_must_be_listed(small, tmp_path, stem):
    sign(copy(small, tmp_path), lambda m: m["files"].pop(stem))
    refused(tmp_path, f"does not list .*{stem}")


def test_a_file_we_do_not_write_is_refused(small, tmp_path):
    sign(copy(small, tmp_path), lambda m: m["files"].update(bm25=m["files"]["chunks"]))
    refused(tmp_path, "or lists .*bm25")


@pytest.mark.parametrize("name", ["documents", "chunks", "stubs", "references", "edges", "days", "quotes"])
def test_the_files_hold_what_the_manifest_counts(small, tmp_path, name):
    sign(copy(small, tmp_path), lambda m: m["counts"].update({name: m["counts"][name] + 1}))
    refused(tmp_path, f"as many {name}")


@pytest.mark.parametrize("part", ["counts", "models", "retrieval", "sources"])
@pytest.mark.parametrize("value", [None, [], 3, "x"], ids=repr)
def test_a_part_that_is_not_a_table_is_refused(small, tmp_path, part, value):
    sign(copy(small, tmp_path), lambda m: m.update({part: value}))
    refused(tmp_path, f"has no {part}")
    refused(tmp_path, f"has no {part}", read_bundle, embedder=FIXTURE.index().embedder)


@pytest.mark.parametrize("schema", [1, 2, 3, 4, 5, 6])
def test_a_bundle_of_an_older_schema_is_refused_by_its_number(tmp_path, schema):
    """Schema 2 had no dates from the endnotes: without them a later rule reads as in force. Schema 4
    did not say of a late end that the rule may not have applied up to it, nor schema 5 of a rule
    known by number that it may have begun only after its issue, nor schema 6 that a rule ended for
    some firms only."""
    (tmp_path / "manifest.json").write_text(json.dumps({"schema": schema}))
    refused(tmp_path, f"the bundle has schema {schema}, not 7")


def test_a_bundle_of_another_kind_is_refused(small, tmp_path):
    embedder = FIXTURE.index().embedder
    sign(copy(small, tmp_path / "a"), lambda m: m.update(schema=6))
    refused(tmp_path / "a", "schema 6, not 7")
    sign(copy(small, tmp_path / "b"), lambda m: m["models"]["embedder"].update(revision="0" * 40))
    refused(tmp_path / "b", "another embedder", read_bundle, embedder=embedder)
    sign(copy(small, tmp_path / "c"), lambda m: m["retrieval"].update(variant="text"))
    refused(tmp_path / "c", "another search", read_bundle, embedder=embedder)

    rows = json.loads(read_files(small)[1]["chunks"])
    put(copy(small, tmp_path / "d"), "chunks", json.dumps(rows[:-1]).encode())
    sign(tmp_path / "d", lambda m: m["counts"].update(chunks=len(rows) - 1))
    refused(tmp_path / "d", f"{len(rows) - 1} passages and {len(rows)} vectors", read_bundle,
            embedder=embedder)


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


def test_the_manifest_may_not_hold_them_either(tmp_path):
    long = max(FIXTURE.snap().doc("rbi:md:12951").paragraphs, key=lambda p: len(p.text)).text
    held = load_sources()
    for field in ("attribution", "quote_attribution"):
        bad = dataclasses.replace(held, rbi=dataclasses.replace(held.rbi, **{field: long}))
        with pytest.raises(BundleError, match=r"RBI's pages: manifest\.json"):
            FIXTURE.write(tmp_path / "out", sources=bad)


def test_titles_of_pages_we_could_not_read_are_looked_for_too():
    title = "made up title of a page that nobody could read at all"
    snap = dataclasses.replace(FIXTURE.snap(), unread=[UnreadDoc("rbi:nt:1", "empty", title, "x")])
    files = {"stubs.json": json.dumps([{"id": "x", "about": title}]).encode()}
    assert copied(files, snap) and not copied(files, FIXTURE.snap())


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


def test_no_file_for_the_words_of_a_passage(source, built, read):
    """Passages have been rebuilt from their keyword counts, so nothing like them may come back."""
    manifest = json.loads((built / "manifest.json").read_bytes())
    assert set(manifest["files"]) == {
        "chunks", "docs", "stubs", "refs", "graph", "timeline", "quotes", "dense"}
    assert manifest["retrieval"]["keywords"] is False
    assert read[0].bm25 is None and read[0].texts == read[0].reads == [] and read[0].idf == {}
    # what is said of a passage: two numbers in chunks.json, and 388 bytes of vector and scale
    n = len(source.index().chunks)
    assert len(json.loads(raw_files(built)["chunks.json"])) == n
    assert len(raw_files(built)["dense.bin"]) - 388 * n < 100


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
                   if 8 <= len(p.text[a:b].split()) <= min(20, len(p.text.split()) // 2 - 2))
    good = Quote("q1", doc.doc_id, p.para_id, sha256(p.text.encode("utf-8")), text)
    got = source.write(tmp_path / "out", quotes=[good])
    assert got["counts"]["quotes"] == 1
    assert json.loads(raw_files(tmp_path / "out")["quotes.json"]) == [good.to_dict()]
    with pytest.raises(BundleError, match="quotes: q1"):
        source.write(tmp_path / "bad", quotes=[dataclasses.replace(good, text=text[:-3])])


def test_new_wording_has_the_number_that_the_amendment_gives_it():
    """An amendment quotes it: '"98. The company shall ...'."""
    amended = SOURCES[1]
    quoted = {p.para_id: m[1] for d in amended.snap().docs for p in d.paragraphs if p.kind == "text"
              and p.number is None and (m := re.match(r'"\s*(\d+[A-Z]*)\.\s', p.text))}
    assert quoted
    rows = bundle._Facts(amended.snap(), amended.graph(), amended.index()).graph_file()["paragraphs"]
    for d in amended.snap().docs:
        for p, number in zip(d.paragraphs, rows[d.doc_id]["numbers"], strict=True):
            assert number == quoted.get(p.para_id, p.number), p.para_id


def test_a_document_with_paragraphs_left_out_is_refused(tmp_path):
    """Their ids would be read wrongly: the files give numbers by place."""
    snap = FIXTURE.snap()
    doc = snap.docs[0]
    cut = with_graph(snap, docs=[
        dataclasses.replace(doc, paragraphs=doc.paragraphs[1:]), *snap.docs[1:]])
    idx = FIXTURE.index()
    none = dataclasses.replace(idx, chunks=[], codes=idx.codes[:0], scales=idx.scales[:0])
    with (mock.patch.object(bundle, "check_graph"),
          pytest.raises(BundleError, match="not numbered from 1")):
        build_bundle(cut, Graph(cut), none, load_sources(), tmp_path / "out")


def test_an_index_of_other_pages_is_refused(tmp_path):
    idx = FIXTURE.index()

    def write(**change):
        build_bundle(FIXTURE.snap(), FIXTURE.graph(), dataclasses.replace(idx, **change),
                     load_sources(), tmp_path / "out")
    c = idx.chunks[0]
    with pytest.raises(BundleError, match="not a passage of these pages"):
        write(chunks=[dataclasses.replace(c, text=c.text + "x"), *idx.chunks[1:]])
    with pytest.raises(BundleError, match="passages and"):
        write(codes=idx.codes[:-1])
    with pytest.raises(BundleError, match="breadcrumb index, not text"):
        write(variant="text")


# ------------------------------------------------------------------ the graph is the present one


def with_graph(snap, **change):
    """``snap`` with a changed graph and the stamp of that."""
    new = dataclasses.replace(snap, **change)
    return dataclasses.replace(new, stamp=stamp(new), parsed=parsed(new))


def write_snap(snap, out):
    return build_bundle(snap, Graph(snap), FIXTURE.index(), load_sources(), out)


def test_an_old_graph_is_refused(tmp_path):
    """Links left out by an earlier build: nothing in them can fail, only the stamp shows it."""
    snap = FIXTURE.snap()
    amends = [e for e in snap.edges if e.type == "AMENDS"]
    assert amends
    fewer = dataclasses.replace(snap, edges=[e for e in snap.edges if e not in amends])
    with pytest.raises(BundleError, match=r"edges\.jsonl.*inforce graph build"):
        write_snap(fewer, tmp_path / "out")
    with pytest.raises(BundleError, match=r"lists\.jsonl"):
        write_snap(dataclasses.replace(snap, lists=snap.lists[1:]), tmp_path / "out")
    with pytest.raises(BundleError, match=r"graph\.json, which says"):
        write_snap(dataclasses.replace(snap, stamp=None), tmp_path / "out")
    for part, said in (("code", "the code"), ("pages", "parsed pages"), ("listings", "corpus.lock"),
                       ("decisions", "amendments.md"), ("stubs", "stubs.jsonl")):
        with pytest.raises(BundleError, match=said):
            write_snap(dataclasses.replace(snap, stamp={**snap.stamp, part: "0" * 64}),
                       tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_pages_read_by_other_code_are_refused(tmp_path):
    """The graph was built again since, so its own stamp is right."""
    snap = FIXTURE.snap()
    for old in (None, {}, {**snap.parsed, "code": "0" * 64}, {**snap.parsed, "pages": "0" * 64}):
        with pytest.raises(BundleError, match="inforce parse`, then `inforce graph build`"):
            write_snap(dataclasses.replace(snap, parsed=old), tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_the_message_says_where_raw_pages_are_wanted(tmp_path, monkeypatch):
    old = dataclasses.replace(FIXTURE.snap(), stamp=None)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(BundleError, match="no data/raw here.*--raw-dir"):
        bundle.check_graph(old)
    (tmp_path / "data" / "raw").mkdir(parents=True)
    with pytest.raises(BundleError, match="Run `inforce graph build`$"):
        bundle.check_graph(old)


def test_every_link_is_verified_again(tmp_path):
    snap = FIXTURE.snap()
    first = snap.edges[0]
    bad = dataclasses.replace(first, evidence=dataclasses.replace(
        first.evidence, quote="words that are on no page"))
    with pytest.raises(BundleError, match=f"1 links do not verify.*{first.edge_id}"):
        write_snap(with_graph(snap, edges=[bad, *snap.edges[1:]]), tmp_path / "out")
    for name in ("constructed", "owner_review"):
        made = dataclasses.replace(first, extractor=name)
        with pytest.raises(BundleError, match="made up for a test"):
            write_snap(with_graph(snap, edges=[made, *snap.edges[1:]]), tmp_path / "out")
    unmarked = dataclasses.replace(first, verified=False)
    with pytest.raises(BundleError, match="marked unverified"):
        write_snap(with_graph(snap, edges=[unmarked, *snap.edges[1:]]), tmp_path / "out")


def test_no_sebi(built):
    assert not any(b"sebi:" in data for data in raw_files(built).values())


def test_the_figures_of_an_evaluation_go_in(tmp_path):
    path, figures = tmp_path / "web_eval.json", {"questions": 32, "mean_reciprocal_rank": 0.535}
    path.write_text(json.dumps(figures, indent=2))
    got = FIXTURE.write(tmp_path / "out", eval_json=path)
    jsonschema.validate(got, SCHEMA)
    assert json.loads(raw_files(tmp_path / "out")["eval.json"]) == figures
    jsonschema.validate(figures, {**SCHEMA, "$ref": "#/$defs/eval"} if "$ref" in SCHEMA else
                        {"$defs": SCHEMA["$defs"], "$ref": "#/$defs/eval"})


def word_list() -> list[str]:
    """The words of 50 passages, sorted: no 8 in a row are as on a page."""
    texts = [c.text for c in FIXTURE.index().chunks[:50]]
    return sorted({w for t in texts for w in re.findall(r"[a-z]+", t.casefold())})


@pytest.mark.parametrize("make", [
    lambda w: w, lambda w: {"questions": 20, "words": w}, lambda w: dict.fromkeys(w, 1),
    lambda w: {"questions": 20, **dict.fromkeys(w, 1)}, lambda w: {"questions": " ".join(w)},
], ids=["list", "field", "keys", "keys beside figures", "text"])
def test_an_evaluation_file_brings_no_words_in(small, tmp_path, make):
    value = make(word_list())
    assert not list(copied({"eval.json": json.dumps(value).encode()}, FIXTURE.snap()))
    (tmp_path / "web_eval.json").write_text(json.dumps(value))
    with pytest.raises(BundleError, match="evaluation"):
        FIXTURE.write(tmp_path / "out", eval_json=tmp_path / "web_eval.json")
    assert not (tmp_path / "out").exists()
    # nor is such a bundle read
    with_eval(copy(small, tmp_path / "in"), json.dumps(value).encode())
    refused(tmp_path / "in", "evaluation")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(value, {"$defs": SCHEMA["$defs"], "$ref": "#/$defs/eval"})


def with_eval(folder: Path, raw: bytes) -> None:
    def change(manifest):
        path = f"eval.{sha256(raw)[:12]}.json"
        (folder / path).write_bytes(raw)
        manifest["files"]["eval"] = {
            "path": path, "encoding": None, "bytes": len(raw), "sha256": sha256(raw),
            "raw_bytes": len(raw), "raw_sha256": sha256(raw)}
    sign(folder, change)


def test_an_evaluation_file_is_read_as_it_is_written(small, tmp_path):
    with_eval(copy(small, tmp_path / "a"), b'{"questions":20}')
    assert read_files(tmp_path / "a")[1]["eval"] == b'{"questions":20}'
    # of two fields with one name the reader sees the last
    for n, raw in enumerate((b'{"questions":"words","questions":20}', b'{"questions": 20}', b"{")):
        with_eval(copy(small, tmp_path / f"b{n}"), raw)
        refused(tmp_path / f"b{n}", "evaluation")


def test_an_evaluation_file_that_cannot_be_read_stops_the_build(tmp_path):
    for body in (None, "{", b"\xff"):
        path = tmp_path / "e.json"
        if body is not None:
            path.write_bytes(body if isinstance(body, bytes) else body.encode())
        with pytest.raises(BundleError, match="evaluation"):
            FIXTURE.write(tmp_path / "out", eval_json=path)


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
    ends = {e.edge_id: here.part_ended(e) for e in source.snap().edges if e.type == "AMENDS"}
    assert {i: a for i, a in web.ends.items() if i in ends} == {i: a for i, a in ends.items() if a is not None}
    if source.name == "amended":  # the made-up cases are there
        assert any(adds.values()) and web.numbered_twice()
        assert [*web.ends.values()] == ["paragraph 3", "paragraph 7 and Annex II"]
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


def test_links_a_person_refused_stay_out_and_open_ones_go_in(tmp_path):
    source = SOURCES[1]
    source.write(tmp_path / "out")
    _, graph = read_bundle(tmp_path / "out", source.index().embedder)
    shipped = {e["id"]: e for e in json.loads(raw_files(tmp_path / "out")["graph.json"])["edges"]}
    assert REFUSED not in shipped
    assert shipped[WAITING]["provenance"] == "inferred"
    assert shipped[WAITING]["review"] == "none"
    assert b"constructed" not in b"".join(raw_files(tmp_path / "out").values())
    on = date(2026, 12, 22)
    for i in ("rbi:ref:RBI/2010-11/901", "rbi:ref:RBI/2010-11/904"):
        assert graph.status_on(i, on) == source.graph().status_on(i, on)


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


def no_words(folder: Path) -> str:
    (folder / "no-words.json").write_text("{}", encoding="utf-8")
    return str(folder / "no-words.json")


def test_command(tmp_path):
    out, held = tmp_path / "bundle", tmp_path / "snapshot"
    write_snapshot(FIXTURE.snap(), held)
    write_graph(FIXTURE.snap(), held)
    given = tmp_path / "words.json"
    given.write_text(json.dumps(WORDS["fixture"]), encoding="utf-8")
    args = ["bundle", "build", "--search-words", str(given), "--snapshot", str(held), "--out", str(out)]
    run = CliRunner().invoke(app, args)
    assert run.exit_code == 0, run.output
    said = json.loads(run.stdout)
    assert said["search_words"] == {"rules": 3, "entries": 15, "rules_without": [
        "rbi:md:12799", "rbi:md:12938", "rbi:nt:13170", "rbi:nt:13755", "rbi:nt:13778"]}
    assert said["index_hash"] == json.loads((out / "manifest.json").read_bytes())["index_hash"]
    assert set(said["files"]) == set(json.loads((out / "manifest.json").read_bytes())["files"])

    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "x").write_text("x")
    run = CliRunner().invoke(app, [*args[:-1], str(tmp_path / "other")])
    assert run.exit_code == 1 and "nothing written" in run.output
    run = CliRunner().invoke(app, [*args[:5], str(tmp_path / "none"), *args[6:]])
    assert run.exit_code == 1 and "inforce parse" in run.output

    shutil.rmtree(out)  # edges.jsonl of an older build, put back beside the rest
    rows = (held / "edges.jsonl").read_text(encoding="utf-8").splitlines(keepends=True)
    (held / "edges.jsonl").write_text("".join(rows[1:]), encoding="utf-8")
    run = CliRunner().invoke(app, args)
    assert run.exit_code == 1 and "inforce graph build" in run.output and not out.exists()
    # and an owner's edit does not hide that
    write_edges(read_snapshot(held).edges, held)
    assert CliRunner().invoke(app, args).exit_code == 1


def test_the_command_checks_the_graph_before_it_builds_an_index(tmp_path, monkeypatch):
    held = tmp_path / "snapshot"
    write_snapshot(FIXTURE.snap(), held)
    write_graph(dataclasses.replace(FIXTURE.snap(), stamp=None), held)
    monkeypatch.setattr("inforce.index.build.build_index",
                        lambda *a, **kw: pytest.fail("the index was built first"))
    run = CliRunner().invoke(
        app, ["bundle", "build", "--search-words", no_words(tmp_path), "--snapshot", str(held),
              "--out", str(tmp_path / "out")])
    assert run.exit_code == 1 and "stopped: " in run.output and "graph.json" in run.output


def test_the_command_takes_an_evaluation_only_if_told(tmp_path, monkeypatch):
    held, out = tmp_path / "snapshot", tmp_path / "bundle"
    write_snapshot(FIXTURE.snap(), held)
    write_graph(FIXTURE.snap(), held)
    (tmp_path / "eval" / "out").mkdir(parents=True)
    (tmp_path / "eval" / "out" / "web_eval.json").write_text('{"questions": 3}')
    monkeypatch.chdir(tmp_path)
    args = ["bundle", "build", "--snapshot", str(held), "--out", str(out),
            "--quotes", str(ROOT / "config" / "quotes.json"), "--search-words", no_words(tmp_path),
            "--cache-dir", str(ROOT / "data" / "cache" / "index")]
    run = CliRunner().invoke(app, args)
    assert run.exit_code == 0, run.output
    assert "eval" not in json.loads(run.stdout)["files"]
    run = CliRunner().invoke(app, [*args, "--eval", "eval/out/web_eval.json"])
    assert run.exit_code == 0 and "eval" in json.loads(run.stdout)["files"]
    run = CliRunner().invoke(app, [*args, "--eval", "nowhere.json"])
    assert run.exit_code == 1 and "stopped: the evaluation file" in run.output
