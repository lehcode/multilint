"""Read Codex's apply_patch text and collect the paths its headers name.

Imported by ml_repo.py, which resolves the candidates returned here against the payload's cwd.
"""

from __future__ import annotations

# Only these four lines name a file. Codex's patch grammar (developers.openai.com/codex/hooks,
# `## apply_patch`) has no line numbers and no unified-diff headers: `*** Begin Patch` and `*** End
# Patch` frame the whole patch, hunks open with `@@` or `@@ <context>`, `*** End of File` closes one,
# and none of those three or an `@@` line ever carries a path.
DIRECTIVES = ("*** Add File:", "*** Update File:", "*** Delete File:", "*** Move to:")

# Codex documents tool_input.command. The other three are read because they name the same string in
# a build that renames the field: an unparsed patch yields no candidates, and lint_changed.py's
# response to no candidates is silence, never an invented subject.
PAYLOAD_KEYS = ("command", "patch", "input", "diff")


def patch_command(payload: dict) -> str | None:
    """The patch text the payload's tool_input carries, or None when it carries none."""
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    for key in PAYLOAD_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def header_path(line: str) -> str | None:
    """The path a directive names, or None when the line names no file.

    A line starting with `+`, `-` or a space is body content: it is text written into a file, and it
    can name a path (`+++ pkg/other.py` inside a python file that documents a patch) without the patch
    ever claiming that file was touched. Those lines cannot match a directive because every directive
    starts with `*`, so the rule needs no separate test.
    """
    for directive in DIRECTIVES:
        if line.startswith(directive):
            path = line[len(directive) :].strip()
            return path or None
    return None


def patch_paths(payload: dict) -> list[str]:
    """The paths the payload's patch names, in first-seen order with duplicates collapsed.

    A payload with no patch string gives []. A truncated or malformed patch gives the headers seen
    before the cut, since a broken patch is Codex's problem and the hook must not raise into a
    session. `*** Delete File:` is collected like any other candidate: PostToolUse runs after the
    tool, so that path is already gone and ml_repo's readable-file rule drops it.
    """
    text = patch_command(payload)
    if text is None:
        return []
    paths: list[str] = []
    for line in text.splitlines():
        path = header_path(line)
        if path is not None and path not in paths:
            paths.append(path)
    return paths
