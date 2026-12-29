"""notebook_edit — structured cell edits that keep ``.ipynb`` valid.

A notebook is JSON with a cell source stored as a list of lines, so a text
edit through ``edit`` risks corrupting the document. These tests pin the three
modes (replace / insert / delete), id and index targeting, the nbformat 4.4
vs 4.5 id rule, the workspace fence, and the file-edit permission scope.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.harness.approval_scope import session_scope
from core.harness.tools.notebook import NotebookEditTool


def _notebook(cells):
    return {
        "cells": cells,
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }


def _code_cell(cell_id, source):
    return {
        "cell_type": "code",
        "id": cell_id,
        "metadata": {},
        "execution_count": None,
        "outputs": [],
        "source": source.splitlines(keepends=True),
    }


@pytest.fixture()
def notebook_ws(tmp_path):
    nb = _notebook([_code_cell("first", "print(1)")])
    (tmp_path / "nb.ipynb").write_text(json.dumps(nb), encoding="utf-8")
    return tmp_path


@pytest.mark.asyncio
async def test_notebook_replace_by_number_and_id(notebook_ws):
    captured: list[str] = []
    tool = NotebookEditTool(str(notebook_ws), checkpoint_capture=captured.append)
    out = await tool.execute(
        notebook_path="nb.ipynb",
        edit_mode="replace",
        cell_number=0,
        new_source="print(2)\n",
        cell_type="markdown",
    )
    assert "Replaced cell 0" in out
    assert captured and captured[0].endswith("nb.ipynb")
    data = json.loads((notebook_ws / "nb.ipynb").read_text(encoding="utf-8"))
    assert data["cells"][0]["cell_type"] == "markdown"
    assert "outputs" not in data["cells"][0]
    out = await tool.execute(
        notebook_path="nb.ipynb",
        edit_mode="replace",
        cell_id="first",
        new_source="x = 1",
        cell_type="code",
    )
    assert "id first" in out
    data = json.loads((notebook_ws / "nb.ipynb").read_text(encoding="utf-8"))
    assert data["cells"][0]["cell_type"] == "code"
    assert data["cells"][0]["outputs"] == []


@pytest.mark.asyncio
async def test_notebook_insert_and_delete(notebook_ws):
    tool = NotebookEditTool(str(notebook_ws))
    out = await tool.execute(
        notebook_path="nb.ipynb",
        edit_mode="insert",
        cell_number=1,
        new_source="## Notes",
        cell_type="markdown",
    )
    assert "Inserted markdown cell at 1" in out
    data = json.loads((notebook_ws / "nb.ipynb").read_text(encoding="utf-8"))
    assert len(data["cells"]) == 2 and data["cells"][1]["cell_type"] == "markdown"

    out = await tool.execute(
        notebook_path="nb.ipynb", edit_mode="delete", cell_number=0
    )
    assert "Deleted cell 0" in out
    data = json.loads((notebook_ws / "nb.ipynb").read_text(encoding="utf-8"))
    assert [cell["cell_type"] for cell in data["cells"]] == ["markdown"]


@pytest.mark.asyncio
async def test_notebook_insert_respects_old_nbformat(tmp_path):
    nb = _notebook([_code_cell("legacy", "1")])
    nb["nbformat_minor"] = 4
    (tmp_path / "old.ipynb").write_text(json.dumps(nb), encoding="utf-8")
    out = await NotebookEditTool(str(tmp_path)).execute(
        notebook_path="old.ipynb", edit_mode="insert", new_source="2"
    )
    assert "id none" in out
    data = json.loads((tmp_path / "old.ipynb").read_text(encoding="utf-8"))
    assert "id" not in data["cells"][-1]


@pytest.mark.asyncio
async def test_notebook_validation_and_fence(notebook_ws, tmp_path_factory):
    tool = NotebookEditTool(str(notebook_ws))
    assert "not a notebook" in await tool.execute(
        notebook_path="nb.txt", new_source="x"
    )
    assert "not found" in await tool.execute(
        notebook_path="missing.ipynb", new_source="x"
    )
    assert "new_source is required" in await tool.execute(
        notebook_path="nb.ipynb", edit_mode="insert"
    )
    assert "no target cell" in await tool.execute(
        notebook_path="nb.ipynb", new_source="x"
    )
    outside = tmp_path_factory.mktemp("outside") / "o.ipynb"
    outside.write_text(json.dumps(_notebook([])), encoding="utf-8")
    out = await tool.execute(notebook_path=str(outside), new_source="x")
    assert "outside the workspace" in out


def test_notebook_path_is_scoped_as_a_file_edit(notebook_ws):
    inside = session_scope(
        "notebook_edit", {"notebook_path": "nb.ipynb"}, str(notebook_ws)
    )
    assert inside.keys and inside.keys[0].startswith("edits:")
    outside = str(notebook_ws.parent / "other.ipynb")
    scoped = session_scope(
        "notebook_edit", {"notebook_path": outside}, str(notebook_ws)
    )
    assert scoped.keys and scoped.keys[0].startswith("edit:")


@pytest.mark.asyncio
async def test_edit_preserves_private_permissions_and_checks_insert_target(notebook_ws):
    import os
    import stat

    target = notebook_ws / "nb.ipynb"
    target.chmod(0o600)
    tool = NotebookEditTool(str(notebook_ws))
    original = target.read_bytes()
    bad = await tool.execute(
        notebook_path="nb.ipynb",
        edit_mode="insert",
        cell_id="missing",
        new_source="sample",
    )
    assert bad.startswith("Error:") and target.read_bytes() == original
    result = await tool.execute(
        notebook_path="nb.ipynb", cell_number=0, new_source="sample"
    )
    assert "Replaced" in result
    if os.name == "posix":
        assert stat.S_IMODE(target.stat().st_mode) == 0o600


@pytest.mark.asyncio
@pytest.mark.parametrize("attachments", [{}, {"plot.png": {"image/png": "YWJj"}}])
async def test_convert_markdown_with_attachments_to_code(tmp_path, attachments):
    cell = {
        "cell_type": "markdown",
        "id": "plot",
        "metadata": {},
        "attachments": attachments,
        "source": ["![plot](attachment:plot.png)"],
    }
    path = tmp_path / "nb.ipynb"
    original = json.dumps(_notebook([cell]))
    path.write_text(original, encoding="utf-8")
    result = await NotebookEditTool(str(tmp_path)).execute(
        notebook_path="nb.ipynb",
        edit_mode="replace",
        cell_id="plot",
        new_source="print(1)",
        cell_type="code",
    )
    if attachments:
        assert result.startswith("Error:") and "attachments" in result
        assert path.read_text(encoding="utf-8") == original
    else:
        assert "Replaced cell" in result
        assert json.loads(path.read_text(encoding="utf-8"))["cells"] == [
            _code_cell("plot", "print(1)")
        ]
