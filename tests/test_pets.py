import base64
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from core.application.errors import InvalidArgumentError
from core.application.pet_service import PetService

PNG = b"\x89PNG\r\n\x1a\n" + bytes(700 * 1024)
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><circle r="4"/></svg>'


@pytest.fixture
def homes(tmp_path: Path, monkeypatch) -> tuple[Path, Path]:
    monkeypatch.setenv("DEEPCODE_HOME", str(tmp_path / "deepcode"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    return (tmp_path / "deepcode").resolve() / "pets", tmp_path / "codex" / "pets"


def _pack(folder: Path, **manifest) -> Path:
    folder.mkdir(parents=True)
    (folder / "pet.json").write_text(json.dumps(manifest))
    return folder


def _sent(pets: PetService, picture: bytes) -> str:
    """Upload a picture the way the page does: in parts."""
    upload_id = None
    for start in range(0, len(picture), 400 * 1024):
        part = base64.b64encode(picture[start : start + 400 * 1024]).decode()
        upload_id = pets.upload(part, upload_id)
    assert upload_id
    return upload_id


def test_a_codex_pet_is_listed_and_read_in_parts_but_never_changed(homes) -> None:
    folder = _pack(homes[1] / "dewey", displayName="Dewey", spritesheetPath="a.png")
    (folder / "a.png").write_bytes(PNG)
    pets = PetService()
    [pet] = pets.list()
    assert (pet.id, pet.name, pet.source, pet.problem) == (
        *("codex:dewey", "Dewey", "codex"),
        None,
    )
    picture, offset = "", 0
    while offset is not None:
        part = pets.read(pet.id, offset)
        picture, offset = picture + part["data"], part["next"]
    assert base64.b64decode(picture) == PNG
    with pytest.raises(InvalidArgumentError):
        pets.remove(pet.id)
    with pytest.raises(InvalidArgumentError):
        pets.save("x", "", _sent(pets, SVG), pet_id=pet.id)


def test_a_pet_is_kept_changed_and_removed(homes) -> None:
    pets = PetService()
    cat = pets.save("小猫", "Sleeps a lot.", _sent(pets, SVG))
    twin = pets.save("小猫", "", _sent(pets, SVG))
    assert cat.id != twin.id and cat.media_type == "image/svg+xml"
    changed = pets.save("Cat", "", _sent(pets, PNG), pet_id=cat.id)
    assert changed.id == cat.id and changed.version != cat.version
    folder = homes[0] / cat.id.removeprefix("own:")
    assert sorted(path.suffix for path in folder.iterdir()) == [".json", ".png"]
    pets.remove(cat.id)
    assert [pet.id for pet in pets.list()] == [twin.id]


def test_a_pet_cannot_show_what_is_not_its_picture(homes, tmp_path) -> None:
    (tmp_path / "secret.png").write_bytes(PNG)
    _pack(homes[1] / "outside", spritesheetPath="../../../secret.png")
    (_pack(homes[1] / "text") / "spritesheet.webp").write_text("not a picture")
    grid = {"columns": 2, "rows": 2}
    bad = _pack(homes[1] / "wild", frame=grid, animations={"idle": {"frames": [9]}})
    (bad / "spritesheet.webp").write_bytes(b"RIFF\0\0\0\0WEBP")
    pets = PetService()
    assert all(pet.problem for pet in pets.list()) and len(pets.list()) == 3
    for pet_id in ("codex:outside", "codex:..", "own:../x", "other:a"):
        with pytest.raises(InvalidArgumentError):
            pets.read(pet_id)
    bomb = b'<!DOCTYPE svg [<!ENTITY a "aa">]><svg xmlns="http://www.w3.org/2000/svg"/>'
    for picture in (bomb, b"<html/>", b"GIF89a"):
        with pytest.raises(InvalidArgumentError):
            pets.save("x", "", _sent(pets, picture))


def test_a_shared_pack_brings_its_name_and_movements(homes) -> None:
    def pack(files: dict[str, bytes]) -> bytes:
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        return stream.getvalue()

    pets = PetService()
    moves = {"idle": {"frames": [0, 1], "fps": 4}}
    about = json.dumps({"displayName": "Dewey", "animations": moves}).encode()
    shared = {"dewey/pet.json": about, "dewey/spritesheet.webp": PNG}
    pet = pets.save("", "", _sent(pets, pack(shared)))
    assert (pet.name, pet.animations) == ("Dewey", moves)
    renamed = pets.save("Duck", "", pet_id=pet.id)
    assert (renamed.name, renamed.animations) == ("Duck", moves)
    assert renamed.version == pet.version
    assert pets.save("Bare", "", _sent(pets, pack({"a.png": PNG}))).problem is None
    outside = json.dumps({"spritesheetPath": "../../x.png"}).encode()
    for bad in ({"a.txt": b"x"}, {"pet.json": outside}, {"pet.json": b"{"}):
        with pytest.raises(InvalidArgumentError):
            pets.save("", "", _sent(pets, pack(bad)))


def test_an_upload_is_bounded_and_used_once(homes) -> None:
    pets = PetService()
    first = _sent(pets, SVG)
    pets.save("x", "", first)
    with pytest.raises(InvalidArgumentError):
        pets.save("x", "", first)
    dropped = _sent(pets, SVG)
    for _ in range(4):
        _sent(pets, SVG)
    with pytest.raises(InvalidArgumentError):
        pets.upload(base64.b64encode(SVG).decode(), dropped)


def test_the_drawing_skill_adds_a_pet_the_page_can_show(homes, tmp_path) -> None:
    skill = Path(__file__).parents[1] / "core/skills/builtin/pet-maker"
    add = [sys.executable, str(skill / "scripts/add_pet.py")]
    drawing = skill / "references/template.svg"

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([*add, *args], capture_output=True, text=True)

    assert run(str(drawing), "--name", "Mochi").returncode == 0
    (pet,) = PetService().list()
    assert (pet.id, pet.name, pet.problem) == ("own:mochi", "Mochi", None)
    assert run(str(drawing), "--name", "Momo", "--replace", "mochi").returncode == 0
    (again,) = PetService().list()
    assert (again.id, again.name) == ("own:mochi", "Momo")

    bare = tmp_path / "bare.svg"
    bare.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>')
    refused = run(str(bare), "--name", "Bare")
    assert refused.returncode == 1
    assert "script" in refused.stderr and "waiting" in refused.stderr
    assert len(PetService().list()) == 1
