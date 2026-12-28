"""SAME_CODE: the change replaced some code, and an untouched file still has it."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import prism_diff  # noqa: E402
import prism_gate  # noqa: E402

OPEN = '    with Path(path).open("w", encoding="utf-8") as file:\n'
SAVE = "def save(path, rows):\n" + OPEN + "        file.write(rows)\n"
FIXED = "def save(path, rows):\n    write_safely(path, rows)\n"


def check(root: Path, before: dict[str, str], after: dict[str, str], files: list[str] | None = None) -> list[str]:
    def put(files: dict[str, str]) -> None:
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")

    put(before)
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    put(after)
    out, rc, summary = prism_gate.run_check(root, base_ref="HEAD", files=files)
    assert rc == 0, out
    found = [w for w in summary["warnings"] if "SAME_CODE" in w]
    assert all(w in out for w in found), "a warning nobody sees does not help"
    return found


def test_names_the_place_that_was_left_behind(tmp_path: Path) -> None:
    (found,) = check(tmp_path, {"jobs.py": SAVE, "spools.py": "\n" + SAVE}, {"jobs.py": FIXED})
    assert found.startswith("spools.py:3: [WARN:SAME_CODE]") and "replaced in jobs.py" in found and OPEN.strip() in found


def test_javascript_too(tmp_path: Path) -> None:
    line = "  total = Math.round(price * count * 100) / 100;\n"
    (found,) = check(tmp_path, {"a.js": line, "b.js": line}, {"a.js": "  total = cents(price, count);\n"})
    assert found.startswith("b.js:1:")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ({"a.py": SAVE, "b.py": SAVE}, {"a.py": FIXED, "b.py": FIXED}),  # both fixed
        ({"a.py": SAVE, "b.py": SAVE}, {"a.py": SAVE + "\n\nX = 1\n"}),  # nothing replaced
        ({"a.py": SAVE, "b.py": SAVE}, {"a.py": FIXED, "c.py": SAVE}),  # moved, not replaced
        ({"a.py": SAVE, "tests/test_b.py": SAVE, "docs/b.py": SAVE}, {"a.py": FIXED}),  # not the product
        ({"tests/test_a.py": SAVE, "b.py": SAVE}, {"tests/test_a.py": FIXED}),
        ({"a.py": "x = 1  # " + OPEN, "b.py": "y = 2  # " + OPEN}, {"a.py": "x = 1\n"}),  # only a comment
        ({"a.py": "def f(a: dict[str, int] | None = None): return a\n", "b.py": "def f(a: dict[str, int] | None = None): return a\n"}, {"a.py": "def f(a): return a\n"}),
        ({"a.py": "x = f(a, b)\n", "b.py": "x = f(a, b)\n"}, {"a.py": "x = 1\n"}),  # too short to mean anything
    ],
    ids=["both-fixed", "nothing-replaced", "moved", "tests-and-docs", "changed-test", "comment", "signature", "short"],
)
def test_stays_quiet(tmp_path: Path, before: dict[str, str], after: dict[str, str]) -> None:
    assert check(tmp_path, before, after) == []


def test_a_narrowed_check_knows_the_other_file_changed_too(tmp_path: Path) -> None:
    assert check(tmp_path, {"a.py": SAVE, "b.py": SAVE}, {"a.py": FIXED, "b.py": SAVE + "\n\nX = 1\n"}, files=["a.py"]) == []


def test_many_places_stay_short(tmp_path: Path) -> None:
    found = check(tmp_path, {f"{n}.py": SAVE for n in "abcdef"}, {"a.py": FIXED})
    assert len(found) == 4 and found[-1].endswith("and 2 more file(s)")


def test_numbers_and_brackets_alone_are_not_a_copy() -> None:
    assert prism_diff._token_runs("a[0] = b[1]") == {}
    assert list(prism_diff._token_runs("\na[0] = b[_c]").values()) == [2]


def test_three_places_are_all_named(tmp_path: Path) -> None:
    found = check(tmp_path, {f"{n}.py": SAVE for n in "abcd"}, {"a.py": FIXED})
    assert [w[:4] for w in found] == ["b.py", "c.py", "d.py"]
