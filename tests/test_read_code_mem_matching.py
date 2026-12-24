"""Regression cover for summary lookup in ``read_code_mem``.

``read_code_mem`` looks a file up in ``implement_code_summary.md``, and the
implementation agent routes every ``read_file`` through it: when it reports a
summary, the model gets that summary instead of the file. The lookup used to
accept a basename match or any substring/suffix match, so a request for
``src/data/__init__.py`` returned the summary written for
``src/models/__init__.py`` and ``data.py`` returned ``utils/metadata.py``.
It also returned the first section for a file, so a file rewritten in a
later round came back with its stale summary.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools.code_implementation_server as cis

SEP = "=" * 80


def _section(path: str, round_no: int, body: str) -> str:
    # Same layout ConciseMemoryAgent._save_code_summary_to_file writes.
    return f"\n{SEP}\n## IMPLEMENTATION File {path}; ROUND {round_no} \n{SEP}\n\n{body}\n\n"


@pytest.fixture()
def workspace(tmp_path):
    workspace_dir = tmp_path / "generate_code"
    cis.initialize_workspace(str(workspace_dir))
    return workspace_dir


def _write_summary(workspace: Path, *sections: str) -> None:
    (workspace.parent / "implement_code_summary.md").write_text(
        "# Code Implementation Progress Summary\n" + "".join(sections),
        encoding="utf-8",
    )


def _lookup(path: str) -> dict:
    payload = json.loads(asyncio.run(cis.read_code_mem([path])))
    return payload["results"][0]


def test_same_basename_in_another_directory_is_not_a_match(workspace):
    _write_summary(workspace, _section("src/models/__init__.py", 1, "exports ResNet"))

    result = _lookup("src/data/__init__.py")

    assert result["status"] == "no_summary"
    assert result["summary_content"] is None


def test_name_that_is_a_suffix_of_another_name_is_not_a_match(workspace):
    _write_summary(workspace, _section("src/utils/metadata.py", 1, "load_metadata()"))

    assert _lookup("data.py")["status"] == "no_summary"
    assert _lookup("src/utils/data.py")["status"] == "no_summary"


def test_exact_path_wins_over_other_files_with_the_same_name(workspace):
    _write_summary(
        workspace,
        _section("src/models/__init__.py", 1, "exports ResNet"),
        _section("src/data/__init__.py", 2, "exports CIFARLoader"),
    )

    result = _lookup("src/data/__init__.py")

    assert result["status"] == "summary_found"
    assert "CIFARLoader" in result["summary_content"]
    assert "ResNet" not in result["summary_content"]


def test_rewritten_file_returns_its_latest_summary(workspace):
    _write_summary(
        workspace,
        _section("src/train.py", 1, "old trainer with SGD"),
        _section("src/model.py", 2, "model"),
        _section("src/train.py", 5, "new trainer with AdamW"),
    )

    content = _lookup("src/train.py")["summary_content"]

    assert "AdamW" in content
    assert "SGD" not in content


@pytest.mark.parametrize(
    "spelling",
    ["src/model.py", "./src/model.py", "src\\model.py", "generate_code/src/model.py"],
)
def test_equivalent_spellings_of_the_same_path_match(workspace, spelling):
    _write_summary(workspace, _section("src/model.py", 1, "class Net"))

    result = _lookup(spelling)

    assert result["status"] == "summary_found"
    assert "class Net" in result["summary_content"]


def test_absolute_path_inside_workspace_matches(workspace):
    _write_summary(workspace, _section("src/model.py", 1, "class Net"))

    assert _lookup(str(workspace / "src" / "model.py"))["status"] == "summary_found"


def test_unique_partial_path_still_matches_on_directory_boundary(workspace):
    _write_summary(workspace, _section("src/models/resnet.py", 1, "class ResNet"))

    assert _lookup("models/resnet.py")["status"] == "summary_found"
    assert _lookup("resnet.py")["status"] == "summary_found"


def test_ambiguous_partial_path_is_not_guessed(workspace):
    _write_summary(
        workspace,
        _section("src/models/__init__.py", 1, "exports ResNet"),
        _section("src/data/__init__.py", 2, "exports CIFARLoader"),
    )

    assert _lookup("__init__.py")["status"] == "no_summary"


def test_absolute_path_outside_workspace_does_not_match(workspace, tmp_path):
    _write_summary(workspace, _section("src/model.py", 1, "class Net"))
    reference = tmp_path / "reference_code" / "src" / "model.py"

    assert _lookup(str(reference))["status"] == "no_summary"
