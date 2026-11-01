#!/usr/bin/env python3
"""Decide which paths .multilintignore excludes from linting.

Imported by lint_changed.py, which skips an ignored edited file, and run by lint.sh as
``python3 ml_ignore.py --filter ROOT``, which reads paths on stdin and prints the ones that are not
ignored. Stdlib only and no ml_* imports: lint.sh runs it inside the container from the scripts mount.

Rules come from ml_default.multilintignore beside this file, then ROOT/.multilintignore; for each
path the last matching rule decides, so a project ``!openspec/`` re-includes a default. Syntax is a
gitignore subset:

- ``#`` comments and blank lines are skipped; a leading ``!`` negates.
- A trailing ``/`` matches directories only, which covers everything under them.
- A pattern containing ``/`` is anchored to ROOT (a leading ``/`` is dropped); one without ``/``
  matches any single path component below ROOT.
- ``*`` and ``?`` never cross ``/``; ``[...]`` is a character class (``[!...]`` negated); ``**/``
  matches zero or more directories, a trailing ``/**`` everything below.
- ``~/`` is the host home (ML_HOST_HOME inside the container) and matches absolute paths, so it
  applies whatever ROOT is.

Nothing here raises for bad input: an invalid pattern line is skipped and a path that cannot be
resolved is not ignored, because dropping a file from linting is the failure that hides problems.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Iterable, Iterator, NamedTuple

DEFAULTS_FILE = "ml_default.multilintignore"
PROJECT_FILE = ".multilintignore"


class Rule(NamedTuple):
    """One parsed pattern line."""

    regex: re.Pattern[str]
    negated: bool
    dir_only: bool
    anchored: bool
    absolute: bool


def host_home() -> Path:
    """The user's home on the host: ML_HOST_HOME when the container passes it, else this process's."""
    home = os.environ.get("ML_HOST_HOME", "")
    return Path(home) if os.path.isabs(home) else Path.home()


def _translate_star(glob: str, i: int) -> tuple[str, int]:
    """Regex for the ``*`` or ``**`` at glob[i], and the index after it."""
    if not glob.startswith("**", i):
        return "[^/]*", i + 1
    if glob.startswith("/", i + 2):
        return "(?:.*/)?", i + 3
    return ".*", i + 2


def _translate_class(glob: str, i: int) -> tuple[str, int]:
    """Regex for the ``[...]`` at glob[i], and the index after it; an unclosed ``[`` is literal."""
    end = glob.find("]", i + 2)
    if end == -1:
        return re.escape("["), i + 1
    body = glob[i + 1 : end].replace("\\", "\\\\")
    if body.startswith("!"):
        body = "^" + body[1:]
    return f"[{body}]", end + 1


def glob_to_regex(glob: str) -> str:
    """Translate one gitignore glob into a regex body, to be used with fullmatch()."""
    out: list[str] = []
    i = 0
    while i < len(glob):
        char = glob[i]
        if char == "*":
            token, i = _translate_star(glob, i)
        elif char == "[":
            token, i = _translate_class(glob, i)
        else:
            token, i = ("[^/]" if char == "?" else re.escape(char)), i + 1
        out.append(token)
    return "".join(out)


def parse_line(line: str) -> Rule | None:
    """The Rule for one pattern line, or None for a comment, a blank line or an invalid pattern."""
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    negated = text.startswith("!")
    text = text[1:] if negated else text
    dir_only = text.endswith("/")
    text = text.rstrip("/")
    absolute = text.startswith("~/")
    if absolute:
        text = str(host_home()) + text[1:]
    anchored = absolute or "/" in text
    if not absolute:
        text = text.lstrip("/")
    if not text:
        return None
    try:
        regex = re.compile(glob_to_regex(text))
    except re.error:
        return None
    return Rule(regex, negated, dir_only, anchored, absolute)


def _read_rules(path: Path) -> list[Rule]:
    """Rules from one ignore file; a missing or unreadable file contributes none."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    return [rule for rule in map(parse_line, lines) if rule is not None]


def load_patterns(root: Path | None) -> list[Rule]:
    """Built-in defaults, then ROOT/.multilintignore (none when ROOT is None); later rules win."""
    defaults = _read_rules(Path(__file__).with_name(DEFAULTS_FILE))
    return defaults if root is None else defaults + _read_rules(root / PROJECT_FILE)


def _matches(rule: Rule, candidate: Path, is_dir: bool, root: Path) -> bool:
    """Whether one rule matches one candidate (the path itself or one of its directories)."""
    if rule.dir_only and not is_dir:
        return False
    if rule.absolute:
        return rule.regex.fullmatch(str(candidate)) is not None
    if candidate == root or root not in candidate.parents:
        return False
    subject = candidate.relative_to(root).as_posix() if rule.anchored else candidate.name
    return rule.regex.fullmatch(subject) is not None


def is_ignored(path: Path, root: Path, rules: list[Rule]) -> bool:
    """Whether the last rule matching ``path`` or any directory above it ignores it."""
    try:
        path, root = path.resolve(), root.resolve()
        path_is_dir = path.is_dir()
    except (OSError, RuntimeError):
        return False
    candidates = [(path, path_is_dir)] + [(parent, True) for parent in path.parents if parent != parent.parent]
    ignored = False
    for rule in rules:
        if any(_matches(rule, candidate, is_dir, root) for candidate, is_dir in candidates):
            ignored = not rule.negated
    return ignored


def filter_paths(root: Path, lines: Iterable[str]) -> Iterator[str]:
    """The lines naming paths that are not ignored, unchanged and in order."""
    rules = load_patterns(root)
    for line in lines:
        name = line.rstrip("\r\n")
        if name and not is_ignored(Path(name), root, rules):
            yield name


def main(argv: list[str]) -> int:
    """``--filter ROOT``: copy stdin to stdout, dropping ignored paths."""
    if len(argv) != 2 or argv[0] != "--filter":
        print("usage: ml_ignore.py --filter ROOT", file=sys.stderr)
        return 2
    for name in filter_paths(Path(argv[1]), sys.stdin):
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
