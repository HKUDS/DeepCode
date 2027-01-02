"""Tests for P4 worktree isolation + merge conflict detection (real git)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.team.worktree import WorktreeError, WorktreeManager  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git required")


def _mgr(tmp_path) -> WorktreeManager:
    base = tmp_path / "base"
    base.mkdir()
    (base / "README.md").write_text("# project\n")
    return WorktreeManager(str(base), worktrees_root=str(tmp_path / "wt"))


def test_create_gives_isolated_checkout(tmp_path):
    m = _mgr(tmp_path)
    wt = Path(m.create("w1"))
    assert wt.is_dir()
    assert (wt / "README.md").exists()  # branched off base HEAD
    # Editing in the worktree does not touch the base tree.
    (wt / "new.py").write_text("x = 1\n")
    assert not (m.base / "new.py").exists()
    m.cleanup_all()


def test_non_overlapping_workers_merge_clean(tmp_path):
    m = _mgr(tmp_path)
    wt1 = Path(m.create("w1"))
    wt2 = Path(m.create("w2"))
    (wt1 / "a.py").write_text("A = 1\n")  # different files → no conflict
    (wt2 / "b.py").write_text("B = 2\n")

    r1 = m.merge("w1")
    r2 = m.merge("w2")
    assert r1.clean and r2.clean
    # Both changes are now in the base.
    assert (m.base / "a.py").read_text() == "A = 1\n"
    assert (m.base / "b.py").read_text() == "B = 2\n"
    m.cleanup_all()


def test_overlapping_workers_conflict_is_detected(tmp_path):
    m = _mgr(tmp_path)
    # Seed a shared file both workers edit on the same line. Written before
    # create(), so ensure_base() commits it and both worktrees branch from it.
    (m.base / "shared.py").write_text("value = 0\n")
    wt1 = Path(m.create("w1"))
    wt2 = Path(m.create("w2"))
    (wt1 / "shared.py").write_text("value = 1\n")  # same line, different value
    (wt2 / "shared.py").write_text("value = 2\n")

    r1 = m.merge("w1")
    r2 = m.merge("w2")
    assert r1.clean  # first one merges fine
    assert not r2.clean  # second overlaps → conflict, not silent clobber
    assert "shared.py" in r2.conflicts
    # The base kept w1's value; w2's conflict did not clobber it.
    assert m._git("status", "--porcelain").stdout.strip() == ""  # noqa: SLF001
    m.cleanup_all()


def test_no_changes_merge_is_clean_noop(tmp_path):
    m = _mgr(tmp_path)
    m.create("w1")  # worker does nothing
    r = m.merge("w1")
    assert r.clean and "no changes" in r.detail
    m.cleanup_all()


def test_build_artifacts_do_not_break_merge_or_pollute(tmp_path):
    """A worker's test run leaves build artifacts (e.g. __pycache__) in its
    worktree, and the base has untracked artifacts of its own. Before the fix,
    `git merge` aborted ('untracked files would be overwritten') with no
    content conflict — silently failing the task. Artifacts must be ignored, so
    the merge is clean and history stays free of them."""
    m = _mgr(tmp_path)
    m.ensure_base()
    # Base already has an untracked artifact (as if the user ran the tests).
    (m.base / "__pycache__").mkdir()
    (m.base / "__pycache__" / "mod.cpython-313.pyc").write_bytes(b"BASE")

    wt = Path(m.create("w1"))
    (wt / "mod.py").write_text("VALUE = 1\n")  # real work
    (wt / "__pycache__").mkdir()
    (wt / "__pycache__" / "mod.cpython-313.pyc").write_bytes(b"WORKER")  # artifact

    r = m.merge("w1")
    assert r.clean, f"merge should be clean, got: {r.detail}"
    assert (m.base / "mod.py").read_text() == "VALUE = 1\n"  # real work landed
    # The artifact was neither committed nor did it obstruct the merge.
    tracked = m._git("ls-files").stdout  # noqa: SLF001
    assert "mod.py" in tracked
    assert "__pycache__" not in tracked and ".pyc" not in tracked
    m.cleanup_all()


def test_the_users_own_ignore_rules_still_decide(tmp_path, monkeypatch):
    # The artifact rules are for the staging call alone: they replace neither
    # the user's global ignore file nor a .gitignore that lets one through.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    (tmp_path / "config" / "git").mkdir(parents=True)
    (tmp_path / "config" / "git" / "ignore").write_text("*.私\n", encoding="utf-8")
    m = _mgr(tmp_path)
    (m.base / ".gitignore").write_text("!node_modules/\n")
    m.ensure_base()
    exclude = m.base / ".git" / "info" / "exclude"
    before = exclude.read_bytes()

    wt = Path(m.create("w1"))
    for name in ("a.py", "note.私", "node_modules/own.js", ".deepcode/state"):
        (wt / name).parent.mkdir(exist_ok=True)
        (wt / name).write_text("1\n")
    assert m.merge("w1").clean
    m.cleanup_all()

    tracked = m._git("ls-files").stdout.split()  # noqa: SLF001
    assert tracked == [".gitignore", "README.md", "a.py", "node_modules/own.js"]
    assert exclude.read_bytes() == before


@pytest.mark.skipif(sys.platform == "win32", reason="links need a privilege")
@pytest.mark.parametrize(
    "name",
    [
        "info/exclude",
        "MERGE_MSG",
        "index",
        "logs/HEAD",
        "logs/refs/heads/team",
        "refs/heads/team",
    ],
)
def test_isolated_agents_write_through_no_link_in_the_repository(tmp_path, name):
    # The agent can write most of .git, and DeepCode commits and merges outside
    # the sandbox: a link there must not lead it to a file of the user.
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "w1").write_text("the user's\n")
    m = _mgr(tmp_path)
    m.ensure_base()
    link = m.base / ".git" / name
    link.unlink(missing_ok=True)
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside if name.endswith("team") else outside / "w1")

    try:
        (Path(m.create("w1")) / "a.py").write_text("A = 1\n")
        assert m.merge("w1").clean
        m.cleanup("w1")
    except WorktreeError as refused:
        assert "is a link" in str(refused)

    assert [(f.name, f.read_text()) for f in outside.iterdir()] == [
        ("w1", "the user's\n")
    ]


def test_a_git_link_to_nothing_is_not_filled_in(tmp_path):
    m = _mgr(tmp_path)
    try:
        (m.base / ".git").symlink_to(tmp_path / "elsewhere")
    except OSError:
        pytest.skip("links need a privilege")
    with pytest.raises(WorktreeError):
        m.create("w1")
    assert not (tmp_path / "elsewhere").exists()


@pytest.mark.parametrize(
    "layout",
    ["linked worktree", "submodule", "separate git dir", "git link", "no info", "sub"],
)
def test_isolated_agents_work_where_the_git_dir_is_elsewhere(tmp_path, layout):
    m = _mgr(tmp_path)
    m.ensure_base()
    base, git_dir = tmp_path / "session", m.base / ".git"
    if layout == "linked worktree":
        _plain_git(m.base, "worktree", "add", "-q", "-b", "session", str(base))
    elif layout == "submodule":
        parent = tmp_path / "parent"
        parent.mkdir()
        _plain_git(parent, "init", "-q")
        allow = ("-c", "protocol.file.allow=always")
        _plain_git(parent, *allow, "submodule", "add", "-q", str(m.base), "part")
        base = parent / "part"
    elif layout == "sub":
        base = m.base / "folder"
        base.mkdir()
    else:
        base = m.base
        if layout == "no info":
            shutil.rmtree(git_dir / "info")
        else:
            _plain_git(base, "init", "-q", f"--separate-git-dir={tmp_path / 'apart'}")
            assert git_dir.is_file()
            with pytest.raises(WorktreeError, match="git config core.worktree"):
                m.create("w1")
            _plain_git(base, "config", "core.worktree", str(base))
            if layout == "git link":
                git_dir.unlink()
                try:
                    git_dir.symlink_to(tmp_path / "apart", target_is_directory=True)
                except OSError:
                    pytest.skip("links need a privilege")

    session = WorktreeManager(str(base), worktrees_root=str(tmp_path / "of-session"))
    (Path(session.create("w1")) / "a.py").write_text("A = 1\n")
    assert session.merge("w1").clean
    session.cleanup("w1")

    assert (base / "a.py").read_text() == "A = 1\n"


@pytest.mark.skipif(sys.platform == "win32", reason="hooks are shell scripts")
@pytest.mark.parametrize("hooks_dir", [".git/hooks", ".githooks"])
def test_isolated_agent_commits_and_merges_run_no_hooks(tmp_path, hooks_dir):
    # The agent can write the repository's hooks, or the tracked directory
    # core.hooksPath names. DeepCode commits and merges for isolated agents
    # outside the sandbox, so a planted hook would escape it.
    m = _mgr(tmp_path)
    m.ensure_base()
    if hooks_dir != ".git/hooks":
        m._git("config", "core.hooksPath", hooks_dir)  # noqa: SLF001
    hooks = m.base / hooks_dir
    hooks.mkdir(exist_ok=True)
    ran = tmp_path / "ran"
    for name in (
        "pre-commit",
        "prepare-commit-msg",
        "commit-msg",
        "post-commit",
        "post-checkout",
        "pre-merge-commit",
        "post-merge",
        "reference-transaction",
    ):
        hook = hooks / name
        hook.write_text(f'#!/bin/sh\necho {name} >> "{ran}"\n')
        hook.chmod(0o755)

    wt = Path(m.create("w1"))
    (wt / "a.py").write_text("A = 1\n")
    assert m.merge("w1").clean
    m.cleanup_all()

    assert not ran.exists(), ran.read_text()


def _plain_git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


# For the test's own setup commits once the programs are planted.
_WITHOUT_PROGRAMS = (
    *("-c", "core.fsmonitor=false", "-c", "commit.gpgSign=false"),
    *("-c", "filter.x.clean=", "-c", "filter.x.smudge=", "-c", "filter.x.process="),
)


def _plant_programs(repo: Path, ran: Path) -> None:
    """Configure ``repo`` the way a command that created it in the sandbox
    could: every program its git calls might run records itself in ``ran``."""
    (repo / ".gitattributes").write_text("* filter=x diff=x merge=x\n")
    _plain_git(repo, "add", ".gitattributes")
    _plain_git(repo, "commit", "-q", "-m", "attributes")
    for key, name in (
        ("core.fsmonitor", "fsmonitor"),
        ("filter.x.clean", "clean"),
        ("filter.x.smudge", "smudge"),
        ("filter.x.process", "process"),
        ("diff.x.textconv", "textconv"),
        ("merge.x.driver", "merge"),
        ("gpg.program", "gpg"),
    ):
        _plain_git(repo, "config", key, f"sh -c 'echo {name} >> \"{ran}\"; cat'")
    _plain_git(repo, "config", "commit.gpgSign", "true")


@pytest.mark.skipif(sys.platform == "win32", reason="the programs are shell commands")
def test_isolated_agent_commits_and_merges_run_no_program_the_repository_names(
    tmp_path,
):
    # A repository the agent started in the sandbox (git init) carries a
    # config it wrote. DeepCode commits and merges outside the sandbox, so
    # nothing that config names may run: not even on a 3-way merge.
    m = _mgr(tmp_path)
    m.ensure_base()
    ran = tmp_path / "ran"
    _plant_programs(m.base, ran)

    wt = Path(m.create("w1"))
    (wt / "README.md").write_text("# worker\n")
    (m.base / "README.md").write_text("# base\n# project\n")
    _plain_git(m.base, *_WITHOUT_PROGRAMS, "commit", "-qam", "base")
    m.merge("w1")
    m.cleanup_all()

    assert not ran.exists(), ran.read_text()


@pytest.mark.skipif(sys.platform == "win32", reason="the programs are shell commands")
def test_isolated_agent_commits_do_not_enter_a_nested_repository(tmp_path):
    # git checks a gitlink's work tree by running git inside it, under that
    # repository's own config, which the agent wrote.
    m = _mgr(tmp_path)
    wt = Path(m.create("w1"))
    nested = wt / "vendor"
    nested.mkdir()
    _plain_git(nested, "init", "-q")
    (nested / "lib.txt").write_text("one\n")
    _plain_git(nested, "add", "lib.txt")
    _plain_git(nested, "commit", "-q", "-m", "lib")
    ran = tmp_path / "ran"
    _plant_programs(nested, ran)
    m.merge("w1")  # the nested repository becomes a gitlink

    (nested / "lib.txt").write_text("two\n")
    (wt / "a.py").write_text("A = 1\n")
    result = m.merge("w1")
    m.cleanup_all()

    assert result.clean, result.detail
    assert not ran.exists(), ran.read_text()
