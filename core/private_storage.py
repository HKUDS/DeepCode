"""User-private filesystem primitives for DeepCode runtime state.

DeepCode stores transcripts, credentials, execution state, and command history
under its user data directory.  Callers use these helpers instead of relying on
the process umask, which is commonly permissive on desktop systems.

POSIX permissions are repaired to ``0700`` for directories and ``0600`` for
regular files.  On Windows the current user is granted full control and the
inherited access entries are then stripped; the restriction is applied in a
fail-safe order so a failed grant leaves the inherited ACLs untouched and the
path stays accessible.
"""

from __future__ import annotations

import os
import stat
import subprocess
import threading
import time
from functools import lru_cache
from pathlib import Path

PRIVATE_DIRECTORY_MODE = 0o700
PRIVATE_FILE_MODE = 0o600

# ``harden_private_tree`` is a repair sweep, not part of the write path: every
# path DeepCode creates is restricted when it is created.  Re-walking a mature
# session tree on each start costs one ``icacls`` process per entry, which took
# the interactive client twenty seconds to draw on a few hundred sessions and
# only gets worse as the tree grows.  The sweep therefore runs at most once per
# interval on Windows; the stamp records when it last completed.  Callers that
# need an immediate repair pass ``force=True``.
_ACL_SWEEP_STAMP_NAME = ".acl-sweep"
_ACL_SWEEP_INTERVAL_SECONDS = 7 * 24 * 60 * 60


class UnsafePrivateFileError(OSError):
    """A private-state path is not a regular file owned by this path entry."""


_WINDOWS_BROAD_ACCESS_SIDS = (
    "*S-1-1-0",  # Everyone
    "*S-1-5-11",  # Authenticated Users
    "*S-1-5-32-545",  # BUILTIN\\Users
)


@lru_cache(maxsize=1)
def _windows_identity() -> str | None:
    """Return the fully-qualified current user (``DOMAIN\\user``) on Windows."""

    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        get_name = ctypes.WinDLL("secur32", use_last_error=True).GetUserNameExW
        get_name.argtypes = (
            wintypes.ULONG,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.ULONG),
        )
        get_name.restype = wintypes.BOOL
        size = wintypes.ULONG(0)
        # NameSamCompatible (2) yields DOMAIN\user, the form icacls accepts.
        get_name(2, None, ctypes.byref(size))
        if size.value <= 1:
            return None
        buffer = ctypes.create_unicode_buffer(size.value)
        if not get_name(2, buffer, ctypes.byref(size)):
            return None
        principal = buffer.value.strip()
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    return principal or None


@lru_cache(maxsize=1)
def _windows_icacls() -> str | None:
    """Resolve the trusted system icacls executable without consulting PATH."""

    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        get_system_directory = ctypes.WinDLL(
            "kernel32", use_last_error=True
        ).GetSystemDirectoryW
        get_system_directory.argtypes = (wintypes.LPWSTR, wintypes.UINT)
        get_system_directory.restype = wintypes.UINT
        buffer = ctypes.create_unicode_buffer(32_768)
        length = get_system_directory(buffer, len(buffer))
        if length <= 0 or length >= len(buffer):
            return None
        executable = Path(buffer.value) / "icacls.exe"
        return os.fspath(executable) if executable.is_file() else None
    except (AttributeError, OSError, TypeError, ValueError):
        return None


_ICACLS_TIMEOUT_SECONDS = 15.0
# How long the caller waits for the whole spawn before giving up and leaving the
# ACLs as they are.  See _run_icacls for why that wait has to exist.
_ICACLS_ABANDON_AFTER_SECONDS = _ICACLS_TIMEOUT_SECONDS + 5.0
# A restriction is a grant, a strip and a cleanup.  Each may be abandoned when
# process creation itself stalls, so the three calls share one budget: three
# 20-second waits in a row would add up to the exact minute a test watchdog
# allows and turn a degraded host into a wedged run.
_ACL_TOTAL_BUDGET_SECONDS = 10.0
# Back off bulk sweeps after an abandoned spawn. New files still get their
# creation-time ACL attempt regardless of another operation's failure.
_sweep_retry_after = 0.0
_SWEEP_STALL_BACKOFF = 120.0


def _run_icacls(
    executable: str,
    path: Path,
    *arguments: str,
    abandon_after: float | None = None,
) -> bool:
    """Run one bounded icacls operation and report whether it succeeded.

    Bounded end to end: both the child's run *and* its creation are covered, because
    the caller must never be able to hang here.  ``subprocess``'s own ``timeout``
    only starts once the process exists, and ``CreateProcess`` itself is unbounded,
    so the spawn runs on a daemon worker thread that may be abandoned mid-flight.
    ``abandon_after`` shortens that wait when the caller has a shared deadline.
    """

    global _sweep_retry_after
    completed = threading.Event()
    succeeded: list[bool] = []
    wait = _ICACLS_ABANDON_AFTER_SECONDS if abandon_after is None else abandon_after

    def _attempt() -> None:
        try:
            subprocess.run(
                [executable, os.fspath(path), *arguments],
                capture_output=True,
                text=True,
                encoding="mbcs",
                errors="replace",
                timeout=_ICACLS_TIMEOUT_SECONDS,
                check=True,
                # A detached service has no console to inherit. Avoid allocating
                # a new console for every ACL helper it launches.
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                stdin=subprocess.DEVNULL,
            )
            succeeded.append(True)
        except (OSError, subprocess.SubprocessError):
            succeeded.append(False)
        finally:
            completed.set()

    worker = threading.Thread(target=_attempt, name="deepcode-icacls", daemon=True)
    worker.start()
    if not completed.wait(max(0.0, wait)):
        _sweep_retry_after = time.monotonic() + _SWEEP_STALL_BACKOFF
        return False
    return bool(succeeded and succeeded[0])


def _restrict_windows_acl(path: Path) -> bool:
    """Restrict ``path`` to the current user, failing safe.

    The current user is granted full control **before** inherited access
    entries are stripped.  If the grant fails (service account, transient
    timeout, ...) the inherited ACLs are left untouched so the path stays
    accessible to the caller; the previous strip-first order could leave a
    path with no usable ACE and make it unopenable.
    """

    identity = _windows_identity()
    executable = _windows_icacls()
    if identity is None or executable is None:
        return False
    deadline = time.monotonic() + _ACL_TOTAL_BUDGET_SECONDS

    def attempt(*arguments: str) -> bool:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        return _run_icacls(
            executable,
            path,
            *arguments,
            abandon_after=min(_ICACLS_ABANDON_AFTER_SECONDS, remaining),
        )

    grant = f"{identity}:{'(OI)(CI)' if path.is_dir() else ''}F"
    if not attempt("/grant:r", grant):
        # Fail safe: keep the inherited ACLs; the path stays accessible.
        return False
    if not attempt("/inheritance:r"):
        # Strip failed: the path is merely less restricted, still usable.
        return False
    # ``/inheritance:r`` removes inherited ACEs but deliberately leaves
    # explicit entries alone. Remove the broad built-in principals as a final
    # best-effort step so hardening also repairs legacy explicit grants.
    return attempt("/remove", *_WINDOWS_BROAD_ACCESS_SIDS)


def _open_private_descriptor(target: Path, flags: int) -> tuple[int, bool]:
    """Open ``target`` and atomically report whether this call created it."""

    open_flags = flags | getattr(os, "O_NOFOLLOW", 0)
    if not flags & os.O_CREAT or flags & os.O_EXCL:
        descriptor = os.open(target, open_flags, PRIVATE_FILE_MODE)
        return descriptor, bool(flags & os.O_CREAT)

    # A pre-open exists() check races with another creator. First attempt an
    # exclusive creation; if the path already exists, open it without O_CREAT
    # so a concurrent delete is observable and can retry the decision.
    while True:
        try:
            descriptor = os.open(
                target,
                open_flags | os.O_EXCL,
                PRIVATE_FILE_MODE,
            )
            return descriptor, True
        except FileExistsError:
            try:
                descriptor = os.open(
                    target,
                    open_flags & ~os.O_CREAT,
                    PRIVATE_FILE_MODE,
                )
            except FileNotFoundError:
                continue
            return descriptor, False


def ensure_private_directory(path: Path | str) -> Path:
    """Create ``path`` and make every newly created component user-private."""

    directory = Path(path)
    missing: list[Path] = []
    cursor = directory
    while not cursor.exists() and cursor != cursor.parent:
        missing.append(cursor)
        cursor = cursor.parent

    for component in reversed(missing):
        component.mkdir(mode=PRIVATE_DIRECTORY_MODE, exist_ok=True)
        _chmod(component, PRIVATE_DIRECTORY_MODE, force=True)

    was_missing = not directory.exists()
    directory.mkdir(parents=True, exist_ok=True, mode=PRIVATE_DIRECTORY_MODE)
    # Restrict only what this call actually created. An existing directory was
    # restricted at its own creation; re-running icacls on it on every open
    # costs two subprocesses without changing the ACL.
    _chmod(directory, PRIVATE_DIRECTORY_MODE, force=was_missing)
    return directory


def open_private_file(
    path: Path | str, flags: int, *, private_directory: bool = True
) -> int:
    """Open a private regular file without following a final symlink.

    ``private_directory=False`` leaves the folder as it is: it belongs to the
    person, such as a project, and others may have to read it.
    """

    target = Path(path)
    if private_directory:
        ensure_private_directory(target.parent)
    descriptor, created = _open_private_descriptor(target, flags)
    try:
        metadata = target.lstat()
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or not stat.S_ISREG(opened.st_mode):
            raise UnsafePrivateFileError("private storage path must be a regular file")
        if not os.path.samestat(metadata, opened):
            raise UnsafePrivateFileError(
                "private storage path changed while it was being opened"
            )
        if os.name != "nt":
            os.fchmod(descriptor, PRIVATE_FILE_MODE)
        if created:
            _restrict_windows_acl(target)
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def open_existing_private_file(
    path: Path | str,
    flags: int = os.O_RDONLY,
) -> int:
    """Open one existing regular file without following symbolic links.

    The pre-open ``lstat`` gives callers a clear fail-closed result for links
    and other special files. ``O_NOFOLLOW`` closes the common replacement
    race where the platform supports it, while the descriptor identity check
    covers platforms that do not expose that flag. Historical POSIX modes are
    repaired on the already-open descriptor before any bytes are read.
    """

    target = Path(path)
    metadata = target.lstat()
    if not stat.S_ISREG(metadata.st_mode):
        raise UnsafePrivateFileError("private storage path must be a regular file")

    open_flags = flags | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(target, open_flags)
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(metadata, opened):
            raise UnsafePrivateFileError(
                "private storage path changed while it was being opened"
            )
        if os.name != "nt":
            os.fchmod(descriptor, PRIVATE_FILE_MODE)
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def ensure_private_file(path: Path | str) -> None:
    """Repair one existing regular file without following symbolic links."""
    _repair_private_file(Path(path))


def _repair_private_file(target: Path) -> bool:
    try:
        metadata = target.lstat()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if stat.S_ISREG(metadata.st_mode):
        return _chmod(target, PRIVATE_FILE_MODE, force=True)
    return True


def _acl_sweep_is_fresh(base: Path) -> bool:
    """Report whether the last repair sweep is recent enough to skip."""

    if os.name != "nt":
        return False
    try:
        stamp = (base / _ACL_SWEEP_STAMP_NAME).lstat()
    except OSError:
        return False
    # Before Python 3.13, time.time() on Windows advances in steps of about 16 ms
    # and file times do not, so a stamp written just now can look a little newer
    # than the clock.
    age = time.time() - stamp.st_mtime
    return stat.S_ISREG(stamp.st_mode) and -1 <= age < _ACL_SWEEP_INTERVAL_SECONDS


def _mark_acl_sweep(base: Path) -> None:
    """Record a completed sweep so the next start can skip it.

    Best-effort: losing the stamp only means the next start sweeps again.
    """

    if os.name != "nt":
        return
    try:
        atomic_write_private_json(base / _ACL_SWEEP_STAMP_NAME, int(time.time()))
    except OSError:
        pass


def harden_private_tree(root: Path | str, *, force: bool = False) -> Path:
    """Repair a DeepCode-owned tree while refusing to traverse symlinks.

    The repair runs at most once per :data:`_ACL_SWEEP_INTERVAL_SECONDS` on
    Windows because it sits in the client's startup path while every entry it
    touches is already restricted at creation.  Pass ``force=True`` to repair
    a tree immediately.
    """

    base = ensure_private_directory(root)
    if _is_directory_link(base):
        raise UnsafePrivateFileError("private storage root must not be a link")
    previous_backoff = _sweep_retry_after
    if os.name == "nt" and not force and time.monotonic() < previous_backoff:
        return base
    if not force and _acl_sweep_is_fresh(base):
        return base

    if os.name == "nt":
        # Invalidate even a fresh stamp before a forced retry. A failed or
        # interrupted sweep must be retried at the next startup.
        try:
            (base / _ACL_SWEEP_STAMP_NAME).unlink(missing_ok=True)
        except OSError:
            # Read-only state must not prevent the repair attempt.
            pass
    complete = True

    def walk_error(_error: OSError) -> None:
        nonlocal complete
        complete = False

    for current, directories, files in os.walk(
        base, followlinks=False, onerror=walk_error
    ):
        current_path = Path(current)
        if not _chmod(current_path, PRIVATE_DIRECTORY_MODE, force=True):
            complete = False
        if _sweep_retry_after > previous_backoff:
            return base
        directories[:] = [
            name for name in directories if not _is_directory_link(current_path / name)
        ]
        for name in files:
            if not _repair_private_file(current_path / name):
                complete = False
            if _sweep_retry_after > previous_backoff:
                return base
    if complete:
        _mark_acl_sweep(base)
    return base


def _is_directory_link(path: Path) -> bool:
    """Treat symlinks and Windows junctions as traversal boundaries."""

    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(callable(is_junction) and is_junction())
    except OSError:
        # An unreadable/replaced entry is unsafe to traverse.
        return True


def _chmod(path: Path, mode: int, *, force: bool = False) -> bool:
    if os.name == "nt":
        # harden_private_tree (force=True) deliberately re-applies the
        # restriction even to existing paths (it repairs legacy trees whose
        # ACLs may be absent or permissive). Default callers pass force=False
        # so an already-restricted path is not re-churned on every open.
        return _restrict_windows_acl(path) if force else True
    try:
        os.chmod(path, mode, follow_symlinks=False)
    except (NotImplementedError, OSError):
        # Creation/opening will still fail naturally if the path is unusable.
        # Permission repair is best-effort for filesystems without chmod.
        return False
    return True


__all__ = [
    "PRIVATE_DIRECTORY_MODE",
    "PRIVATE_FILE_MODE",
    "UnsafePrivateFileError",
    "ensure_private_directory",
    "ensure_private_file",
    "harden_private_tree",
    "open_existing_private_file",
    "open_private_file",
]


def atomic_write_private_json(
    path: Path, value: object, *, private_directory: bool = True
) -> None:
    """Publish private JSON durably; callers own any cross-process mutation lock."""
    import json
    import uuid

    if private_directory:
        ensure_private_directory(path.parent)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    payload = (
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    ).encode()
    descriptor = open_private_file(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        private_directory=private_directory,
    )
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        if os.name != "nt":
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)
