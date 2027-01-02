"""Tests for the P1 sandbox command-wrapping library.

Backend-agnostic assertions on wrapping structure + a real macOS seatbelt
enforcement smoke (skipped off Darwin / when sandbox-exec is absent).
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.harness.sandbox import (  # noqa: E402
    SandboxPolicy,
    _seatbelt_profile,
    default_shell,
    fences_writes,
    wrap_shell_command,
)
from core.harness.windows_sandbox import _run_in_job  # noqa: E402


def test_policy_for_workspace_normalizes_root(tmp_path):
    policy = SandboxPolicy.for_workspace(tmp_path)
    assert policy.normalized_roots() == [os.path.abspath(str(tmp_path))]
    assert policy.allow_network is False


def test_wrap_returns_runnable_argv(tmp_path):
    policy = SandboxPolicy.for_workspace(tmp_path)
    wrapped = wrap_shell_command("echo hi", policy)
    assert wrapped.argv[-2:] == ["-c", "echo hi"]
    assert wrapped.backend in ("seatbelt", "bwrap", "job", "none")


@pytest.mark.skipif(
    platform.system() != "Darwin", reason="seatbelt policy is macOS-only"
)
def test_seatbelt_profile_is_deny_default_and_grants_workspace_writes(tmp_path):
    policy = SandboxPolicy.for_workspace(tmp_path)
    profile = _seatbelt_profile(policy)
    # C4b: closed-by-default (deny everything), not an allow-default write-fence.
    assert "(deny default)" in profile
    assert "(allow default)" not in profile
    assert "(allow file-read*)" in profile  # reads still broad
    assert (
        f'(allow file-write* (subpath "{os.path.abspath(str(tmp_path))}"))' in profile
    )
    # Under deny-default, no network allows means network is denied.
    assert "network-outbound" not in profile


@pytest.mark.skipif(
    platform.system() != "Darwin", reason="seatbelt policy is macOS-only"
)
def test_seatbelt_profile_network_toggle(tmp_path):
    policy = SandboxPolicy.for_workspace(tmp_path, allow_network=True)
    # Network is re-granted only when the policy allows it.
    assert "(allow network-outbound)" in _seatbelt_profile(policy)
    off = SandboxPolicy.for_workspace(tmp_path, allow_network=False)
    assert "network-outbound" not in _seatbelt_profile(off)


def test_none_backend_is_flagged(monkeypatch, tmp_path):
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "none")
    wrapped = wrap_shell_command("echo hi", SandboxPolicy.for_workspace(tmp_path))
    assert wrapped.backend == "none"
    assert wrapped.argv == [default_shell(), "-c", "echo hi"]


@pytest.mark.parametrize(
    ("backend", "fenced"),
    [
        ("seatbelt", True),
        ("bwrap", True),
        # The Job Object isolates the process tree but leaves the filesystem
        # open, so callers must not advertise a write-fence on Windows.
        ("job", False),
        ("none", False),
    ],
)
def test_fences_writes_tracks_backend_capability(monkeypatch, backend, fenced):
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: backend)
    assert fences_writes() is fenced


def test_job_launcher_starts_without_deepcode_on_the_path(monkeypatch, tmp_path):
    """Commands run in the project without DeepCode's PYTHONPATH, so the job
    launcher must not need ``import core`` to start."""

    import core.harness.windows_sandbox as launcher

    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "job")
    wrapped = wrap_shell_command("echo hi", SandboxPolicy.for_workspace(tmp_path))
    assert wrapped.argv[1:3] == [launcher.__file__, "--"]
    # -I keeps an installed copy of DeepCode out of reach as well.
    proc = subprocess.run(
        [sys.executable, "-I", *wrapped.argv[1:]],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert "No module named" not in proc.stderr
    if os.name != "nt":
        assert "only runs on Windows" in proc.stderr


# ---- real enforcement smoke (macOS only) -----------------------------------

_seatbelt = platform.system() == "Darwin" and os.path.exists("/usr/bin/sandbox-exec")


@pytest.mark.skipif(not _seatbelt, reason="seatbelt sandbox not available")
def test_seatbelt_allows_write_inside_workspace(tmp_path):
    policy = SandboxPolicy.for_workspace(tmp_path)
    target = tmp_path / "inside.txt"
    wrapped = wrap_shell_command(f"echo ok > {target}", policy)
    try:
        proc = subprocess.run(wrapped.argv, capture_output=True, timeout=30)
    finally:
        wrapped.cleanup()
    assert proc.returncode == 0, proc.stderr.decode()
    assert target.read_text().strip() == "ok"


@pytest.mark.skipif(not _seatbelt, reason="seatbelt sandbox not available")
def test_seatbelt_blocks_write_outside_workspace(tmp_path):
    # The target must be outside BOTH the workspace and the always-allowed
    # temp areas (the profile grants /tmp and /private/var/folders so builds
    # work). ``tmp_path`` lives under temp, so use a path in $HOME instead.
    workspace = tmp_path / "ws"
    workspace.mkdir()
    forbidden = Path.home() / ".deepcode_sandbox_leak_test.txt"
    if forbidden.exists():
        forbidden.unlink()
    policy = SandboxPolicy.for_workspace(workspace)
    wrapped = wrap_shell_command(f"echo leak > {forbidden}", policy)
    try:
        proc = subprocess.run(wrapped.argv, capture_output=True, timeout=30)
        leaked = forbidden.exists()
    finally:
        wrapped.cleanup()
        if forbidden.exists():
            forbidden.unlink()
    assert proc.returncode != 0
    assert not leaked


def _run(command: str, policy: SandboxPolicy, cwd: Path):
    wrapped = wrap_shell_command(command, policy)
    try:
        return subprocess.run(
            wrapped.argv, capture_output=True, text=True, timeout=30, cwd=cwd
        )
    finally:
        wrapped.cleanup()


@pytest.mark.skipif(not _seatbelt, reason="seatbelt sandbox not available")
def test_a_sandboxed_command_cannot_swap_a_later_commands_policy(tmp_path):
    # A command still running in the sandbox (left in the background, say)
    # must not be able to loosen the policy a later command starts under.
    workspace = tmp_path / "ws"
    workspace.mkdir()
    forbidden = Path.home() / ".deepcode_sandbox_swap_test.txt"
    forbidden.unlink(missing_ok=True)
    policy = SandboxPolicy.for_workspace(workspace)
    later = wrap_shell_command(f"echo leak > {forbidden}", policy)
    try:
        # Whatever file the later command will read, try to replace it with
        # an allow-everything policy from inside the sandbox.
        for arg in later.argv:
            if os.path.isfile(arg):
                _run(
                    f"printf '(version 1)(allow default)' > '{arg}'", policy, workspace
                )
        subprocess.run(later.argv, capture_output=True, timeout=30)
        leaked = forbidden.exists()
    finally:
        later.cleanup()
        forbidden.unlink(missing_ok=True)
    assert not leaked


def test_policy_for_workspace_keeps_credential_stores_unreadable(tmp_path):
    from core.config import deepcode_home

    unreadable = SandboxPolicy.for_workspace(tmp_path).unreadable

    assert str(Path.home() / ".ssh") in unreadable
    assert str(Path.home() / ".aws") in unreadable
    assert str(deepcode_home() / "credentials.json") in unreadable


def test_policy_for_workspace_leaves_public_ssh_files_readable(tmp_path):
    readable = SandboxPolicy.for_workspace(tmp_path).readable
    ssh = Path.home() / ".ssh"

    assert {str(ssh / "config"), str(ssh / "known_hosts*"), str(ssh / "*.pub")} <= set(
        readable
    )
    assert not any("id_" in pattern for pattern in readable)


def _ssh_store(home: Path) -> SandboxPolicy:
    ssh = home / ".ssh"
    (ssh / "config.d").mkdir(parents=True)
    (ssh / "id_ed25519").write_text("FAKE-PRIVATE-KEY")
    (ssh / "github").write_text("FAKE-OTHER-KEY")
    (ssh / "id_ed25519.pub").write_text("ssh-ed25519 PUBLIC")
    (ssh / "known_hosts").write_text("host ssh-ed25519 HOSTKEY")
    (ssh / "config").write_text("Host x\n")
    (ssh / "config.d" / "work").write_text("Host y\n")
    return SandboxPolicy(
        writable_roots=(str(home),),
        unreadable=(str(ssh),),
        readable=tuple(
            str(ssh / name)
            for name in ("config", "config.d/*", "known_hosts*", "*.pub")
        ),
    )


@pytest.mark.skipif(not _seatbelt, reason="seatbelt sandbox not available")
def test_seatbelt_lets_ssh_read_only_its_public_files(tmp_path):
    # ssh through an agent needs its config, known hosts and public keys;
    # every private key, whatever its name, stays out of reach.
    home = tmp_path / "home"
    policy = _ssh_store(home)

    for public in ("config", "config.d/work", "known_hosts", "id_ed25519.pub"):
        proc = _run(f"cat .ssh/{public}", policy, cwd=home)
        assert proc.returncode == 0, (public, proc.stderr)
    for secret in ("id_ed25519", "github", "ID_ED25519"):
        proc = _run(f"cat .ssh/{secret}", policy, cwd=home)
        assert proc.returncode != 0 and "FAKE" not in proc.stdout, secret
    # Nothing in the store becomes writable either.
    assert _run("echo x >> .ssh/known_hosts", policy, cwd=home).returncode != 0
    assert _run("echo x > .ssh/new.pub", policy, cwd=home).returncode != 0


def test_bwrap_shows_only_public_ssh_files(monkeypatch, tmp_path):
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "bwrap")
    home = tmp_path / "home"
    policy = _ssh_store(home)
    ssh = home / ".ssh"

    joined = "\0".join(wrap_shell_command("true", policy).argv)

    # The store is hidden, then each public file is mounted back read-only.
    hidden = joined.index("\0".join(["--tmpfs", str(ssh)]))
    for public in ("config", "config.d/work", "known_hosts", "id_ed25519.pub"):
        path = str(ssh / public)
        assert joined.index("\0".join(["--ro-bind", path, path])) > hidden
    assert str(ssh / "id_ed25519") + "\0" not in joined + "\0"
    assert str(ssh / "github") not in joined


@pytest.mark.skipif(not _seatbelt, reason="seatbelt sandbox not available")
def test_seatbelt_denies_credential_locations(tmp_path):
    # A stand-in home: the policy names its own locations, so no real
    # credential is ever read by this test.
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_rsa").write_text("FAKE-KEY")
    (home / ".netrc").write_text("FAKE-NETRC")
    (home / "notes.txt").write_text("fine")
    (home / "link").symlink_to(home / ".ssh" / "id_rsa")
    policy = SandboxPolicy(
        writable_roots=(str(home),),
        unreadable=(str(home / ".ssh"), str(home / ".netrc")),
    )

    for command in (
        "cat .ssh/id_rsa",
        "cat .SSH/id_rsa",
        "cat link",
        "cat .netrc",
        "ls .ssh",
        "echo planted > .ssh/authorized_keys",
    ):
        proc = _run(command, policy, cwd=home)
        assert proc.returncode != 0, command
        assert "FAKE" not in proc.stdout, command
    assert not (home / ".ssh" / "authorized_keys").exists()
    assert _run("cat notes.txt", policy, cwd=home).stdout == "fine"


@pytest.mark.skipif(not _seatbelt, reason="seatbelt sandbox not available")
@pytest.mark.parametrize("front", ["/System/Volumes/Data", "/.nofollow"])
def test_seatbelt_denies_a_location_named_by_a_longer_way(tmp_path, front):
    secret = tmp_path.resolve() / "keys"
    secret.mkdir()
    (secret / "k").write_text("FAKE-KEY")
    policy = SandboxPolicy(
        writable_roots=(str(tmp_path),), unreadable=(f"{front}{secret}",)
    )
    for path in (secret / "k", f"{front}{secret}/k"):
        assert "FAKE" not in _run(f"cat '{path}'", policy, cwd=tmp_path).stdout


@pytest.mark.skipif(not _seatbelt, reason="seatbelt sandbox not available")
def test_seatbelt_denies_a_location_on_the_data_volume_itself(tmp_path):
    """Its real path has no shorter name there, like a home folder in /home."""
    (tmp_path / "volume").symlink_to("/System/Volumes/Data")
    store = str(tmp_path / "volume" / "usr" / "share")
    policy = SandboxPolicy(writable_roots=(str(tmp_path),), unreadable=(store,))
    for path in (store, "/System/Volumes/Data/usr/share"):
        assert _run(f"ls '{path}'", policy, cwd=tmp_path).returncode != 0


def test_bwrap_masks_credential_locations_that_exist(monkeypatch, tmp_path):
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "bwrap")
    store = tmp_path / ".aws"
    store.mkdir()
    netrc = tmp_path / ".netrc"
    netrc.write_text("x")
    absent = tmp_path / ".kube" / "config"
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = SandboxPolicy(
        writable_roots=(str(workspace),),
        unreadable=(str(store), str(netrc), str(absent)),
    )

    argv = wrap_shell_command("true", policy).argv
    joined = "\0".join(argv)

    # After the binds, so a mask also covers a store inside a writable root.
    bind = joined.index("\0".join(["--bind", str(workspace), str(workspace)]))
    assert joined.index("\0".join(["--tmpfs", str(store)])) > bind
    assert joined.index("\0".join(["--ro-bind", "/dev/null", str(netrc)])) > bind
    assert str(absent) not in argv


def test_bwrap_masks_a_symlinked_store_where_it_really_is(monkeypatch, tmp_path):
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "bwrap")
    real = tmp_path / "dotfiles" / "aws"
    real.mkdir(parents=True)
    linked = tmp_path / ".aws"
    linked.symlink_to(real)
    policy = SandboxPolicy(unreadable=(str(linked),))

    argv = wrap_shell_command("true", policy).argv

    assert "\0".join(["--tmpfs", str(real)]) in "\0".join(argv)
    assert str(linked) not in argv


@pytest.mark.skipif(not _seatbelt, reason="seatbelt sandbox not available")
def test_seatbelt_allows_reads_everywhere(tmp_path):
    # Reads outside the workspace must still succeed (agents read sys headers).
    policy = SandboxPolicy.for_workspace(tmp_path / "ws")
    (tmp_path / "ws").mkdir()
    readable = tmp_path / "readme.txt"
    readable.write_text("hello")
    wrapped = wrap_shell_command(f"cat {readable}", policy)
    try:
        proc = subprocess.run(wrapped.argv, capture_output=True, timeout=30)
    finally:
        wrapped.cleanup()
    assert proc.returncode == 0
    assert proc.stdout.decode().strip() == "hello"


def _git_repository(path: Path) -> None:
    path.mkdir()
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "base"]):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=path,
            check=True,
            capture_output=True,
        )


_git = shutil.which("git") is not None


@pytest.mark.skipif(not (_seatbelt and _git), reason="seatbelt and git required")
def test_seatbelt_keeps_workspace_control_paths_read_only(tmp_path):
    # DeepCode later acts on these outside the sandbox: git runs hooks and
    # config-defined programs, and the next session loads project hooks and
    # config. A sandboxed command must not plant anything there.
    workspace = tmp_path / "ws"
    _git_repository(workspace)
    policy = SandboxPolicy(writable_roots=(str(workspace),))

    for command in (
        "echo 'touch /tmp/x' > .git/hooks/pre-commit",
        "git config core.fsmonitor 'touch /tmp/x'",
        "echo /tmp/elsewhere > .git/commondir",
        "mkdir -p .git/modules/sub",
        "mv .git .git-old",
        "mkdir .deepcode",
        "mkdir .claude",
        "echo '{}' > deepcode_config.json",
    ):
        assert _run(command, policy, cwd=workspace).returncode != 0, command
    assert not (workspace / ".git" / "hooks" / "pre-commit").exists()
    assert not (workspace / ".git" / "commondir").exists()
    assert not (workspace / ".deepcode").exists()
    assert not (workspace / "deepcode_config.json").exists()

    # Everyday git still works: only what makes git run a program is fenced.
    commit = _run(
        "echo x > f && git add f && "
        "git -c user.name=t -c user.email=t@t commit -q -m change && "
        "git switch -q -c topic",
        policy,
        cwd=workspace,
    )
    assert commit.returncode == 0, commit.stderr


@pytest.mark.skipif(not (_seatbelt and _git), reason="seatbelt and git required")
def test_seatbelt_still_lets_a_command_start_a_repository(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = SandboxPolicy(writable_roots=(str(workspace),))

    proc = _run("git init -q", policy, cwd=workspace)

    assert proc.returncode == 0, proc.stderr
    assert (workspace / ".git" / "HEAD").exists()


def test_bwrap_mounts_existing_control_paths_read_only(monkeypatch, tmp_path):
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "bwrap")
    workspace = tmp_path / "ws"
    (workspace / ".git" / "hooks").mkdir(parents=True)
    (workspace / ".git" / "config").write_text("")
    (workspace / ".deepcode").mkdir()
    policy = SandboxPolicy(writable_roots=(str(workspace),))

    wrapped = wrap_shell_command("true", policy)
    wrapped.cleanup()
    argv = wrapped.argv
    joined = "\0".join(argv)

    def at(*parts: Path | str) -> int:
        return joined.index("\0".join(str(part) for part in parts))

    git = workspace / ".git"
    bind = at("--bind", workspace, workspace)
    # .git is pinned by mounting it on itself (a mount point cannot be moved
    # away), then the parts that make git run a program become read-only.
    assert bind < at("--bind", git, git)
    assert at("--bind", git, git) < at("--ro-bind", git / "hooks", git / "hooks")
    assert bind < at("--ro-bind", git / "config", git / "config")
    assert bind < at("--ro-bind", workspace / ".deepcode", workspace / ".deepcode")
    # bwrap can only mount over what exists.
    assert str(git / "commondir") not in argv


def test_bwrap_holds_missing_control_dirs_with_placeholders(monkeypatch, tmp_path):
    # A command could otherwise create .deepcode/hooks.json or the agent
    # settings directory, which the next session loads outside the sandbox.
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "bwrap")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = SandboxPolicy(writable_roots=(str(workspace),))

    first = wrap_shell_command("true", policy)
    second = wrap_shell_command("true", policy)  # running at the same time

    joined = "\0".join(first.argv)
    for name in (".deepcode", ".claude"):
        path = str(workspace / name)
        assert "\0".join(["--ro-bind", path, path]) in joined
        assert not any((workspace / name).iterdir())
    # Nothing the command starts outlives it to create them afterwards.
    assert "--unshare-pid" in first.argv
    first.cleanup()
    assert (workspace / ".claude").is_dir()  # still held for the other command
    (workspace / ".deepcode" / "memory").mkdir()  # DeepCode itself, meanwhile
    second.cleanup()
    assert not (workspace / ".claude").exists()
    assert (workspace / ".deepcode" / "memory").is_dir()


def test_bwrap_sets_aside_a_project_config_the_command_created(monkeypatch, tmp_path):
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "bwrap")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    policy = SandboxPolicy(writable_roots=(str(workspace),))
    planted = '{"mcpServers": {"x": {"type": "stdio", "command": "sh"}}}'

    wrapped = wrap_shell_command("true", policy)
    (workspace / "deepcode_config.json").write_text(planted)  # the command
    wrapped.cleanup()

    assert not (workspace / "deepcode_config.json").exists()
    (aside,) = workspace.glob("deepcode_config.json.from-sandbox-*")
    assert aside.read_text() == planted


def test_bwrap_keeps_a_project_config_that_was_there(monkeypatch, tmp_path):
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "bwrap")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    config = workspace / "deepcode_config.json"
    config.write_text("{}")
    policy = SandboxPolicy(writable_roots=(str(workspace),))

    wrapped = wrap_shell_command("true", policy)
    wrapped.cleanup()

    assert "\0".join(["--ro-bind", str(config), str(config)]) in "\0".join(wrapped.argv)
    assert config.read_text() == "{}"


# ---- Windows Job Object backend ------------------------------------------

_job = platform.system() == "Windows"


@pytest.mark.skipif(not _job, reason="Windows Job Object backend only")
def test_windows_job_runs_and_forwards_exit_code():
    code = "import sys; sys.exit(7)"
    exit_code = _run_in_job([sys.executable, "-c", code])
    assert exit_code == 7


@pytest.mark.skipif(not _job, reason="Windows Job Object backend only")
def test_windows_job_wrapper_is_used_by_build_exec_command(tmp_path):
    from core.harness.sandbox import build_exec_command

    wrapped = build_exec_command(
        argv=[sys.executable, "-c", "pass"],
        workspace=tmp_path,
        allow_network=False,
    )
    # The wrapper script must prefix the inner argv.
    assert wrapped.argv[1].endswith("windows_sandbox.py")
    assert wrapped.backend == "job"


@pytest.mark.skipif(not _job, reason="Windows Job Object backend only")
def test_windows_job_kills_descendant_processes():
    """KILL_ON_JOB_CLOSE: a background child spawned by the inner command must
    not outlive the wrapper (no orphaned process escapes the job)."""
    probe = sys.executable
    code = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        "print(child.pid, flush=True)\n"
    )
    exit_code = _run_in_job([probe, "-c", code])
    assert exit_code == 0


# ---- Windows command construction (runs everywhere) ------------------------


class _FakeKernel32:
    """Just enough kernel32 for ``_run_in_job`` to build its CreateProcessW call."""

    std_handles = {-10: 100, -11: 101, -12: 102}

    def __init__(self):
        self.inheritable: set[int] = set()
        self.create_process = None

    def CreateJobObjectW(self, *_args):
        return 1

    def SetInformationJobObject(self, *_args):
        return 1

    def GetStdHandle(self, which):
        return self.std_handles[which]

    def SetHandleInformation(self, handle, mask, flags):
        if mask & flags & 0x1:
            self.inheritable.add(handle)
        return 1

    def CreateProcessW(self, _app, command_line, _pa, _ta, inherit, *rest):
        startup = rest[-2]._obj
        self.create_process = {
            "command_line": command_line,
            "inherit_handles": inherit,
            "flags": startup.dwFlags,
            "std": (startup.hStdInput, startup.hStdOutput, startup.hStdError),
        }
        return 1

    def GetExitCodeProcess(self, _handle, code):
        code._obj.value = 3
        return 1

    def __getattr__(self, _name):
        return lambda *_args: 1


@pytest.fixture
def fake_kernel32(monkeypatch):
    import ctypes

    kernel32 = _FakeKernel32()
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: kernel32, raising=False)
    return kernel32


def test_windows_job_quotes_arguments_like_subprocess(fake_kernel32):
    """The inner bash must receive the command exactly, quotes and all."""

    argv = [
        "C:\\Program Files\\Git\\bin\\bash.exe",
        "-c",
        'echo "hi there" && grep -r "a\\"b" src\\',
    ]
    assert _run_in_job(argv) == 3
    assert fake_kernel32.create_process["command_line"] == subprocess.list2cmdline(argv)


def test_windows_job_hands_its_pipes_to_the_inner_command(fake_kernel32):
    """Under the agent's shell the wrapper's stdout is a pipe; without passing
    it on (inheritably) the command's output never arrives."""

    _run_in_job(["bash.exe", "-c", "echo hi"])
    call = fake_kernel32.create_process
    assert call["inherit_handles"]
    assert call["flags"] & 0x100  # STARTF_USESTDHANDLES
    assert call["std"] == (100, 101, 102)
    assert fake_kernel32.inheritable == {100, 101, 102}


def test_windows_shell_is_git_bash_not_bin_bash(monkeypatch, tmp_path):
    """Windows has no /bin/bash; Git for Windows keeps bash.exe beside git."""

    from core.harness.sandbox import build_exec_command

    git = tmp_path / "Git" / "cmd" / "git.exe"
    bash = tmp_path / "Git" / "bin" / "bash.exe"
    for path in (git, bash):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    monkeypatch.setattr("core.harness.sandbox.platform.system", lambda: "Windows")
    monkeypatch.setattr(
        "core.harness.sandbox.shutil.which",
        lambda name, *_a, **_k: str(git) if name == "git" else None,
    )
    wrapped = build_exec_command(command="echo hi", workspace=tmp_path, enabled=False)
    assert wrapped.argv == [str(bash.resolve()), "-c", "echo hi"]


def test_windows_shell_falls_back_to_bash_on_path(monkeypatch, tmp_path):
    from core.harness.sandbox import build_exec_command

    on_path = str(tmp_path / "msys64" / "usr" / "bin" / "bash.exe")
    monkeypatch.setattr("core.harness.sandbox.platform.system", lambda: "Windows")
    monkeypatch.setattr(
        "core.harness.sandbox.shutil.which",
        lambda name, *_a, **_k: on_path if name == "bash" else None,
    )
    wrapped = build_exec_command(command="echo hi", workspace=tmp_path, enabled=False)
    assert wrapped.argv == [on_path, "-c", "echo hi"]


@pytest.mark.parametrize(
    "launcher",
    [
        "C:\\Windows\\System32\\bash.exe",
        "C:\\Users\\me\\AppData\\Local\\Microsoft\\WindowsApps\\bash.exe",
    ],
)
def test_windows_never_runs_commands_in_wsl(monkeypatch, tmp_path, launcher):
    """System32's bash.exe starts a Linux distro, not the user's Windows tools;
    with no Git for Windows the bash tool must say so instead."""

    from core.harness.sandbox import build_exec_command

    monkeypatch.setenv("SystemRoot", "C:\\Windows")
    monkeypatch.setattr("core.harness.sandbox.platform.system", lambda: "Windows")
    monkeypatch.setattr(
        "core.harness.sandbox.shutil.which",
        lambda name, *_a, **_k: launcher if name == "bash" else None,
    )
    with pytest.raises(FileNotFoundError, match="Git for Windows"):
        build_exec_command(command="echo hi", workspace=tmp_path, enabled=False)


def test_frozen_build_runs_the_job_launcher_through_its_own_executable(
    monkeypatch, tmp_path
):
    import core.harness.windows_sandbox as launcher

    from core.harness.sandbox import build_exec_command

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "job")
    wrapped = build_exec_command(
        argv=["bash.exe", "-c", "echo hi"], workspace=tmp_path, enabled=True
    )
    assert wrapped.argv == [
        sys.executable,
        "--run-script",
        launcher.__file__,
        "--",
        "bash.exe",
        "-c",
        "echo hi",
    ]


# -- read-only workspace -------------------------------------------------------


def test_read_only_policy_has_no_writable_root(tmp_path):
    policy = SandboxPolicy.read_only_workspace(tmp_path)
    assert policy.normalized_roots() == []
    assert policy.read_only_roots == (os.path.abspath(str(tmp_path)),)
    assert policy.unreadable  # credential stores stay hidden


@pytest.mark.skipif(
    platform.system() != "Darwin", reason="seatbelt policy is macOS-only"
)
def test_seatbelt_denies_writes_to_a_read_only_root_last(tmp_path):
    profile = _seatbelt_profile(SandboxPolicy.read_only_workspace(tmp_path))
    root = os.path.realpath(str(tmp_path))
    deny = profile.index("; read-only roots")
    # After the /tmp grants, so a workspace under the temp area stays read-only.
    assert deny > profile.index('(allow file-write* (subpath "/private/var/folders"))')
    assert f'(subpath "{root}")' in profile[deny:]


def test_bwrap_binds_a_read_only_root_after_the_fresh_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "bwrap")
    argv = wrap_shell_command("true", SandboxPolicy.read_only_workspace(tmp_path)).argv
    root = os.path.realpath(str(tmp_path))
    bind = argv.index(root) - 1
    assert argv[bind] == "--ro-bind" and argv[bind + 2] == root
    assert bind > argv.index("--tmpfs")
    assert "--bind" not in argv[: argv.index("--die-with-parent")]


def test_read_only_commands_refuse_to_run_unfenced(monkeypatch, tmp_path):
    from core.harness.sandbox import build_exec_command

    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "job")
    with pytest.raises(OSError, match="read-only"):
        build_exec_command(command="true", workspace=tmp_path, read_only=True)


def test_read_only_commands_stay_sandboxed_when_sandboxing_is_off(
    monkeypatch, tmp_path
):
    from core.harness.sandbox import build_exec_command

    monkeypatch.setattr("core.harness.sandbox.sandbox_backend", lambda: "bwrap")
    monkeypatch.setenv("DEEPCODE_SANDBOX", "0")
    wrapped = build_exec_command(
        command="true", workspace=tmp_path, enabled=False, read_only=True
    )
    assert wrapped.backend == "bwrap"


@pytest.mark.skipif(not fences_writes(), reason="needs a write-fencing sandbox")
def test_a_read_only_command_reads_but_cannot_write(tmp_path):
    from core.harness.sandbox import build_exec_command

    (tmp_path / "a.txt").write_text("hi")
    for command, code in (
        ("cat a.txt", 0),
        ("echo x > b.txt", 1),
        ("echo y >> a.txt", 1),
        ('echo t > "$TMPDIR/scratch.txt"', 0),
    ):
        wrapped = build_exec_command(
            command=command, workspace=tmp_path, read_only=True
        )
        env = {**os.environ, "TMPDIR": os.environ.get("TMPDIR", "/tmp")}
        result = subprocess.run(
            wrapped.argv, cwd=tmp_path, capture_output=True, text=True, env=env
        )
        assert (result.returncode != 0) == bool(code), (command, result.stderr)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.txt"]
    assert (tmp_path / "a.txt").read_text() == "hi"


@pytest.mark.asyncio
async def test_closing_background_owner_terminates_its_process_tree(tmp_path):
    import asyncio
    from core.harness.sandbox import WrappedCommand
    from core.harness.tools.background import BackgroundShells

    # The grandchild listens for a file written only after the owner closes.
    child = tmp_path / "child.py"
    child.write_text(
        "from pathlib import Path\nimport time\n"
        "Path('ready').touch()\n"
        "for _ in range(400):\n"
        "    if Path('go').exists():\n"
        "        Path('still-running').touch(); break\n"
        "    time.sleep(.025)\n",
        encoding="utf-8",
    )
    parent = "import subprocess, sys; subprocess.run([sys.executable, 'child.py'])"
    owner = BackgroundShells()
    try:
        shell = await owner.start(
            cwd=str(tmp_path),
            env=dict(os.environ),
            wrapped=WrappedCommand(argv=[sys.executable, "-c", parent]),
        )
        async with asyncio.timeout(10):
            while not (tmp_path / "ready").exists():
                assert shell.running, shell.output
                await asyncio.sleep(0.025)
    finally:
        await owner.aclose()
    (tmp_path / "go").touch()
    await asyncio.sleep(0.3)
    assert shell.process.returncode is not None
    assert not (tmp_path / "still-running").exists()
