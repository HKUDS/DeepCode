"""Choose a SQLite journal mode that matches where the database lives.

WAL keeps its wal-index in an mmap'd ``-shm`` file and relies on coherent
shared memory plus reliable POSIX locks. Network filesystems provide neither:
a peer host can truncate the ``-shm`` during recovery and the next read dies
with ``SIGBUS``. SQLite's own documentation says WAL does not work over a
network filesystem; on those mounts this module selects the rollback journal
(``TRUNCATE``) instead.

Detection is best-effort and fails open to the status quo (WAL): an unknown
filesystem keeps the previous behaviour. ``DEEPCODE_SQLITE_JOURNAL_MODE``
forces ``wal`` or ``truncate`` for field diagnosis.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from loguru import logger

_ENV_VAR = "DEEPCODE_SQLITE_JOURNAL_MODE"
_VALID_OVERRIDES = frozenset({"auto", "wal", "truncate"})
_TRUNCATE = "truncate"
_WAL = "wal"

# Linux ``statfs`` f_type values for filesystems that may be remote. FUSE is
# included because sshfs and cloud mounts are common; treating a local FUSE
# mount as network only costs some write throughput, while the reverse can
# corrupt the database.
_LINUX_NETWORK_MAGIC = {
    0x6969: "nfs",
    0x517B: "smb",
    0xFF534D42: "cifs",
    0xFE534D42: "smb2",
    0x73757245: "coda",
    0x564C: "ncp",
    0x5346414F: "afs",
    0x01021997: "9p",
    0x00C36400: "ceph",
    0x65735546: "fuse",
}

_MACOS_NETWORK_FSTYPES = frozenset(
    {
        "afpfs",
        "cddafs",
        "cifs",
        "fusefs",
        "macfuse",
        "nfs",
        "osxfuse",
        "smbfs",
        "webdav",
    }
)


def journal_mode_for_path(path: Path | str) -> str:
    """Return ``"wal"`` on local storage and ``"truncate"`` on network mounts.

    ``DEEPCODE_SQLITE_JOURNAL_MODE`` overrides detection with ``wal`` or
    ``truncate``; ``auto`` (and an unset value) means detect.
    """

    override = os.environ.get(_ENV_VAR, "").strip().lower()
    if override in {_WAL, _TRUNCATE}:
        return override
    if override and override not in _VALID_OVERRIDES:
        logger.warning(
            "invalid {}={!r}; expected wal, truncate, or auto; using detection",
            _ENV_VAR,
            override,
        )
    return _TRUNCATE if is_network_filesystem(path) else _WAL


def is_network_filesystem(path: Path | str) -> bool:
    """Best-effort: is ``path`` on a mount where WAL is unsafe?"""

    text = str(path)
    # UNC / double-slash paths are remote even when statfs is unavailable.
    if text.startswith(("\\\\", "//")) and not text.startswith("\\\\?\\"):
        return True
    if text.casefold().startswith("\\\\?\\unc\\"):
        return True
    try:
        if os.name == "nt":
            return _windows_drive_is_remote(path)
        return _is_network_fstype(_posix_filesystem_type(path))
    except (AttributeError, OSError, ValueError, ctypes.ArgumentError) as exc:
        logger.debug("could not classify filesystem for {}: {}", path, exc)
        return False


def _is_network_fstype(fstype: str | None) -> bool:
    if not fstype:
        return False
    name = fstype.strip().lower()
    if name.startswith("magic:"):
        try:
            return int(name.split(":", 1)[1], 16) in _LINUX_NETWORK_MAGIC
        except ValueError:
            return False
    return name in _MACOS_NETWORK_FSTYPES or name.startswith(
        ("nfs", "smb", "cifs", "afp", "webdav", "fuse", "osxfuse", "macfuse")
    )


def _windows_drive_is_remote(path: Path | str) -> bool:
    drive, _ = os.path.splitdrive(str(path))
    if not drive:
        return False
    if drive.startswith("\\\\?\\UNC\\"):
        return True
    drive = drive.removeprefix("\\\\?\\")
    if drive.startswith("\\\\"):
        return True
    root = drive if drive.endswith("\\") else drive + "\\"
    # DRIVE_REMOTE == 4; an unknown drive type (0) stays on the safe default.
    return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root)) == 4


def _posix_filesystem_type(path: Path | str) -> str | None:
    probe = _existing_ancestor(path)
    if probe is None:
        return None
    if sys.platform == "darwin":
        return _macos_fstype(probe)
    if sys.platform.startswith("linux"):
        return _linux_fstype(probe)
    return None


def _existing_ancestor(path: Path | str) -> Path | None:
    probe = Path(path).expanduser()
    try:
        probe = probe.resolve()
    except OSError:
        probe = probe.absolute()
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return probe if probe.exists() else None


def _linux_fstype(path: Path) -> str | None:
    libc = ctypes.CDLL(None, use_errno=True)
    buffer = ctypes.create_string_buffer(256)
    if libc.statfs(os.fsencode(path), ctypes.byref(buffer)) != 0:
        return None
    # f_type is the first field of struct statfs on Linux.
    magic = ctypes.c_long.from_buffer(buffer).value & 0xFFFFFFFF
    return f"magic:{magic:#x}"


class _MacStatfs(ctypes.Structure):
    _fields_ = [
        ("f_bsize", ctypes.c_uint32),
        ("f_iosize", ctypes.c_int32),
        ("f_blocks", ctypes.c_uint64),
        ("f_bfree", ctypes.c_uint64),
        ("f_bavail", ctypes.c_uint64),
        ("f_files", ctypes.c_uint64),
        ("f_ffree", ctypes.c_uint64),
        ("f_fsid", ctypes.c_int32 * 2),
        ("f_owner", ctypes.c_uint32),
        ("f_type", ctypes.c_uint32),
        ("f_flags", ctypes.c_int32),
        ("f_subtype", ctypes.c_uint32),
        ("f_fstypename", ctypes.c_char * 16),
        ("f_mntonname", ctypes.c_char * 1024),
        ("f_mntfromname", ctypes.c_char * 1024),
        ("f_flags_ext", ctypes.c_uint32),
        ("f_reserved", ctypes.c_uint32 * 7),
    ]


def _macos_fstype(path: Path) -> str | None:
    libc = ctypes.CDLL(None, use_errno=True)
    buffer = _MacStatfs()
    statfs = libc.statfs64
    statfs.argtypes = [ctypes.c_char_p, ctypes.POINTER(_MacStatfs)]
    statfs.restype = ctypes.c_int
    if statfs(os.fsencode(path), ctypes.byref(buffer)) != 0:
        return None
    return buffer.f_fstypename.decode("utf-8", "replace").strip().lower() or None


__all__ = ["is_network_filesystem", "journal_mode_for_path"]
