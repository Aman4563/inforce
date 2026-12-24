import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from copy_check import banned_hits, readme_hero

from inforce.config import load_sources


def git(*args, cwd=ROOT, env=None, check=True):
    if env is None:
        env = _env("t", "t@t.t", "t", "t@t.t")
    return subprocess.run(
        ["git", *args], cwd=cwd, env=env, check=check, capture_output=True, text=True
    )


def test_sources_defaults():
    s = load_sources()
    assert s.rbi.deepLinks is False
    assert s.rbi.homeLink is False
    assert s.rbi.redistribute is True
    assert s.sebi.redistribute is False
    assert s.rbi.attribution == (
        "Based on information from the Reserve Bank of India. Not endorsed by RBI."
    )
    assert s.rbi.quote_attribution == (
        "Source: Reserve Bank of India. Reproduced without modification; not endorsed by RBI."
    )
    assert s.sebi.attribution == "Source: Securities and Exchange Board of India."


def test_gitignore_covers_private_paths():
    for p in ["data/raw/x.html", "data/cache/x", "data/snapshot/rbi/docs.jsonl",
              "data/snapshot/rbi/llm_context.jsonl", "data/gold/accepted.jsonl", "web/spike/data/x",
                  "web/public/bundle/manifest.json", ".vercel/project.json"]:
        r = git("check-ignore", "-q", p, check=False)
        assert r.returncode == 0, f"{p} is not ignored"


def _tracked():
    return git("ls-files").stdout.splitlines()


def test_no_rbi_deep_links_in_markdown():
    assert load_sources().rbi.deepLinks is False
    for f in _tracked():
        if not f.endswith(".md"):
            continue
        text = (ROOT / f).read_text(encoding="utf-8")
        outside = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
        outside = re.sub(r"`[^`\n]*`", "", outside)
        assert "rbi.org.in/Scripts/" not in outside, f


def test_readme_hero_clean():
    hero = readme_hero((ROOT / "README.md").read_text(encoding="utf-8"))
    assert hero.strip()
    assert banned_hits(hero) == []
    assert not re.search(r"\d", hero)


def test_banned_hits_whole_words():
    assert banned_hits("Uses ChatGPT and claude") == ["ChatGPT", "claude"]
    assert banned_hits("Ollama is fine; GPTs are not whole-word GPT") == ["GPT"]
    assert banned_hits("clean text") == []


def test_no_forbidden_files_tracked():
    for f in _tracked():
        assert not f.startswith(("data/raw/", "data/cache/", "data/snapshot/", "docs/plans/")), f
        assert not f.endswith(".pdf"), f
        assert not (f.startswith("data/") and "sebi" in f.lower()), f
        name = f.lower().rsplit("/", 1)[-1]
        assert "permission" not in name, f
        assert not re.fullmatch(r".*design.*\.md", name), f


SCRIPT = ROOT / "scripts" / "check-authors.sh"


def _env(an, ae, cn, ce):
    import os

    e = dict(os.environ)
    e.update(
        GIT_CONFIG_GLOBAL="/dev/null",
        GIT_CONFIG_NOSYSTEM="1",
    )
    e.update(
        GIT_AUTHOR_NAME=an,
        GIT_AUTHOR_EMAIL=ae,
        GIT_COMMITTER_NAME=cn,
        GIT_COMMITTER_EMAIL=ce,
    )
    return e


def _commit(repo, msg, env):
    (repo / "f.txt").write_text(msg)
    git("add", "f.txt", cwd=repo, env=env)
    git("commit", "-qm", msg, cwd=repo, env=env)


def _run(repo, *args):
    return subprocess.run(["bash", str(SCRIPT), *args], cwd=repo, env=_env("a", "a@b.c", "a", "a@b.c"), capture_output=True, text=True, check=False)


def test_check_authors(tmp_path):
    good = _env("Aman4563", "amanyadavmhow2@gmail.com", "Aman4563", "amanyadavmhow2@gmail.com")
    bad = _env("Someone", "x@y.z", "Someone", "x@y.z")

    ok = tmp_path / "ok"
    ok.mkdir()
    git("init", "-qb", "main", cwd=ok)
    _commit(ok, "a", good)
    assert _run(ok).returncode == 0

    # merge by GitHub: author Aman Yadav, committer GitHub noreply
    git("checkout", "-qb", "topic", cwd=ok)
    _commit(ok, "b", good)
    git("checkout", "-q", "main", cwd=ok)
    (ok / "g.txt").write_text("g")
    git("add", "g.txt", cwd=ok, env=good)
    git("commit", "-qm", "c", cwd=ok, env=good)
    gh = _env("Aman Yadav", "amanyadavmhow2@gmail.com", "GitHub", "noreply@github.com")
    git("merge", "--no-ff", "-q", "-m", "Merge topic", "topic", cwd=ok, env=gh, check=False)
    _commit_merge = git("log", "--merges", "--format=%ce", cwd=ok).stdout.strip()
    assert _commit_merge == "noreply@github.com"
    assert _run(ok).returncode == 0

    badrepo = tmp_path / "bad"
    badrepo.mkdir()
    git("init", "-qb", "main", cwd=badrepo)
    _commit(badrepo, "a", bad)
    assert _run(badrepo).returncode == 1


@pytest.mark.parametrize("name,email", [("Aman-Yadav-Ethara-AI", "amanyadavmhow2@gmail.com")])
def test_check_authors_rejects_ethara(tmp_path, name, email):
    env = _env(name, email, name, email)
    git("init", "-qb", "main", cwd=tmp_path)
    _commit(tmp_path, "a", env)
    assert _run(tmp_path).returncode == 1


GOOD = ("Aman4563", "amanyadavmhow2@gmail.com", "Aman4563", "amanyadavmhow2@gmail.com")


def _repo(tmp_path, name="r"):
    r = tmp_path / name
    r.mkdir()
    git("init", "-qb", "main", cwd=r)
    return r


def test_missing_base_ref_fails_closed(tmp_path):
    r = _repo(tmp_path)
    _commit(r, "a", _env(*GOOD))
    assert _run(r, "no-such-ref").returncode != 0


def test_empty_range_passes(tmp_path):
    r = _repo(tmp_path)
    _commit(r, "a", _env(*GOOD))
    assert _run(r, "HEAD").returncode == 0


def test_pre_push_form_still_checks(tmp_path):
    r = _repo(tmp_path)
    _commit(r, "a", _env("Someone", "x@y.z", "Someone", "x@y.z"))
    git("remote", "add", "origin", "git@example.com:x/y.git", cwd=r)
    assert _run(r, "origin", "git@example.com:x/y.git").returncode == 1


@pytest.mark.parametrize(
    "msg", ["fix\n\nCo-authored-by: Bob <b@ethara.ai>", "work for Ethara"]
)
def test_message_with_ethara_rejected(tmp_path, msg):
    r = _repo(tmp_path)
    _commit(r, msg, _env(*GOOD))
    assert _run(r).returncode == 1
