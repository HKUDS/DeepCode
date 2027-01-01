#!/usr/bin/env python3
"""Check an SVG companion and add it to DeepCode."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
import xml.etree.ElementTree as ElementTree
from pathlib import Path

SVG = "{http://www.w3.org/2000/svg}"
STATES = "idle working waiting done failed asleep happy held".split()
DEAD = {"script", "foreignObject", "image", "a", "iframe", "audio", "video"}


def problems(drawing: str) -> list[str]:
    if len(drawing.encode("utf-8")) > 512 * 1024:
        return ["The file is larger than 512 KB."]
    if "<!ENTITY" in drawing:
        return ["Remove the <!ENTITY> declarations."]
    try:
        root = ElementTree.fromstring(drawing)
    except ElementTree.ParseError as exc:
        return [f"It is not well-formed XML: {exc}."]
    if root.tag != f"{SVG}svg":
        return ['The root must be <svg xmlns="http://www.w3.org/2000/svg">.']
    found = []
    if not root.get("viewBox"):
        found.append('Set viewBox="0 0 120 110" on the root.')
    if root.get("data-state") != "idle":
        found.append('Set data-state="idle" on the root.')
    dead = {str(node.tag).removeprefix(SVG) for node in root.iter()} & DEAD
    if dead:
        found.append(f"Remove what an image cannot show: {', '.join(sorted(dead))}.")
    style = "".join(node.text or "" for node in root.iter(f"{SVG}style"))
    missing = [
        state
        for state in STATES[1:]
        if not re.search(rf"data-state=[\"']?{state}\b", style)
    ]
    if missing:
        found.append(f"No style rule shows these states: {', '.join(missing)}.")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("drawing", type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--description", default="")
    parser.add_argument("--replace", metavar="ID", help="redraw the pet with this id")
    options = parser.parse_args()

    drawing = options.drawing.read_text(encoding="utf-8")
    if found := problems(drawing):
        print("\n".join(found), file=sys.stderr)
        return 1

    home = os.environ.get("DEEPCODE_HOME")
    pets = (Path(home).expanduser() if home else Path.home() / ".deepcode") / "pets"
    if options.replace:
        folder = pets / Path(options.replace.removeprefix("own:")).name
        if not (folder / "pet.json").is_file():
            print(f"There is no pet with the id {options.replace}.", file=sys.stderr)
            return 1
    else:
        slug = re.sub(r"[^a-z0-9]+", "-", options.name.lower()).strip("-")[:40]
        folder = pets / (slug or "pet")
        while folder.exists():
            folder = pets / f"{slug or 'pet'}-{uuid.uuid4().hex[:6]}"
        folder.mkdir(parents=True, mode=0o700)

    old = list(folder.glob("*.svg"))
    picture = f"{uuid.uuid4().hex[:12]}.svg"
    (folder / picture).write_text(drawing, encoding="utf-8")
    manifest = {
        "id": folder.name,
        "displayName": options.name.strip()[:60],
        "description": options.description.strip()[:300],
        "spritesheetPath": picture,
    }
    # Replaced in one step: DeepCode may be reading it.
    fresh = folder / f".{picture}.json"
    fresh.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), "utf-8")
    fresh.replace(folder / "pet.json")
    for path in old:
        path.unlink()
    print(f"Added {manifest['displayName']} (id: {folder.name}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
