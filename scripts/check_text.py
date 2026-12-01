r"""Check that text files are UTF-8 without BOM, use LF, and that scratch files stay out.

Run it from the repository root:

    python tools/check_text.py                 # what git would store, from the index
    python tools/check_text.py --paths .       # every file under a directory

The rule behind it is ``conventions/workspace-file-safety``: a write through a Windows API
silently turns ``\\n`` into ``\\r\\n``, and a BOM breaks the first line of a JSON file for
readers that do not expect it.

The default mode reads the index, not the working copy: ``.gitattributes`` here declares
``* text=auto eol=lf``, so a CRLF in a checked-out file is committed as LF and is not a
problem. What git stores is what CI and a user's clone see.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

BOM = b"\xef\xbb\xbf"
SKIP_DIRECTORIES = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    ".worktree",
    "__pycache__",
    "htmlcov",
    "node_modules",
}
SCRATCH_PREFIXES = (".scratch", "scratch-")
GIT = shutil.which("git") or "git"


def index_contents(root: Path) -> list[tuple[Path, bytes]]:
    """The content git would store, read from the index instead of the working copy."""
    listed = subprocess.run(  # noqa: S603 - fixed arguments, no user input
        [GIT, "-C", str(root), "ls-files"],
        check=True,
        capture_output=True,
        text=True,
    )
    contents: list[tuple[Path, bytes]] = []
    for name in listed.stdout.splitlines():
        stored = subprocess.run(  # noqa: S603 - fixed arguments, no user input
            [GIT, "-C", str(root), "show", f":{name}"],
            check=False,
            capture_output=True,
        )
        if stored.returncode == 0:
            contents.append((root / name, stored.stdout))
    return contents


def walk_files(root: Path) -> Iterator[tuple[Path, bytes]]:
    """Every file under a directory, skipping the ones no rule applies to."""
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRECTORIES for part in path.parts) or not path.is_file():
            continue
        yield path, path.read_bytes()


def encoding_problems(items: Iterable[tuple[Path, bytes]]) -> list[str]:
    """BOM and CRLF problems, one line per file that has one."""
    problems: list[str] = []
    for path, data in items:
        if not data:
            continue
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if data.startswith(BOM):
            problems.append(f"{path}: starts with a UTF-8 BOM")
        if b"\r\n" in data:
            problems.append(f"{path}: uses CRLF line endings")
    return problems


def scratch_problems(items: Iterable[tuple[Path, bytes]]) -> list[str]:
    """Scratch files belong in .scratch/ and never in a commit."""
    return [
        f"{path}: scratch file inside the repository"
        for path, _ in items
        if path.name.startswith(SCRATCH_PREFIXES) or ".scratch" in path.parts
    ]


def main(argv: list[str] | None = None) -> int:
    """Report the problems of the given tree; the exit code says whether there are any."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--paths",
        type=Path,
        default=None,
        help="directory to walk instead of reading the git index",
    )
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository root")
    arguments = parser.parse_args(argv)

    root = arguments.paths or arguments.root
    items = list(walk_files(root)) if arguments.paths else index_contents(arguments.root)
    problems = encoding_problems(items) + scratch_problems(items)

    for problem in problems:
        print(problem)
    print(f"{len(items)} files checked, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
