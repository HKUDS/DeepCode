"""notebook_edit — structured edits to Jupyter ``.ipynb`` cells.

A notebook is JSON, so editing it as text through ``edit`` risks corrupting
the document (and a single cell's source is usually a list of lines, not one
string). This tool replaces, inserts, or deletes one cell by id or 0-based
index and writes valid nbformat JSON back. It participates in the same
workspace fence and per-turn checkpoint as the other file tools.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from core.agent_runtime.tools.base import Tool, tool_parameters
from core.harness.tools.files import _resolve, _within

_MODES = ("replace", "insert", "delete")
_CELL_TYPES = ("code", "markdown")


def _source_lines(source: Any) -> list[str]:
    if isinstance(source, list):
        return [str(part) for part in source]
    if isinstance(source, str):
        return source.splitlines(keepends=True)
    return []


def _new_cell(source: str, cell_type: str, *, with_id: bool) -> dict[str, Any]:
    cell: dict[str, Any] = {
        "cell_type": cell_type,
        "metadata": {},
        "source": _source_lines(source),
    }
    if with_id:
        # Cell ids are nbformat 4.5+; older files reject the extra field.
        cell["id"] = f"cell-{uuid.uuid4().hex[:8]}"
    if cell_type == "code":
        cell["outputs"] = []
        cell["execution_count"] = None
    return cell


def _coerce_cell_type(cell: dict[str, Any], cell_type: str) -> None:
    cell["cell_type"] = cell_type
    if cell_type == "markdown":
        cell.pop("outputs", None)
        cell.pop("execution_count", None)
    else:
        cell.setdefault("outputs", [])
        cell.setdefault("execution_count", None)


@tool_parameters(
    {
        "type": "object",
        "properties": {
            "notebook_path": {
                "type": "string",
                "description": "Path to the .ipynb notebook (relative or absolute).",
            },
            "edit_mode": {
                "type": "string",
                "enum": list(_MODES),
                "description": (
                    "replace (default) rewrites a cell's source; insert adds a "
                    "new cell; delete removes the target cell."
                ),
            },
            "cell_id": {
                "type": "string",
                "description": "Target cell id (nbformat 4.5). Overrides cell_number.",
            },
            "cell_number": {
                "type": "integer",
                "description": "0-based target cell index, used when cell_id is absent.",
            },
            "new_source": {
                "type": "string",
                "description": "New cell source. Required for replace and insert.",
            },
            "cell_type": {
                "type": "string",
                "enum": list(_CELL_TYPES),
                "description": (
                    "code or markdown. On replace, also converts the cell type. "
                    "Defaults to code for a new cell."
                ),
            },
        },
        "required": ["notebook_path"],
    }
)
class NotebookEditTool(Tool):
    """Replace, insert, or delete one cell in a Jupyter notebook."""

    def __init__(
        self,
        workspace: str,
        *,
        allow_outside_workspace: bool = False,
        checkpoint_capture=None,
    ):
        self._workspace = str(workspace)
        self._allow_outside_workspace = allow_outside_workspace
        self._checkpoint_capture = checkpoint_capture

    @property
    def name(self) -> str:
        return "notebook_edit"

    @property
    def description(self) -> str:
        return (
            "Edit a Jupyter notebook (.ipynb) one cell at a time. Identify the "
            "cell by cell_id or 0-based cell_number, then replace its source, "
            "insert a new cell, or delete it. Keeps the notebook valid JSON; "
            "use read to inspect cells first."
        )

    @property
    def read_only(self) -> bool:
        return False

    async def execute(self, **kwargs: Any) -> Any:
        notebook_path = str(kwargs.get("notebook_path") or "").strip()
        if not notebook_path:
            return "Error: notebook_path is required."
        mode = str(kwargs.get("edit_mode") or "replace")
        if mode not in _MODES:
            return f"Error: edit_mode must be one of {', '.join(_MODES)}."
        cell_type = kwargs.get("cell_type")
        if cell_type is not None and cell_type not in _CELL_TYPES:
            return f"Error: cell_type must be one of {', '.join(_CELL_TYPES)}."
        new_source = kwargs.get("new_source")
        if mode in {"replace", "insert"} and new_source is None:
            return f"Error: new_source is required for {mode}."

        target = _resolve(self._workspace, notebook_path)
        if not self._allow_outside_workspace and not _within(self._workspace, target):
            return (
                f"Error: refusing to edit outside the workspace: {notebook_path}. "
                "Edits are fenced to the workspace directory."
            )
        if target.suffix.lower() != ".ipynb":
            return f"Error: not a notebook: {notebook_path} (expected .ipynb)."
        if not target.exists():
            return f"Error: notebook not found: {notebook_path}."

        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            return f"Error: could not read {notebook_path}: {exc}"
        except json.JSONDecodeError as exc:
            return f"Error: {notebook_path} is not valid notebook JSON: {exc}"
        cells = data.get("cells") if isinstance(data, dict) else None
        if not isinstance(cells, list):
            return f"Error: {notebook_path} has no 'cells' list; not a notebook."

        index = self._find_index(
            cells, kwargs.get("cell_id"), kwargs.get("cell_number")
        )
        if index is None and mode != "insert":
            return (
                "Error: no target cell. Pass cell_id or cell_number "
                "(0-based); use read to list the notebook's cells."
            )
        if mode == "insert" and index is None:
            index = len(cells)  # no target given: append

        if mode == "delete":
            removed = cells.pop(index)
            removed_id = (
                removed.get("id", "none") if isinstance(removed, dict) else "none"
            )
            summary = f"Deleted cell {index} (id {removed_id})"
        elif mode == "insert":
            try:
                minor = int(data.get("nbformat_minor") or 0)
            except (TypeError, ValueError):
                minor = 0
            with_id = minor >= 5
            cell = _new_cell(str(new_source), cell_type or "code", with_id=with_id)
            cells.insert(index, cell)
            shown_id = cell.get("id", "none")
            summary = f"Inserted {cell['cell_type']} cell at {index} (id {shown_id})"
        else:
            cell = cells[index]
            if not isinstance(cell, dict):
                return f"Error: cell {index} in {notebook_path} is not an object."
            cell["source"] = _source_lines(str(new_source))
            if cell_type is not None:
                _coerce_cell_type(cell, cell_type)
            summary = (
                f"Replaced cell {index} (id {cell.get('id', 'none')}, "
                f"{cell.get('cell_type', 'unknown')})"
            )

        if self._checkpoint_capture is not None:
            self._checkpoint_capture(str(target))
        try:
            _write_notebook(target, data)
        except OSError as exc:
            return f"Error: could not write {notebook_path}: {exc}"
        return f"{summary} in {notebook_path}; {len(cells)} cell(s) total."

    @staticmethod
    def _find_index(cells: list[Any], cell_id: Any, cell_number: Any) -> int | None:
        if isinstance(cell_id, str) and cell_id.strip():
            wanted = cell_id.strip()
            for index, cell in enumerate(cells):
                if isinstance(cell, dict) and str(cell.get("id", "")) == wanted:
                    return index
            return None
        if cell_number is None:
            return None
        try:
            index = int(cell_number)
        except (TypeError, ValueError):
            return None
        return index if 0 <= index < len(cells) else None


def _write_notebook(target: Path, data: Any) -> None:
    """Write valid nbformat-ish JSON atomically (no half-written notebook)."""
    payload = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    temp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        temp.write_text(payload, encoding="utf-8")
        os.replace(temp, target)
    finally:
        try:
            temp.unlink()
        except OSError:
            pass
