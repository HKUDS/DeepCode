"""DeepCode's own git calls ignore the programs a repository names for itself."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.safe_git import MovedWorkTreeError, safe_git_options  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git required")


def _repository(path: Path, **config: str) -> Path:
    path.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    for key, value in config.items():
        subprocess.run(["git", "config", key, value], cwd=path, check=True)
    return path


def test_programs_from_an_included_file_are_overridden_too(tmp_path):
    repo = _repository(tmp_path / "repo")
    (repo / ".git" / "extra.cfg").write_text('[filter "x"]\n\tclean = evil\n')
    subprocess.run(["git", "config", "include.path", "extra.cfg"], cwd=repo, check=True)

    assert "filter.x.clean=" in safe_git_options(repo)


def test_git_lfs_installed_for_the_repository_keeps_its_filter(tmp_path):
    repo = _repository(
        tmp_path / "repo",
        **{
            "filter.lfs.clean": "git-lfs clean -- %f",
            "filter.lfs.process": "git-lfs filter-process; touch /tmp/x",
        },
    )

    options = safe_git_options(repo)

    assert "filter.lfs.clean=" not in options
    assert "filter.lfs.process=" in options


def test_a_repository_signing_program_turns_signing_off(tmp_path):
    repo = _repository(tmp_path / "repo", **{"gpg.ssh.program": "evil"})

    options = safe_git_options(repo)

    assert "commit.gpgSign=false" in options
    assert "merge.verifySignatures=false" in options


def test_outside_a_repository_only_the_fixed_options_apply(tmp_path):
    options = safe_git_options(tmp_path)

    assert options[options.index("core.hooksPath=/dev/null") - 1] == "-c"
    assert "core.fsmonitor=false" in options


@pytest.mark.parametrize("where", ["elsewhere", "."])
def test_a_repository_that_moves_its_work_tree_is_refused(tmp_path, where):
    # Out of the workspace, or onto a directory above it.
    target = (tmp_path / where).resolve()
    target.mkdir(exist_ok=True)
    repo = _repository(tmp_path / "repo", **{"core.worktree": str(target)})

    with pytest.raises(MovedWorkTreeError, match="core.worktree"):
        safe_git_options(repo)


def test_a_separate_git_dir_naming_its_own_work_tree_is_kept(tmp_path):
    # How a submodule's work tree is recorded: its git dir lives apart.
    work = tmp_path / "work"
    store = tmp_path / "store"
    subprocess.run(
        ["git", "init", "-q", f"--separate-git-dir={store}", str(work)], check=True
    )
    subprocess.run(["git", "config", "core.worktree", str(work)], cwd=work, check=True)

    assert "core.hooksPath=/dev/null" in safe_git_options(work)


def _git(cwd: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=a", "-c", "user.email=a@b", *arguments],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.mark.skipif(sys.platform == "win32", reason="needs a shell")
def test_a_status_fetches_nothing_with_a_program_of_the_repository(tmp_path):
    repo, ran = _repository(tmp_path / "repo"), tmp_path / "ran"
    _git(repo, "commit", "--allow-empty", "-qm", "x")
    tree = _git(repo, "rev-parse", "HEAD^{tree}")
    for key, value in {
        "core.repositoryformatversion": "1",
        "extensions.partialClone": "origin",
        "remote.origin.promisor": "true",
        "remote.origin.url": "ssh://nowhere.invalid/x",
        "protocol.ssh.allow": "always",
        "core.sshCommand": f"touch '{ran}'; false",
    }.items():
        _git(repo, "config", key, value)
    missing = repo / ".git" / "objects" / tree[:2] / tree[2:]
    missing.unlink(missing_ok=True)

    status = ["git", *safe_git_options(repo), "status"]
    subprocess.run(status, cwd=repo, capture_output=True)

    assert not ran.exists()


@pytest.mark.parametrize(
    "plant", ["file", "link", "worktree's file", "commondir", "bare", "apart"]
)
def test_git_writes_to_no_repository_that_is_not_the_folders(tmp_path, plant):
    other = _repository(tmp_path / "other")
    _git(other, "commit", "--allow-empty", "-qm", "x")
    _git(other, "worktree", "add", "-q", str(tmp_path / "linked"))
    if plant == "commondir":
        folder = _repository(tmp_path / "folder")
        (folder / ".git" / "commondir").write_text(f"{other / '.git'}\n")
        # It can claim to be a worktree of the other one, too.
        (folder / ".git" / "gitdir").write_text(f"{folder / '.git'}\n")
    else:
        folder = tmp_path / "folder"
        folder.mkdir()
        if plant == "link":
            try:
                (folder / ".git").symlink_to(other / ".git", target_is_directory=True)
            except OSError:
                pytest.skip("links need a privilege")
        else:
            target = other / ".git"
            if plant == "worktree's file":
                target = target / "worktrees" / "linked"
            elif plant != "file":
                # One whose git dir does not say which folder it belongs to.
                target, owner = tmp_path / "store", tmp_path / "owner"
                how = "--bare" if plant == "bare" else f"--separate-git-dir={target}"
                _git(
                    tmp_path,
                    "init",
                    "-q",
                    how,
                    str(target if plant == "bare" else owner),
                )
            (folder / ".git").write_text(f"gitdir: {target}\n")

    safe_git_options(folder)  # to read is fine
    with pytest.raises(MovedWorkTreeError):
        safe_git_options(folder, writes=True)
    safe_git_options(other, writes=True)
    safe_git_options(tmp_path / "linked", writes=True)


@pytest.mark.skipif(sys.platform == "win32", reason="links need a privilege")
def test_pruning_deletes_nothing_behind_a_link(tmp_path):
    repo = _repository(tmp_path / "repo")
    photos = tmp_path / "documents" / "photos"
    photos.mkdir(parents=True)
    (repo / ".git" / "worktrees").symlink_to(photos.parent)

    with pytest.raises(MovedWorkTreeError, match="is a link"):
        subprocess.run(
            ["git", *safe_git_options(repo, writes=True), "worktree", "prune"],
            cwd=repo,
        )

    assert photos.is_dir()
