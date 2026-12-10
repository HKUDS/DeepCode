"""A test id too long for CI's log is refused at collection (tests/conftest.py)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _collect(tmp_path: Path, body: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "test_ids.py").write_text(body, encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-p",
            "tests.conftest",
            "--rootdir",
            str(tmp_path),
            str(tmp_path / "test_ids.py"),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_a_parameter_that_would_be_printed_at_length_is_refused(tmp_path):
    run = _collect(
        tmp_path,
        "import pytest\n\n"
        "@pytest.mark.parametrize('name', ['p' * 50_000])\n"
        "def test_long(name):\n    pass\n",
    )

    assert run.returncode != 0
    report = run.stdout + run.stderr
    assert "longer than 1,000 characters" in report and "`ids=`" in report
    assert len(report) < 20_000  # and is itself not printed at length


def test_the_same_parameter_with_a_name_runs(tmp_path):
    run = _collect(
        tmp_path,
        "import pytest\n\n"
        "@pytest.mark.parametrize('name', ['p' * 50_000], ids=['long'])\n"
        "def test_long(name):\n    assert len(name) == 50_000\n",
    )

    assert run.returncode == 0, run.stdout + run.stderr
