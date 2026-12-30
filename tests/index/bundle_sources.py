"""What the data files for the web app are built from in tests, here and for the app's own tests
(scripts/web_test_data.py)."""

from __future__ import annotations

import dataclasses
import sys
from datetime import date
from functools import cache
from itertools import batched
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests" / d) for d in ("pipeline", "graph")]

import pipeline_fixtures as px
from excerpts import excerpts

from inforce.config import load_sources
from inforce.graph import build_graph
from inforce.graph.later import Early, First, Later
from inforce.graph.repeal_lists import ENDS_PART
from inforce.graph.stamp import parsed, stamp
from inforce.graph.status import Graph
from inforce.index import bundle
from inforce.index.build import IndexBundle, build_index, ref_map
from inforce.index.bundle import build_bundle
from inforce.index.dense import Embedder
from inforce.models import Chunk, Stub
from inforce.store import SNAPSHOT_DIR, Snapshot, read_snapshot

CORPUS = ROOT / SNAPSHOT_DIR
REFUSED, WAITING = "0" * 16, "f" * 16  # ids of two made-up links
# search words for some of the rules in the committed snapshot, and none for the others
WORDS = {"fixture": {
    "rbi:md:12951": ["ticket size", "securitisation notes", "listing of notes", "rmbs", "single investor"],
    "rbi:md:12957": ["lending against gold", "silver collateral", "lsp due diligence", "digital lending", "credit facilities"],
    "rbi:nt:12848": ["commercial banks", "co-operative banks", "regulated entity", "credit system", "housing finance companies"],
}}


@dataclasses.dataclass(frozen=True)
class Source:
    name: str
    folder: Path

    @cache  # noqa: B019  (two of them, for the whole run)
    def snap(self):
        snap = read_snapshot(self.folder)
        if self.name == "fixture":  # the committed one was cut by a script, not made by a graph build
            snap.stamp, snap.parsed = stamp(snap), parsed(snap)
        return snap

    @cache  # noqa: B019
    def graph(self):
        return Graph(self.snap())

    @cache  # noqa: B019
    def index(self):
        return px.index() if self.name == "fixture" else build_index(self.snap())

    def write(self, out, **kw):
        sources, index = kw.pop("sources", load_sources()), kw.pop("index", None) or self.index()
        kw.setdefault("search_words", WORDS.get(self.name, {}))
        return build_bundle(self.snap(), self.graph(), index, sources, out, **kw)


# numbers by which other documents name two made-up rules: one has no number of its own, the other another one
GIVEN = {"DPSS.CO.PD.NO.907/02.14.006/2010-11": ["rbi:nt:99907"],
         "DNBS.PD.CC.NO.906/03.10.001/2010-11": ["rbi:ref:RBI/2010-11/906"]}


class Amended(Source):
    """The committed excerpts of amendments and of what they amend, with made-up links and stubs,
    so that every fact the files carry decides something. Passages are five paragraphs each, and
    the vectors are random. Made-up links do not verify, so this one goes without that check."""

    def write(self, out, **kw):
        index = kw.pop("index", None) or self.index()
        with mock.patch.object(bundle, "check_graph"):
            return super().write(out, index=dataclasses.replace(index, refs=index.refs | GIVEN), **kw)

    @cache  # noqa: B019
    def snap(self):
        docs = []
        for d in excerpts().values():  # numbered on from 1, as a whole page is
            paras = [dataclasses.replace(p, ordinal=n, para_id=f"{d.doc_id}/{n:04d}")
                     for n, p in enumerate(d.paragraphs, 1)]
            # one page as if RBI had given the day of its update in the title alone
            told = {"version_date": date(2001, 12, 1)} if d.doc_id == "rbi:nt:421" else {}
            docs.append(dataclasses.replace(d, paragraphs=paras, **told))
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
            stub("rbi:ref:RBI/2010-11/904", ref="RBI/2010-11/904", date=date(2010, 7, 4)),
            stub("rbi:nt:99903", source="wd_dor", date=date(2010, 7, 3)),
            stub("rbi:nt:99905", source="wd_dor", date=date(2010, 7, 5)),
            stub("rbi:ref:RBI/2010-11/906", source="wd_dor", ref="RBI/2010-11/906", date=date(2010, 7, 6)),
            stub("rbi:nt:99907", source="wd_dos", date=date(2010, 7, 7)),
            stub("rbi:nt:99908", source="wd_dos", date=date(2010, 7, 8)),
        ]
        snap.edges += [
            px.constructed_edge("REFERS_TO", "rbi:md:12939", "rbi:md:99901", None),
            px.constructed_edge("REFERS_TO", "rbi:md:12939", "rbi:nt:99905", None),
            dataclasses.replace(
                px.constructed_edge("REPEALS", "rbi:md:12939", "rbi:ref:RBI/2010-11/902",
                                    date(2026, 6, 1)), deemed_until=date(2026, 6, 1)),
            # on a list without a day, amended years after its issue, and with an end for some firms
            px.constructed_edge("WITHDRAWN_BY", "rbi:list:wd_dos", "rbi:nt:99907", None),
            px.constructed_edge("AMENDS", "rbi:nt:8663", "rbi:nt:99907", date(2014, 1, 1)),
            dataclasses.replace(e := px.constructed_edge(
                "REPEALS", "rbi:md:12939", "rbi:nt:99907", date(2025, 11, 28), audience="nbfc"),
                evidence=dataclasses.replace(e.evidence, matched_by="subject")),
            # and one of which only a part is known to have ended later
            px.constructed_edge("WITHDRAWN_BY", "rbi:list:wd_dos", "rbi:nt:99908", None),
            dataclasses.replace(e := px.constructed_edge(
                "AMENDS", "rbi:nt:8663", "rbi:nt:99908", date(2014, 1, 1)), extractor=ENDS_PART,
                evidence=dataclasses.replace(e.evidence, quote="Paragraph 3 of a text | 2010")),
            # one that was refused, and one still to be looked at
            dataclasses.replace(px.constructed_edge(
                "SUPERSEDES", "rbi:md:12939", "rbi:ref:RBI/2010-11/901", date(2025, 11, 28)),
                edge_id=REFUSED, provenance="inferred", review="rejected"),
            dataclasses.replace(px.constructed_edge(
                "SUPERSEDES", "rbi:md:12939", "rbi:ref:RBI/2010-11/904", date(2025, 11, 28)),
                edge_id=WAITING, provenance="inferred", review="none"),
            # the end of a text that several documents hold
            dataclasses.replace(e := px.constructed_edge(
                "MAY_REPEAL", "rbi:md:12939", "rbi:nt:99903", date(2026, 6, 1)),
                evidence=dataclasses.replace(e.evidence, matched_by="one of several")),
            # the next yearly edition of a text, known only from a list
            px.constructed_edge("NEW_EDITION_OF", "rbi:ref:RBI/2010-11/904",
                                "rbi:ref:RBI/2010-11/902", date(2010, 7, 4)),
            # an amendment that ends a part of its document, in a text that is newer
            dataclasses.replace(e := px.constructed_edge(
                "AMENDS", "rbi:nt:13294", "rbi:md:12939", date(2026, 2, 13)), extractor=ENDS_PART,
                evidence=dataclasses.replace(e.evidence, quote="Paragraph 7 and Annex II of a text | 2025")),
            # amendments that end after they have taken effect
            *(px.constructed_edge("REPEALS", "rbi:md:12939", f"rbi:nt:{n}", date(2027, 3, 1))
              for n in (1173, 13379, 13493, 13494, 13567, 13575)),
        ]
        return snap

    @cache  # noqa: B019
    def graph(self):
        """Also with made-up beginnings, which in truth stand in the code and are of RBI's pages."""
        graph, by = Graph(self.snap()), "rbi:md:12939"
        graph.firsts = {
            "rbi:nt:709": First(date(2002, 5, 1)),
            "rbi:md:12944": First(event="a notice that is not held"),
            "rbi:nt:99905": First(date(2010, 10, 1), said_in=by),
        }
        graph.later = {
            "rbi:md:12942": [Later(date(2026, 1, 1), part="one part"), Later(date(2026, 4, 1), group="some")],
            "rbi:nt:99905": [Later(date(2010, 11, 1), group="others", said_in=by)],
            "rbi:ref:RBI/2010-11/906": [Later(date(2010, 12, 1), part="one part", said_in=by)],
        }
        graph.early = {"rbi:nt:13294": Early(), "rbi:nt:13379": Early(along="rbi:nt:13294")}
        return graph

    @cache  # noqa: B019
    def index(self):
        return plain_index(self.snap(), px.index().embedder)


def plain_index(snap: Snapshot, embedder: Embedder) -> IndexBundle:
    """Passages of five paragraphs each, with random vectors: enough where nothing is searched."""
    chunks = [
        Chunk(f"{d.doc_id}#{n:04d}", d.doc_id, n, [p.para_id for p in own],
              d.text[own[0].start : own[-1].end], own[0].start, own[-1].end, 0, d.title)
        for d in sorted(snap.docs, key=lambda d: d.doc_id)
        for n, own in enumerate(batched(d.paragraphs, 5), 1)]
    codes = np.random.default_rng(0).integers(-127, 128, (len(chunks), 384)).astype(np.int8)
    return IndexBundle(
        variant="breadcrumb", chunks=chunks, texts=[], reads=[], bm25=None,
        idf={}, codes=codes, scales=np.full(len(chunks), 0.01, np.float32),
        embedder=embedder, reranker=None, colbert=None, refs=ref_map(snap))


FIXTURE = Source("fixture", px.SNAPSHOT)
SOURCES = [FIXTURE, Amended("amended", px.SNAPSHOT), Source("corpus", CORPUS)]
