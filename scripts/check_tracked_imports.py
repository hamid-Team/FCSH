#!/usr/bin/env python3
"""Fail if a test imports a module that git does not track.

WHY THIS EXISTS

On 2026-12-21, `tools/lte_command.py` and its fifteen tests existed on the
developer's disk but had never been committed. Every test passed locally, and
none had ever run in CI: a fresh clone simply did not contain the module, so the
import failed there and the suite could not even start. The same was true of
`pi/jumper_check.py`.

That is the failure mode this project keeps recording in other forms -- a check
that cannot fail, a "ready" message printed unconditionally, a modem diagnosed as
hung because a port was not where the tool looked. A test that is not in the
repository is a check that cannot fail, so this script makes the condition
explicit and mechanical.

HOW IT WORKS

It parses every test file with `ast`, collects the modules they import, resolves
each to a path inside the repository, and asks `git ls-files` whether that path is
tracked. Standard-library and third-party imports are ignored: only a module that
resolves to a file in this checkout is checked.

It also reports tracked `.py` files that are empty, because an interrupted
checkout has produced that twice on this project's storage.

Exit status is non-zero when an untracked module is imported, or when a tracked
Python file is empty.

Usage:
    python3 scripts/check_tracked_imports.py
    python3 scripts/check_tracked_imports.py --root /path/to/repo
"""

from __future__ import annotations

import argparse
import ast
import subprocess
import sys
from pathlib import Path


def tracked_paths(root: Path) -> set[str]:
    """Paths git tracks, relative to the repository root."""
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files"], capture_output=True, text=True, check=False
    )
    if out.returncode != 0:
        return set()
    return {line.strip() for line in out.stdout.splitlines() if line.strip()}


def imported_modules(tree: ast.AST) -> set[str]:
    """Top-level module names imported anywhere in a file."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # a relative import; resolved by location, not name
                continue
            if node.module:
                names.add(node.module.split(".")[0])
    return names


def resolve(module: str, search: list[Path]) -> Path | None:
    """Path of the module inside the repository, or None if it is external."""
    for base in search:
        for cand in (base / f"{module}.py", base / module / "__init__.py"):
            if cand.exists():
                return cand
    return None


def empty_tracked(root: Path, tracked: set[str]) -> list[str]:
    """Tracked Python files that are empty.

    `tools/qfi/__init__.py` is legitimately empty, so it is excluded by name.
    """
    allowed_empty = {"tools/qfi/__init__.py"}
    bad = []
    for rel in sorted(tracked):
        if not rel.endswith(".py") or rel in allowed_empty:
            continue
        p = root / rel
        try:
            if p.stat().st_size == 0:
                bad.append(rel)
        except OSError:
            bad.append(rel)  # tracked but missing from the worktree
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".", help="repository root (default: .)")
    args = ap.parse_args()
    root = Path(args.root).resolve()

    tracked = tracked_paths(root)
    if not tracked:
        print("SKIP: not a git checkout; cannot tell which files are tracked")
        return 0

    search = [root, root / "tools", root / "code", root / "pi", root / "scripts", root / "tests"]
    tests = sorted((root / "tests").glob("test_*.py"))
    if not tests:
        print("SKIP: no tests found")
        return 0

    untracked: list[tuple[str, str, str]] = []
    for t in tests:
        try:
            tree = ast.parse(t.read_text())
        except SyntaxError as e:
            print(f"FAIL: {t.relative_to(root)} does not parse: {e}")
            return 1
        for mod in imported_modules(tree):
            path = resolve(mod, search)
            if path is None:
                continue  # standard library or third party
            try:
                rel = str(path.relative_to(root))
            except ValueError:
                continue
            if rel not in tracked:
                untracked.append((str(t.relative_to(root)), mod, rel))

    empty = empty_tracked(root, tracked)

    if untracked:
        print("FAIL: tests import modules that git does not track.")
        print("      A test that is not in the repository has never run in CI.\n")
        for test, mod, rel in untracked:
            print(f"  {rel}")
            print(f"      imported as '{mod}' by {test}")
        print("\n  Fix: git add the module (and any test that covers it).")
    if empty:
        print("FAIL: tracked Python files are empty (an interrupted checkout).\n")
        for rel in empty:
            print(f"  {rel}")
        print("\n  Fix: git checkout -- <file>, or restore it from the commit.")

    if untracked or empty:
        return 1
    print(f"PASS  {len(tests)} test files; every module they import is tracked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
