"""The watch on a test run that never ends (tests/conftest.py)."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

HANGS_IN_A_TEST = """
import time

def test_that_never_returns():
    time.sleep(120)
"""

HANGS_AT_EXIT = """
import threading, time

def keeps_the_interpreter():
    time.sleep(120)

def test_that_leaves_a_thread_behind():
    threading.Thread(target=keeps_the_interpreter).start()
"""


@pytest.mark.parametrize(
    ("body", "where"),
    [
        (HANGS_IN_A_TEST, "test_that_never_returns"),
        (HANGS_AT_EXIT, "keeps_the_interpreter"),
    ],
)
def test_a_run_that_hangs_is_stopped_and_says_where(tmp_path, monkeypatch, body, where):
    (tmp_path / "test_hang.py").write_text(body, encoding="utf-8")
    monkeypatch.setenv("DEEPCODE_TEST_RUN_LIMIT", "3")
    started = time.monotonic()

    run = subprocess.run(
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
            str(tmp_path / "test_hang.py"),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )

    assert run.returncode == 3, run.stdout + run.stderr
    assert time.monotonic() - started < 60
    assert "The test run is still going after 3 s" in run.stderr
    assert where in run.stderr  # the stack that shows what it was waiting in


def test_a_run_that_ends_is_left_alone(tmp_path, monkeypatch):
    (tmp_path / "test_fine.py").write_text("def test_fine():\n    pass\n", "utf-8")
    monkeypatch.setenv("DEEPCODE_TEST_RUN_LIMIT", "30")

    run = subprocess.run(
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
            str(tmp_path / "test_fine.py"),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=90,
    )

    assert run.returncode == 0, run.stdout + run.stderr
    assert "still going" not in run.stderr


LEAVES_A_PROCESS = """
import subprocess

def test_that_leaves_a_process_holding_the_output(capfd):
    with capfd.disabled():  # the child gets the run's real output, as a daemon would
        subprocess.Popen(["sleep", "300"])
"""


@pytest.mark.skipif(
    not Path("/proc/self/stat").is_file(), reason="processes are looked up in /proc"
)
def test_a_process_left_holding_the_output_is_named_and_stopped(tmp_path, monkeypatch):
    # A CI step ends when nothing holds its output pipe any more. Reading
    # the run's output to its end, as here, waits for the same thing.
    (tmp_path / "test_left.py").write_text(LEAVES_A_PROCESS, encoding="utf-8")
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("DEEPCODE_TEST_RUN_LIMIT", "0")
    started = time.monotonic()

    run = subprocess.run(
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
            str(tmp_path / "test_left.py"),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert run.returncode == 0, run.stdout + run.stderr
    assert time.monotonic() - started < 60
    assert "Still holding this test run's output, and stopped:" in run.stderr
    assert "sleep 300" in run.stderr
