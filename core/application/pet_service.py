"""Companions a person made or brought: one folder each, in Codex's layout.

A folder holds ``pet.json`` and one picture. Codex's own custom pets are listed
too, read-only, so a pet made for one works in both. The picture is a sheet of
movements, an SVG drawing with named parts, or any image; the page tells these
apart and makes them move.
"""

from __future__ import annotations

import base64
import binascii
import io
import json
import os
import re
import shutil
import threading
import uuid
import zipfile
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Any

from core.application.errors import InvalidArgumentError
from core.config import deepcode_home
from core.private_storage import atomic_write_private_json, ensure_private_directory

_MAX_PICTURE_BYTES = 20 * 1024 * 1024
_MAX_DRAWING_BYTES = 512 * 1024
# Base64 of one part stays under the 1 MiB message limit. A multiple of three,
# so that the parts' base64 joins up into the whole picture's.
_PART_BYTES = 480 * 1024
_MAX_UPLOADS = 4
_SUFFIXES = {"image/png": ".png", "image/webp": ".webp", "image/svg+xml": ".svg"}


@dataclass(frozen=True)
class PetInfo:
    id: str
    name: str
    description: str
    source: str  # "own" or "codex"
    media_type: str | None
    size: int
    version: str
    """Changes with the picture, so a page knows when to read it again."""
    frame: dict[str, int] | None
    animations: dict[str, dict[str, Any]]
    problem: str | None
    """Why it cannot be shown, for a pet someone still has to fix."""


class PetService:
    def __init__(self) -> None:
        self._uploads: dict[str, bytearray] = {}
        self._lock = threading.Lock()

    def list(self) -> tuple[PetInfo, ...]:
        found = []
        for source, root in self._roots().items():
            try:
                folders = sorted(path for path in root.iterdir() if path.is_dir())
            except OSError:
                continue
            found += [
                self._describe(source, folder)
                for folder in folders
                if (folder / "pet.json").is_file()
            ]
        return tuple(found)

    def read(self, pet_id: str, offset: int = 0) -> dict[str, Any]:
        """One part of the picture; ``next`` is where the following one starts."""

        info, picture = self._find(pet_id)
        if picture is None:
            raise InvalidArgumentError(info.problem or "This pet has no picture")
        with picture.open("rb") as stream:
            stream.seek(offset)
            part = stream.read(_PART_BYTES)
        end = offset + len(part)
        return {
            "data": base64.b64encode(part).decode("ascii"),
            "mediaType": info.media_type,
            "version": info.version,
            "next": end if part and end < info.size else None,
        }

    def upload(self, data: str, upload_id: str | None = None) -> str:
        """Take one part of a picture; ``save`` then keeps the whole."""

        try:
            part = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise InvalidArgumentError("The picture is not valid base64") from exc
        with self._lock:
            if upload_id is None:
                upload_id = uuid.uuid4().hex
                while len(self._uploads) >= _MAX_UPLOADS:
                    del self._uploads[next(iter(self._uploads))]
                self._uploads[upload_id] = bytearray()
            elif upload_id not in self._uploads:
                raise InvalidArgumentError("This upload is gone; start it again")
            picture = self._uploads[upload_id]
            if len(picture) + len(part) > _MAX_PICTURE_BYTES:
                del self._uploads[upload_id]
                raise InvalidArgumentError("The picture is larger than 20 MB")
            picture += part
        return upload_id

    def save(
        self,
        name: str,
        description: str,
        upload_id: str | None = None,
        *,
        pet_id: str | None = None,
    ) -> PetInfo:
        """Keep a new pet, or change one of the user's own.

        A pack someone shares (a zip of a pet's folder) brings its own name and
        movements; a name given here wins.
        """

        picture, given = b"", {}
        if upload_id is not None:
            with self._lock:
                picture = bytes(self._uploads.pop(upload_id, b""))
            if picture.startswith(b"PK"):
                picture, given = _unpack(picture)
            media_type = _media_type(picture)
        if pet_id is not None:
            folder = self._own(pet_id)
            given = given or _manifest(folder)
        elif not picture:
            raise InvalidArgumentError("A new pet needs a picture")
        else:
            root = ensure_private_directory(self._roots()["own"])
            label = name.strip() or _text(given, "displayName") or "Pet"
            slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40]
            slug = slug or f"pet-{sha256(picture).hexdigest()[:8]}"
            folder = next(
                path
                for path in (
                    root / (slug if n == 1 else f"{slug}-{n}") for n in range(1, 10_000)
                )
                if not path.exists()
            )
        ensure_private_directory(folder)
        old = _picture_or_none(folder)
        manifest = {
            "id": folder.name,
            "displayName": (name.strip() or _text(given, "displayName") or "Pet")[:60],
            "description": (description.strip() or _text(given, "description"))[:300],
            "spritesheetPath": old.name if old else "",
            **{key: given[key] for key in ("frame", "animations") if key in given},
        }
        if picture:
            # A new file name for each picture: pet.json always names a whole one.
            target = f"{uuid.uuid4().hex[:12]}{_SUFFIXES[media_type]}"
            (folder / target).write_bytes(picture)
            manifest["spritesheetPath"] = target
        atomic_write_private_json(folder / "pet.json", manifest)
        if picture and old is not None:
            old.unlink(missing_ok=True)
        return self._describe("own", folder)

    def remove(self, pet_id: str) -> None:
        shutil.rmtree(self._own(pet_id))

    def _roots(self) -> dict[str, Path]:
        codex = os.environ.get("CODEX_HOME")
        return {
            "own": deepcode_home() / "pets",
            "codex": (Path(codex).expanduser() if codex else Path.home() / ".codex")
            / "pets",
        }

    def _folder(self, pet_id: str) -> tuple[str, Path]:
        source, _, name = pet_id.partition(":")
        root = self._roots().get(source)
        if root is None or not name or name in {".", ".."} or Path(name).name != name:
            raise InvalidArgumentError(f"Not a pet: {pet_id}")
        folder = root / name
        if not (folder / "pet.json").is_file():
            raise InvalidArgumentError(f"This pet is gone: {name}")
        return source, folder

    def _own(self, pet_id: str) -> Path:
        source, folder = self._folder(pet_id)
        if source != "own" or folder.is_symlink():
            raise InvalidArgumentError("Change this pet where it was made")
        return folder

    def _find(self, pet_id: str) -> tuple[PetInfo, Path | None]:
        source, folder = self._folder(pet_id)
        info = self._describe(source, folder)
        return info, None if info.problem else _picture(folder, _manifest(folder))

    def _describe(self, source: str, folder: Path) -> PetInfo:
        manifest: dict[str, Any] = {}
        media_type = problem = frame = None
        size, version, animations = 0, "", {}
        try:
            manifest = _manifest(folder)
            picture = _picture(folder, manifest)
            status = picture.stat()
            size, version = status.st_size, f"{status.st_mtime_ns}-{status.st_size}"
            if size > _MAX_PICTURE_BYTES:
                raise InvalidArgumentError("Its picture is larger than 20 MB")
            with picture.open("rb") as stream:
                media_type = _media_type(stream.read(_MAX_DRAWING_BYTES + 1))
            frame, animations = _movements(manifest)
        except (OSError, ValueError, InvalidArgumentError) as exc:
            problem = str(exc)
        return PetInfo(
            id=f"{source}:{folder.name}",
            name=(_text(manifest, "displayName") or folder.name)[:60],
            description=_text(manifest, "description")[:300],
            source=source,
            media_type=media_type,
            size=size,
            version=version,
            frame=frame,
            animations=animations,
            problem=problem,
        )


def _manifest(folder: Path) -> dict[str, Any]:
    value = json.loads((folder / "pet.json").read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise InvalidArgumentError("pet.json must hold one object")
    return value


def _text(manifest: dict[str, Any], key: str) -> str:
    value = manifest.get(key)
    return value.strip() if isinstance(value, str) else ""


def _unpack(pack: bytes) -> tuple[bytes, dict[str, Any]]:
    """The picture and pet.json of a zipped pet; some packs hold only a picture."""

    try:
        with zipfile.ZipFile(io.BytesIO(pack)) as archive:

            def read(name: str) -> bytes:
                if archive.getinfo(name).file_size > _MAX_PICTURE_BYTES:
                    raise InvalidArgumentError("The picture is larger than 20 MB")
                return archive.read(name)

            files = [PurePosixPath(name) for name in archive.namelist()]
            about = next((file for file in files if file.name == "pet.json"), None)
            if about is None:
                picture = next(
                    file for file in files if file.suffix in _SUFFIXES.values()
                )
                return read(str(picture)), {}
            manifest = json.loads(read(str(about)))
            if not isinstance(manifest, dict):
                raise InvalidArgumentError("pet.json must hold one object")
            _movements(manifest)
            picture = about.parent / (
                _text(manifest, "spritesheetPath") or "spritesheet.webp"
            )
            return read(str(picture)), manifest
    except (KeyError, StopIteration) as exc:
        raise InvalidArgumentError("This pack holds no pet picture") from exc
    except (ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        raise InvalidArgumentError("This pack cannot be read") from exc


def _picture(folder: Path, manifest: dict[str, Any]) -> Path:
    name = manifest.get("spritesheetPath") or "spritesheet.webp"
    root = folder.resolve()
    picture = (root / name).resolve() if isinstance(name, str) else root
    if root not in picture.parents:
        raise InvalidArgumentError("Its picture must be inside its own folder")
    if not picture.is_file():
        raise InvalidArgumentError(f"Its picture is missing: {name}")
    return picture


def _picture_or_none(folder: Path) -> Path | None:
    try:
        return _picture(folder, _manifest(folder))
    except (OSError, ValueError, InvalidArgumentError):
        return None


def _media_type(head: bytes) -> str:
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    # A page shows a drawing only as an image, where scripts and links are dead.
    # Entities could still make a small file unfold into a huge one.
    if len(head) <= _MAX_DRAWING_BYTES:
        try:
            drawing = head.decode("utf-8-sig")
            if "<!ENTITY" not in drawing and "\0" not in drawing:
                root = ElementTree.fromstring(drawing)
                if root.tag == "{http://www.w3.org/2000/svg}svg":
                    return "image/svg+xml"
        except (UnicodeDecodeError, ValueError, ElementTree.ParseError):
            pass
    raise InvalidArgumentError("Its picture must be a PNG, WebP or plain SVG file")


def _movements(
    manifest: dict[str, Any],
) -> tuple[dict[str, int] | None, dict[str, dict[str, Any]]]:
    """A sheet's own grid and movements, for the few pets that state them."""

    def count(value: Any) -> bool:
        return type(value) is int and value >= 0

    frame = manifest.get("frame")
    if frame is not None:
        if not isinstance(frame, dict):
            raise InvalidArgumentError("frame must be an object")
        frame = {key: frame.get(key) for key in ("columns", "rows")}
        if not all(count(value) and value for value in frame.values()):
            raise InvalidArgumentError("frame needs columns and rows")
    cells = frame["columns"] * frame["rows"] if frame else 72
    if cells > 256:
        raise InvalidArgumentError("A sheet can have at most 256 cells")
    movements = {}
    for name, value in (manifest.get("animations") or {}).items():
        frames = value.get("frames") if isinstance(value, dict) else None
        fps = value.get("fps", 8) if isinstance(value, dict) else None
        if (
            not isinstance(frames, list)
            or not 0 < len(frames) <= 256
            or not all(count(index) and index < cells for index in frames)
            or type(fps) not in {int, float}
            or not 0 < fps <= 60
        ):
            raise InvalidArgumentError(f"The movement {name!r} is not valid")
        movements[str(name)] = {"frames": frames, "fps": fps}
    return frame, movements
