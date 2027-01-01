"""A GUI must never raise an interactive prompt.

gcs_deepdive polls the modem on a 5-second timer, and its local helper call used
to be a bare `sudo python3 ...`. With no cached data that raises a password
prompt on whatever terminal launched the window; answering it, or pressing
Ctrl+D, closes the GUI, because sudo owns the foreground and not the GUI. That
happened on 2026-12-31 twice in a row.

These tests pin the rule at source level: every LOCAL sudo is non-interactive,
and every ssh already refuses to prompt.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "tools" / "gcs_deepdive.py"
TREE = ast.parse(SRC.read_text(encoding="utf-8"))


def _string_lists(node):
    """Every list literal, as (line, [string items, non-strings as None]).

    The first version of this helper kept only lists whose elements were ALL
    string constants -- and every real command here mixes strings with names
    (`helper`, `port`), while `all()` over an empty list is vacuously true, so
    empty lists got through instead. The analysis then had nothing to look at
    and the test passed against the bug it was written for. Hence: keep every
    non-empty list, and represent non-string elements as None.
    """
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.List) and n.elts:
            items = [
                e.value if isinstance(e, ast.Constant) and isinstance(e.value, str) else None
                for e in n.elts
            ]
            out.append((n.lineno, items))
    return out


def test_every_sudo_invocation_is_non_interactive():
    lists = _string_lists(TREE)
    assert lists, "no command lists found; the analysis is not looking at what it thinks"
    for line, items in lists:
        if "sudo" not in items:
            continue
        # Remote sudo runs inside an ssh argv and ssh already blocks prompting
        # with BatchMode=yes, so the interactive risk is the LOCAL ones.
        remote = "ssh" in items or any(
            isinstance(i, str) and i.startswith("BatchMode=yes") for i in items
        )
        if remote:
            continue
        idx = items.index("sudo")
        assert idx + 1 < len(items) and items[idx + 1] == "-n", (
            f"line {line}: local sudo without -n will prompt and can close the GUI"
        )


def test_every_ssh_refuses_to_ask_for_a_password():
    for line, items in _string_lists(TREE):
        if "ssh" not in items:
            continue
        assert "BatchMode=yes" in items, f"line {line}: ssh without BatchMode=yes can prompt"
