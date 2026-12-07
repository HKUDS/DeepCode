"""LSP tool: diagnostics, hover, definition, references and symbols."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from core.harness.lsp import LSPManager, LSPServer
from core.harness.tools.lsp import LSPTool

_FIXTURE = Path(__file__).parent / "fixtures" / "fake_lsp_server.py"


def _tool(tmp_path: Path) -> LSPTool:
    server = LSPServer(
        "fake",
        (sys.executable, str(_FIXTURE)),
        "python",
        (".py",),
    )
    return LSPTool(tmp_path, LSPManager(tmp_path, servers=[server]))


@pytest.mark.asyncio
async def test_diagnostics_hover_definition_references_and_symbols(tmp_path):
    (tmp_path / "sample.py").write_text("x = 1\ndef main():\n    return x\n")
    tool = _tool(tmp_path)
    try:
        diagnostics = await tool.execute(action="diagnostics", file_path="sample.py")
        assert "undefined name 'x'" in diagnostics
        assert "sample.py:1:1: error" in diagnostics

        hover = await tool.execute(
            action="hover", file_path="sample.py", line=1, character=1
        )
        assert "fake hover" in hover

        definition = await tool.execute(
            action="definition", file_path="sample.py", line=2, character=3
        )
        assert "sample.py:2:3" in definition

        references = await tool.execute(
            action="references", file_path="sample.py", line=2, character=3
        )
        assert "sample.py:3:1" in references
        assert "sample.py:4:1" in references

        symbols = await tool.execute(action="symbols", file_path="sample.py")
        assert "function main (1:5)" in symbols
    finally:
        await tool.aclose()


@pytest.mark.asyncio
async def test_editing_the_file_refreshes_the_document(tmp_path):
    path = tmp_path / "sample.py"
    path.write_text("x = 1\n")
    tool = _tool(tmp_path)
    try:
        first = await tool.execute(action="diagnostics", file_path="sample.py")
        assert "undefined name" in first

        path.write_text("x = 2\n")
        second = await tool.execute(action="diagnostics", file_path="sample.py")
        assert "undefined name" in second
    finally:
        await tool.aclose()


@pytest.mark.asyncio
async def test_errors_are_actionable(tmp_path):
    (tmp_path / "sample.py").write_text("x = 1\n")
    tool = _tool(tmp_path)
    try:
        assert "unknown action" in await tool.execute(
            action="nope", file_path="sample.py"
        )
        assert "no such file" in await tool.execute(
            action="diagnostics", file_path="missing.py"
        )
        assert "inside the workspace" in await tool.execute(
            action="diagnostics", file_path="../outside.py"
        )
        assert "required" in await tool.execute(action="hover", file_path="sample.py")
    finally:
        await tool.aclose()


@pytest.mark.asyncio
async def test_missing_server_reports_the_install_hint(tmp_path):
    (tmp_path / "sample.py").write_text("x = 1\n")
    server = LSPServer(
        "missing",
        ("definitely-not-an-lsp-server",),
        "python",
        (".py",),
    )
    tool = LSPTool(tmp_path, LSPManager(tmp_path, servers=[server]))
    try:
        result = await tool.execute(action="diagnostics", file_path="sample.py")
        assert "not installed" in result
        assert "definitely-not-an-lsp-server" in result
    finally:
        await tool.aclose()


@pytest.mark.asyncio
async def test_an_unknown_extension_reports_no_server(tmp_path):
    (tmp_path / "notes.txt").write_text("hello\n")
    tool = _tool(tmp_path)
    try:
        result = await tool.execute(action="diagnostics", file_path="notes.txt")
        assert "No language server is configured" in result
    finally:
        await tool.aclose()
