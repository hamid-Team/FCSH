"""Tests for scripts/check_tracked_imports.py.

The script exists because `tools/lte_command.py` and its fifteen tests were on
disk but never committed: they passed locally and had never run in CI. A check
that only ever passes would repeat that mistake in a new form, so these tests
exercise both failure modes against throwaway git repositories.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_tracked_imports as cti  # noqa: E402


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def make_repo(tmp_path, files, track):
    repo = tmp_path / "r"
    (repo / "tools").mkdir(parents=True)
    (repo / "tests").mkdir()
    for rel, body in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    git(repo, "init", "-q")
    for rel in track:
        git(repo, "add", rel)
    git(repo, "-c", "user.email=a@b", "-c", "user.name=t", "commit", "-qm", "init")
    return repo


def run(repo):
    return cti.main.__wrapped__(repo) if hasattr(cti.main, "__wrapped__") else _run(repo)


def _run(repo):
    import argparse

    old = sys.argv
    sys.argv = ["x", "--root", str(repo)]
    try:
        return cti.main()
    finally:
        sys.argv = old


def test_tracked_import_passes(tmp_path):
    repo = make_repo(
        tmp_path,
        {"tools/present.py": "def f():\n    return 1\n", "tests/test_ok.py": "import present\n"},
        ["tools/present.py", "tests/test_ok.py"],
    )
    assert _run(repo) == 0


def test_untracked_import_fails(tmp_path):
    """The exact condition that hid fifteen guard tests from CI."""
    repo = make_repo(
        tmp_path,
        {
            "tools/present.py": "def f():\n    return 1\n",
            "tools/untracked.py": "def g():\n    return 2\n",
            "tests/test_bad.py": "import untracked\n",
        },
        ["tools/present.py", "tests/test_bad.py"],
    )
    assert _run(repo) == 1


def test_empty_tracked_file_fails(tmp_path):
    """The storage fault that produced five zero-byte files on this project."""
    repo = make_repo(
        tmp_path,
        {"tools/hollow.py": "def h():\n    return 3\n", "tests/test_none.py": "x = 1\n"},
        ["tools/hollow.py", "tests/test_none.py"],
    )
    (repo / "tools/hollow.py").write_text("")
    assert _run(repo) == 1


def test_standard_library_imports_are_ignored(tmp_path):
    repo = make_repo(
        tmp_path,
        {"tests/test_ok.py": "import json\nimport os\nfrom pathlib import Path\n"},
        ["tests/test_ok.py"],
    )
    assert _run(repo) == 0


def test_imported_modules_collects_both_forms():
    import ast

    tree = ast.parse("import alpha\nfrom beta import thing\nfrom .local import x\n")
    assert cti.imported_modules(tree) == {"alpha", "beta"}


def test_the_real_repository_passes():
    """The project itself must satisfy the gate it now enforces."""
    assert _run(ROOT) == 0
