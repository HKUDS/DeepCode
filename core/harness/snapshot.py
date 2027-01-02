"""What a folder's files were before and after each Turn, to go back to.

Each folder has a git directory of DeepCode's own, pointed at the real files:

    git --git-dir=<own> --work-tree=<folder> ...

Everything recorded lands there; the folder's own ``.git`` is never written.
Its objects are read, so what is committed is not stored a second time. A
Turn is one ref: a commit of the files as the Turn left them, whose parent is
the files as it found them. Going back is recorded the same way, to undo it.

What git ignores when a Turn begins is not recorded, nor are files over
``MAX_FILE_BYTES`` and repositories nested in the folder. What of that is
there then, or cannot be read, is noted, so that nothing the user had is taken
for new. A folder too large to record quickly is left alone for a day.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import shutil
import stat
import subprocess
import threading
import time
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from itertools import chain
from pathlib import Path

from core.config import deepcode_home
from core.file_lock import exclusive_file_lock
from core.private_storage import ensure_private_directory

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 20_000
MAX_TOTAL_BYTES = 500 * 1024 * 1024
_GIT_TIMEOUT_S = 20.0
_DAY_S = 24 * 60 * 60
_KEPT_DAYS = 30

_CONFIG = """\
[core]
\thooksPath = /dev/null
\tfsmonitor = false
\ttrustctime = true
\tautocrlf = false
\tlooseCompression = 1
\tlogAllRefUpdates = false
"""
# Files come back byte for byte: no line-ending change, no filter program.
_ATTRIBUTES = "* -text -eol -filter -ident -working-tree-encoding\n"
_EXCLUDED = """\
.DS_Store
node_modules/
.venv/
venv/
__pycache__/
"""

# A file's git mode and content id.
Entry = tuple[str, str]


class FileHistoryError(RuntimeError):
    """Files could not be recorded, compared or brought back."""


class FilesChangedError(FileHistoryError):
    """A file is no longer as it was when going back was offered."""


class BlockedError(FileHistoryError):
    """This file cannot be written or removed where it was."""

    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.path = path


class HalfDoneError(FileHistoryError):
    """Going back failed, and so did putting these files back."""

    def __init__(self, paths: Sequence[str]) -> None:
        super().__init__(", ".join(paths))
        self.paths = tuple(paths)


class FolderTooLargeError(FileHistoryError):
    """The folder is left alone for a day."""


@dataclass(frozen=True, slots=True)
class FileChange:
    """One file some Turns changed, and what going back would do to it."""

    path: str
    # None: there was no such file.
    before: Entry | None
    now: Entry | None
    # The recorded steps that changed it.
    steps: tuple[str, ...]
    # Something else changed it too, between these steps or after them.
    changed_since: bool
    # The folder it is in that was there before, with nothing in it.
    folder: str | None = None


@dataclass(frozen=True, slots=True)
class TakenBack:
    changes: tuple[FileChange, ...] = ()
    # The asked-for steps there is a record of.
    recorded: frozenset[str] = frozenset()
    # Every file that is recorded now.
    known: frozenset[str] = frozenset()
    # Every file these steps changed.
    touched: frozenset[str] = frozenset()
    # Those with content nothing recorded, before the steps or now, and what
    # came since without being recorded: left alone. A folder ends in a slash.
    unrecorded: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class _Step:
    before: str
    # None: a crash cut it short.
    after: str | None
    # There when it began, but not recorded. A folder ends in a slash.
    hidden: frozenset[str]
    # The folders with nothing in them then.
    empty: frozenset[str]


class FileHistory:
    """The recorded steps of one folder."""

    def __init__(self, workspace: str | os.PathLike[str]) -> None:
        self.workspace = Path(workspace).resolve()
        digest = hashlib.sha256(os.fsencode(self.workspace)).hexdigest()[:16]
        self._store = _root() / digest
        # Set when the Turn a :meth:`begin` still records for was stopped.
        self.abandoned = False
        # What the last capture passed over: too large, not readable or a
        # repository of its own; and what git ignores.
        self._left_out: list[str] = []
        self._ignored: list[str] = []

    # -- recording ---------------------------------------------------------

    def begin(self, thread_id: str, step: str) -> None:
        """Record the files as a Turn finds them."""

        if self._is_off():
            return
        with self._locked():
            self._open(_ref(thread_id, step), self._capture(begins=True))

    def end(self, thread_id: str, step: str) -> None:
        """Record the files as the Turn left them."""

        if not (self._store / "HEAD").is_file():
            return
        with self._locked():
            if self._git("for-each-ref", _ref(thread_id, step)):
                self._close(_ref(thread_id, step), self._capture())
        _sweep_daily()

    def _open(self, ref: str, tree: str) -> None:
        hidden = self._hidden()
        empty, unreadable = self._empty_folders(set(hidden))
        about = {"hidden": hidden + unreadable, "empty": empty}
        note = f"{tree}\n\n{json.dumps(about)}"
        opened = self._git("commit-tree", tree, stdin=note.encode()).strip()
        self._git("update-ref", ref, opened)
        if self.abandoned:  # nobody will close it
            self._git("update-ref", "-d", ref)

    def _close(self, ref: str, tree: str) -> None:
        note = self._git("for-each-ref", "--format=%(contents)", ref)
        closed = self._git("commit-tree", tree, "-p", ref, stdin=note.encode())
        self._git("update-ref", ref, closed.strip())

    # -- going back --------------------------------------------------------

    def changes(self, thread_id: str, steps: Sequence[str]) -> TakenBack:
        """What taking back ``steps`` (oldest first) does to the files."""

        if not (self._store / "HEAD").is_file():
            return TakenBack()
        before: dict[str, Entry | None] = {}
        left: dict[str, Entry | None] = {}
        changed_by: dict[str, list[str]] = {}
        changed_since: set[str] = set()
        unrecorded: set[str] = set()
        folders: dict[str, str | None] = {}
        empty: set[str] = set()
        recorded: list[str] = []
        with self._locked():
            records = self._steps(thread_id, steps)
            first = next(records, None)
            if first is None:
                return TakenBack()
            tree = self._capture()
            now = self._entries(tree)
            unrecorded.update(
                name for name in self._left_out if not _covering(name, first[1].hidden)
            )
            for step, record in chain([first], records):
                recorded.append(step)
                empty |= record.empty
                for path, old, new in self._diff(record.before, record.after or tree):
                    if path not in before:
                        before[path] = old
                        if old is None:
                            folders[path] = _covering(path, empty)
                            if _covering(path, record.hidden):
                                unrecorded.add(path)
                    elif left[path] != old:
                        changed_since.add(path)
                    left[path] = new
                    changed_by.setdefault(path, []).append(step)
                    # A step a crash cut short has no end: what it did cannot
                    # be told from what came after it.
                    if record.after is None:
                        changed_since.add(path)
            unrecorded.update(path for path in before if self._is_hidden(path, now))
        changes = tuple(
            FileChange(
                path=path,
                before=old,
                now=now.get(path),
                steps=tuple(changed_by[path]),
                changed_since=path in changed_since or now.get(path) != left[path],
                folder=folders.get(path),
            )
            for path, old in sorted(before.items())
            if now.get(path) != old and path not in unrecorded
        )
        return TakenBack(
            changes,
            recorded=frozenset(recorded),
            known=frozenset(now),
            touched=frozenset(before),
            unrecorded=frozenset(unrecorded),
        )

    def restore(self, thread_id: str, step: str, changes: Iterable[FileChange]) -> None:
        """Put files back as they were, itself recorded as ``step``.

        Refused as a whole when one of them changed since ``changes`` was
        read; what a failure left half done is put back.
        """

        changes = tuple(changes)
        ref = _ref(thread_id, step)
        with self._locked():
            tree = self._capture()
            now = self._entries(tree)
            for change in changes:
                if now.get(change.path) != change.now or self._is_hidden(
                    change.path, now
                ):
                    raise FilesChangedError(change.path)
            self._require_contents(change.before for change in changes)
            self._open(ref, tree)
            try:
                self._write(
                    {change.path: change.before for change in changes},
                    leave={change.folder for change in changes if change.folder},
                )
                self._close(ref, self._tree_with(changes))
            except Exception as failure:
                with suppress(FileHistoryError, OSError, subprocess.SubprocessError):
                    self._write({change.path: change.now for change in changes})
                self._git("update-ref", "-d", ref)
                now = self._entries(self._capture())
                lost = [c.path for c in changes if now.get(c.path) != c.now]
                if lost:
                    raise HalfDoneError(lost) from failure
                raise

    def _tree_with(self, changes: Sequence[FileChange]) -> str:
        """The captured tree with these files as they were before: just what
        going back wrote, also where git ignores it."""

        entries = [(change.path, change.before) for change in changes]
        # What goes first, where a file and a folder change places.
        lines = [f"0 {'0' * 40}\t{path}\0" for path, entry in entries if not entry]
        lines += [f"{' '.join(entry)}\t{path}\0" for path, entry in entries if entry]
        self._git(
            *("update-index", "-z", "--replace", "--index-info"),
            stdin="".join(lines).encode(),
        )
        return self._git("write-tree").strip()

    def _write(
        self, targets: Mapping[str, Entry | None], *, leave: Collection[str] = ()
    ) -> None:
        for path, entry in targets.items():
            file = self.workspace / path
            if entry is not None or not os.path.lexists(file) or _is_folder(file):
                continue
            self._require_own_folder(file)
            file.unlink()
            for folder in file.parents:
                if (
                    folder == self.workspace
                    or f"{folder.relative_to(self.workspace).as_posix()}/" in leave
                ):
                    break
                try:
                    folder.rmdir()
                except OSError:
                    break
        private = self._private()
        modes: dict[Path, int] = {}
        index = bytearray()
        for path, entry in targets.items():
            if entry is None:
                continue
            file = self.workspace / path
            self._require_own_folder(file)
            if _is_folder(file):
                raise BlockedError(path)
            if file.is_file() and not file.is_symlink():
                modes[file] = stat.S_IMODE(file.stat().st_mode)
            elif path in private:
                modes[file] = 0o600
            index += f"{entry[0]} {entry[1]}\t{path}\0".encode()
        if not index:
            return
        temporary = self._store / "index.restore"
        leftovers = (temporary, temporary.with_name("index.restore.lock"))
        for leftover in leftovers:
            leftover.unlink(missing_ok=True)
        try:
            own = {"GIT_INDEX_FILE": str(temporary)}
            self._git("update-index", "-z", "--index-info", stdin=bytes(index), env=own)
            self._git("checkout-index", "--all", "--force", "--quiet", env=own)
        finally:
            for leftover in leftovers:
                leftover.unlink(missing_ok=True)
            # git writes files anyone may read; one that was private stays so.
            for file, mode in modes.items():
                with suppress(OSError):
                    written = file.lstat().st_mode
                    if stat.S_ISREG(written):
                        file.chmod(mode | 0o100 if written & 0o100 else mode & ~0o111)

    def _is_hidden(self, path: str, now: Mapping[str, Entry]) -> bool:
        """Whether something is there now that is not recorded."""

        if path in now:
            return False
        file = self.workspace / path
        try:
            file.lstat()
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError:
            return True  # in a folder that cannot be read
        return not _is_folder(file) and file.parent.resolve() == file.parent

    def _require_own_folder(self, file: Path) -> None:
        """Refuse a file whose folder is now a link, another file or closed."""

        folders = file.parents[: file.parents.index(self.workspace) + 1]
        there = next(folder for folder in folders if os.path.lexists(folder))
        if (
            any(folder.is_symlink() for folder in folders[:-1])
            or not there.is_dir()
            or not os.access(there, os.W_OK | os.X_OK)
        ):
            raise BlockedError(file.relative_to(self.workspace).as_posix())

    def _require_contents(self, entries: Iterable[Entry | None]) -> None:
        # What the folder's own repository held may have been pruned there.
        ids = "\n".join({entry[1] for entry in entries if entry is not None})
        if ids and " missing" in self._git(
            "cat-file", "--batch-check", stdin=ids.encode() + b"\n"
        ):
            raise FileHistoryError("an earlier version of a file is gone")

    # -- the store ---------------------------------------------------------

    def _is_off(self) -> bool:
        """Folders not worth walking: a home folder, or one found too large."""

        home = Path.home().resolve()
        if self.workspace == home or self.workspace in home.parents:
            return True
        if self.workspace in self._store.parents:
            return True
        try:
            found_large = (self._store / "off").stat().st_mtime
        except OSError:
            return False
        return time.time() - found_large < _DAY_S

    def _locked(self):
        ensure_private_directory(self._store.parent)
        return exclusive_file_lock(self._store.with_suffix(".lock"))

    def _create(self) -> None:
        info = self._store / "info"
        if (info / "attributes").is_file():
            return
        ensure_private_directory(self._store)
        self._git("init", "--quiet")
        with (self._store / "config").open("a", encoding="utf-8") as config:
            config.write(_CONFIG)
        excluded = _EXCLUDED
        found = self._ask_repository(
            *("rev-parse", "--path-format=absolute", "--show-object-format"),
            *("--git-path", "objects", "--git-path", "info/exclude"),
        )
        found = os.fsdecode(found).splitlines()
        if len(found) == 3:
            object_format, objects, exclude = found
            if object_format == "sha1":
                (self._store / "objects" / "info" / "alternates").write_text(
                    objects + "\n", encoding="utf-8"
                )
            try:
                # A pipe the agent put there would never end.
                if Path(exclude).is_file():
                    excluded += Path(exclude).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                pass
        info.mkdir(exist_ok=True)
        (info / "exclude").write_text(excluded, encoding="utf-8")
        # Last: its presence says the store is complete.
        (info / "attributes").write_text(_ATTRIBUTES, encoding="utf-8")

    def _capture(self, *, begins: bool = False) -> str:
        """The tree of the folder's files as they are now.

        When a Turn begins, what git has come to ignore is dropped. Later on
        it is kept, to tell what the Turn itself did to it.
        """

        self._create()
        try:
            return self._capture_tree(begins)
        except FolderTooLargeError:
            raise
        except FileHistoryError:
            # What the folder's own repository held is gone from there, or a
            # crash cut the index short: read every file again.
            for name in ("index", "index.lock"):
                (self._store / name).unlink(missing_ok=True)
            return self._capture_tree(begins)

    def _capture_tree(self, begins: bool) -> str:
        try:
            listed, ignored = self._listed(begins)
            keep, drop = self._worth_recording(listed)
            drop += b"".join(name + b"\0" for name in ignored)
            if drop:
                self._git("update-index", "-z", "--force-remove", "--stdin", stdin=drop)
            if keep:
                self._git(
                    *("update-index", "-z", "--add", "--remove", "--replace"),
                    "--stdin",
                    stdin=keep,
                )
            return self._git("write-tree").strip()
        except subprocess.TimeoutExpired as exc:
            (self._store / "index.lock").unlink(missing_ok=True)
            raise self._too_large() from exc

    def _listed(self, begins: bool) -> tuple[Iterable[bytes], set[bytes]]:
        """The files that are new or changed since the last time, and those
        git ignores."""

        def files(*which: str, of=self._git_bytes) -> list[bytes]:
            listed = of("ls-files", "-z", "--exclude-standard", *which)
            return [name for name in listed.split(b"\0") if name]

        others = files("--others")
        # Committed although it is ignored: git tracks it all the same.
        tracked = files("--cached", "--ignored", of=self._ask_repository)
        ignored: set[bytes] = set()
        if begins:
            ignored.update(files("--cached", "--ignored"))
            ignored.difference_update(tracked)
        if not (self.workspace / ".git").exists():
            # A folder of a larger repository, which says above what to ignore.
            asked = [b".", *(name for name in others if name[-1:] != b"/")]
            if begins:
                asked += files("--cached")
            above = self._ask_repository(
                "check-ignore", "-z", "--stdin", stdin=b"\0".join(asked)
            ).split(b"\0")
            # One that is ignored itself is the user's to work in all the same.
            if above[0] != b".":
                ignored.update(filter(None, above))
        self._ignored = [os.fsdecode(name) for name in ignored]
        # The second names a file whose permissions alone changed.
        changed = files("--modified")
        changed += self._git_bytes("diff-files", "-z", "--name-only").split(b"\0")
        listed = dict.fromkeys(filter(None, [*others, *changed, *tracked]))
        return [name for name in listed if name not in ignored], ignored

    def _worth_recording(self, names: Iterable[bytes]) -> tuple[bytes, bytes]:
        keep, drop = bytearray(), bytearray()
        self._left_out = []
        count = total = 0
        private = self._private()
        before = frozenset(private)
        for name in names:
            path = os.fsdecode(name)
            # A name ending in a slash is a repository of its own.
            if name.endswith(b"/"):
                self._left_out.append(path)
                continue
            file = self.workspace / path
            try:
                name.decode("utf-8")
                found = file.lstat()
            except UnicodeDecodeError:
                continue
            except (FileNotFoundError, NotADirectoryError):
                keep += name + b"\0"  # deleted: recorded as such
                continue
            except OSError:
                found = None  # in a folder that cannot be read
            if found and stat.S_ISDIR(found.st_mode):
                continue
            if (
                found is None
                or found.st_size > MAX_FILE_BYTES
                or not (stat.S_ISLNK(found.st_mode) or os.access(file, os.R_OK))
            ):
                self._left_out.append(path)
                drop += name + b"\0"
                continue
            keep += name + b"\0"
            (private.discard if found.st_mode & 0o077 else private.add)(path)
            count += 1
            total += found.st_size
            if count > MAX_FILES or total > MAX_TOTAL_BYTES:
                raise self._too_large()
        if private != before:
            (self._store / "private").write_text(
                json.dumps(sorted(private)), encoding="utf-8"
            )
        return bytes(keep), bytes(drop)

    def _private(self) -> set[str]:
        """The files only their owner could read when they were last seen."""

        try:
            return set(json.loads((self._store / "private").read_text("utf-8")))
        except (OSError, ValueError):
            return set()

    def _hidden(self) -> list[str]:
        """What is there but was left out of the last :meth:`_capture`."""

        ignored = self._names(
            *("--others", "--ignored", "--exclude-standard", "--directory")
        )
        # A folder is named too when all in it is ignored one by one. A new
        # file in such a folder is nothing the user had.
        parents = {
            name[: at + 1]
            for name in ignored
            for at in range(len(name) - 1)
            if name[at] == "/"
        }
        return [
            *self._left_out,
            *self._ignored,
            *(name for name in ignored if name not in parents),
        ]

    def _empty_folders(self, hidden: Collection[str]) -> tuple[list[str], list[str]]:
        """The folders without a file of their own, and those that cannot be
        read. Only where nothing is recorded; ``hidden`` ones are not entered."""

        empty: list[str] = []
        unreadable: list[str] = []

        def name_of(*folder: str) -> str:
            return f"{Path(*folder).relative_to(self.workspace).as_posix()}/"

        for name in self._names("--others", "--exclude-standard", "--directory"):
            if not name.endswith("/") or name in hidden:
                continue
            for folder, inner, files in os.walk(
                self.workspace / name,
                onerror=lambda error: unreadable.append(name_of(error.filename)),
            ):
                inner[:] = [one for one in inner if name_of(folder, one) not in hidden]
                if not files:
                    empty.append(name_of(folder))
        return empty, unreadable

    def _names(self, *which: str) -> list[str]:
        listed = self._git_bytes("ls-files", "-z", *which)
        return [os.fsdecode(name) for name in listed.split(b"\0") if name]

    def _too_large(self) -> FolderTooLargeError:
        # What was copied before the time was up is of no use on its own.
        with suppress(FileHistoryError, subprocess.SubprocessError):
            if not self._git("for-each-ref", "--count=1"):
                shutil.rmtree(self._store, ignore_errors=True)
                ensure_private_directory(self._store)
        (self._store / "off").touch()
        return FolderTooLargeError(f"{self.workspace} is too large to record")

    def _steps(
        self, thread_id: str, steps: Sequence[str]
    ) -> Iterator[tuple[str, _Step]]:
        """Those of ``steps`` there is a record of, one at a time: each can
        name very many files."""

        asked = "".join(f"{_ref(thread_id, step)}\n" for step in steps)
        answer = io.BytesIO(
            self._git_bytes("cat-file", "--batch", stdin=asked.encode())
        )
        for step in steps:
            found = answer.readline().split()
            if found[-1] == b"missing":
                continue
            commit = answer.read(int(found[-1]) + 1).decode("utf-8")
            header, before, about = commit.split("\n\n", 2)
            tree, parent = header.splitlines()[:2]
            noted = json.loads(about)
            yield (
                step,
                _Step(
                    before,
                    tree.split()[1] if parent.startswith("parent ") else None,
                    hidden=frozenset(noted["hidden"]),
                    empty=frozenset(noted["empty"]),
                ),
            )

    def _entries(self, tree: str) -> dict[str, Entry]:
        entries: dict[str, Entry] = {}
        for line in self._git("ls-tree", "-r", "-z", tree).split("\0"):
            if line:
                mode, _kind, rest = line.split(" ", 2)
                content, path = rest.split("\t", 1)
                entries[path] = (mode, content)
        return entries

    def _diff(
        self, before: str, after: str
    ) -> list[tuple[str, Entry | None, Entry | None]]:
        if before == after:
            return []
        fields = self._git(
            *("diff-tree", "-r", "-z", "--raw", "--no-renames", "--no-abbrev"),
            before,
            after,
        ).split("\0")
        found = []
        for header, path in zip(fields[::2], fields[1::2], strict=False):
            old_mode, new_mode, old, new, _status = header[1:].split(" ")
            found.append(
                (
                    path,
                    (old_mode, old) if old_mode != "000000" else None,
                    (new_mode, new) if new_mode != "000000" else None,
                )
            )
        return found

    def _ask_repository(self, *args: str, stdin: bytes = b"") -> bytes:
        """The folder's own git, only to read; nothing where there is none."""

        return subprocess.run(
            # The one program its config could have these calls start.
            ["git", "-c", "core.fsmonitor=false", *args],
            cwd=self.workspace,
            input=stdin,
            capture_output=True,
            timeout=_GIT_TIMEOUT_S,
            env=_environment(),
        ).stdout

    def _git(self, *args: str, **options) -> str:
        return self._git_bytes(*args, **options).decode("utf-8")

    def _git_bytes(
        self,
        *args: str,
        stdin: bytes = b"",
        env: Mapping[str, str] | None = None,
    ) -> bytes:
        completed = subprocess.run(
            [
                *("git", "--git-dir", str(self._store)),
                *("--work-tree", str(self.workspace)),
                *args,
            ],
            cwd=self.workspace,
            input=stdin,
            capture_output=True,
            timeout=_GIT_TIMEOUT_S,
            env={**_environment(), **(env or {})},
        )
        if completed.returncode != 0:
            raise FileHistoryError(
                f"git {args[0]}: "
                + completed.stderr.decode("utf-8", errors="replace").strip()[:300]
            )
        return completed.stdout


def forget(thread_id: str) -> None:
    """Drop what was recorded for a deleted Session, in every folder."""

    for store in _stores():
        try:
            with exclusive_file_lock(store.with_suffix(".lock")):
                if not _drop_refs(store, _ref(thread_id, "")):
                    shutil.rmtree(store)
                    continue
                _prune(store, "now")
        except Exception:  # noqa: BLE001 - the other folders all the same
            logger.warning("could not drop file history %s", store, exc_info=True)


def _prune(store: Path, expire: str) -> None:
    """Delete what no record holds. The caller has the store's lock."""

    try:
        _tidy(store, "prune", f"--expire={expire}")
    except subprocess.CalledProcessError:
        # It stops at a record whose folders only the project's own repository
        # held, and has deleted. Nothing can go back to that one.
        (store / "index").unlink(missing_ok=True)
        for ref in _tidy(store, "for-each-ref", "--format=%(refname)").split():
            try:
                _tidy(store, "log", "--raw", "-r", "-t", "--root", "--format=", ref)
            except subprocess.CalledProcessError:
                _tidy(store, "update-ref", "-d", ref)
        _tidy(store, "prune", f"--expire={expire}")


def _drop_refs(store: Path, prefix: str, *, older_than: float | None = None) -> bool:
    """Delete the store's refs under ``prefix``; whether any others remain."""

    listed = [
        line.split(" ", 1)
        for line in _tidy(
            store, "for-each-ref", "--format=%(committerdate:unix) %(refname)", prefix
        ).splitlines()
    ]
    old = [ref for date, ref in listed if older_than is None or int(date) < older_than]
    if old:
        _tidy(
            store,
            *("update-ref", "--stdin"),
            stdin="".join(f"delete {ref}\n" for ref in old),
        )
    return bool(_tidy(store, "for-each-ref", "--count=1", "refs/steps/"))


def _tidy(
    store: Path, *args: str, stdin: str = "", timeout: float = _GIT_TIMEOUT_S
) -> str:
    return subprocess.run(
        ["git", "--git-dir", str(store), *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
        env=_environment(),
    ).stdout


def _sweep_daily() -> None:
    stamp = _root() / "swept"
    due = stamp.exists() and time.time() - stamp.stat().st_mtime > _DAY_S
    if due or not stamp.exists():
        stamp.touch()
    if due:
        threading.Thread(target=sweep, name="file-history-sweep", daemon=True).start()


def sweep() -> None:
    """Drop records older than a month and what only they held."""

    oldest = time.time() - _KEPT_DAYS * _DAY_S
    for store in _stores():
        try:
            with exclusive_file_lock(store.with_suffix(".lock")):
                if not _drop_refs(store, "refs/steps/", older_than=oldest):
                    shutil.rmtree(store)
                    continue
                _prune(store, "1.day.ago")
            # A day: another process may be recording meanwhile.
            _tidy(store, "gc", "--quiet", "--prune=1.day.ago", timeout=600)
        except Exception:  # noqa: BLE001 - tried again tomorrow
            logger.warning("could not tidy file history %s", store, exc_info=True)


def _root() -> Path:
    return deepcode_home() / "file-history"


def _stores() -> list[Path]:
    try:
        return [path for path in _root().iterdir() if (path / "HEAD").is_file()]
    except OSError:
        return []


def _covering(path: str, names: Collection[str]) -> str | None:
    """The innermost of these files and folders that ``path`` is, or is in."""

    folders = [path[: at + 1] for at, letter in enumerate(path) if letter == "/"]
    return next((name for name in [path, *reversed(folders)] if name in names), None)


def _is_folder(file: Path) -> bool:
    return file.is_dir() and not file.is_symlink()


def _ref(thread_id: str, step: str) -> str:
    return f"refs/steps/{thread_id}/{step}"


def _environment() -> dict[str, str]:
    """No ``GIT_*`` of whoever started DeepCode, and an identity of its own."""

    return {
        **{key: value for key, value in os.environ.items() if key[:4] != "GIT_"},
        # Nothing is fetched: the folder's repository names the program for it.
        "GIT_ALLOW_PROTOCOL": "",
        **{
            f"GIT_{role}_{key}": value
            for role in ("AUTHOR", "COMMITTER")
            for key, value in (("NAME", "DeepCode"), ("EMAIL", "deepcode@localhost"))
        },
    }


__all__ = [
    "BlockedError",
    "FileChange",
    "FileHistory",
    "FileHistoryError",
    "FilesChangedError",
    "FolderTooLargeError",
    "HalfDoneError",
    "forget",
]
