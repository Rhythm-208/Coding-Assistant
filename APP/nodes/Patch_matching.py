"""
Search/replace logic shared by validate_diff and apply_diff.

Both nodes call apply_blocks(), so a patch that validates is guaranteed to
apply. Matching ignores trailing whitespace, blank lines around the search block
and a missing common indentation, but otherwise requires every line to match
exactly - it never "matches" the wrong block just because it looks similar. A block that matches in more
than one place is rejected rather than applied to the first hit.
"""

import os
from pathlib import Path

from utils.repo import is_test_file, read_source, resolve_in_repo, to_relative


class PatchError(ValueError):
    """A proposed patch can't be applied. The message is shown to the model on retry."""


def _find_all(search_lines: list[str], content_lines: list[str]) -> list[int]:
    needle = [l.rstrip() for l in search_lines]
    hay = [l.rstrip() for l in content_lines]
    n = len(needle)
    return [i for i in range(len(hay) - n + 1) if hay[i:i + n] == needle]


def _strip_blank_ends(lines: list[str]) -> list[str]:
    start, end = 0, len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return lines[start:end]


def _indent(line: str) -> str:
    return line[:len(line) - len(line.lstrip())]


def _missing_indent(search_lines: list[str], window: list[str]) -> tuple[str, str] | None:
    """
    If search_lines equals window except for missing indentation, the indentation
    to add to (first line, other lines). Models tend to strip it from the whole
    block, or from its first line only.
    """
    added = []
    for wanted, actual in zip(search_lines, window):
        if wanted.strip() != actual.strip():
            return None
        if wanted.strip():
            if not _indent(actual).endswith(_indent(wanted)):
                return None
            added.append(_indent(actual)[:len(_indent(actual)) - len(_indent(wanted))])
    first, rest = added[0], set(added[1:]) or {added[0]}
    return (first, rest.pop()) if rest in ({first}, {""}) else None


def _reindent(replace_lines: list[str], search_first: str, first: str, rest: str) -> list[str]:
    if not replace_lines or _indent(replace_lines[0]) != _indent(search_first):
        return replace_lines  # the model indented the replacement correctly
    return [
        (first if i == 0 else rest) + line if line.strip() else line
        for i, line in enumerate(replace_lines)
    ]


def apply_match(search: str, replace: str, content: str) -> str:
    """Replace the single occurrence of `search` in `content`; other lines are untouched."""
    content_lines = content.split("\n")
    search_lines = search.replace("\r\n", "\n").split("\n")
    replace_lines = replace.replace("\r\n", "\n").split("\n") if replace else []

    hits = _find_all(search_lines, content_lines)
    if not hits:
        # Models often add or drop a newline around the block.
        search_lines = _strip_blank_ends(search_lines)
        replace_lines = _strip_blank_ends(replace_lines)
        hits = _find_all(search_lines, content_lines) if search_lines else []

    if not hits and search_lines:
        n = len(search_lines)
        shifts = {
            i: shift for i in range(len(content_lines) - n + 1)
            if (shift := _missing_indent(search_lines, content_lines[i:i + n]))
        }
        hits = list(shifts)
        if len(hits) == 1:
            replace_lines = _reindent(replace_lines, search_lines[0], *shifts[hits[0]])

    if not hits:
        raise PatchError(
            "your SEARCH block was not found. Copy the search text verbatim from the "
            f"file's current content, keeping it short.\n\nYour SEARCH block was:\n{search}"
        )
    if len(hits) > 1:
        raise PatchError(
            f"your SEARCH block matches {len(hits)} places (lines "
            f"{', '.join(str(h + 1) for h in hits[:10])}). Include more surrounding lines "
            f"so it is unique.\n\nYour SEARCH block was:\n{search}"
        )
    start = hits[0]
    return "\n".join(content_lines[:start] + replace_lines + content_lines[start + len(search_lines):])


def apply_blocks(blocks, target_file: str, repo_path: str, virtual_files: dict) -> str:
    """Apply every block to target_file and return its new content. Nothing is written."""
    target = resolve_in_repo(repo_path, target_file)
    rel = to_relative(repo_path, target)
    on_disk = Path(target).exists()

    if on_disk and is_test_file(rel):
        raise PatchError(f"{rel} is an existing test file and must not be modified.")

    content = virtual_files.get(target)
    if content is None and on_disk:
        try:
            content = read_source(target)
        except (OSError, ValueError) as e:
            raise PatchError(str(e)) from e

    for block in blocks:
        # Tolerate a slightly wrong folder, but never apply another file's edit to this one.
        if os.path.basename(block.file_path.replace("\\", "/")) != os.path.basename(target):
            raise PatchError(f"a block targets '{block.file_path}', but the current task is only {rel}.")

        if not block.search.strip():
            if content and content.strip():
                raise PatchError(f"{rel} already has content - use a search/replace edit instead of an empty search.")
            content = block.replace.replace("\r\n", "\n")
        elif content is None:
            raise PatchError(f"{rel} does not exist yet - leave search empty and put the whole file in replace.")
        else:
            try:
                content = apply_match(block.search, block.replace, content)
            except PatchError as e:
                raise PatchError(f"in {rel}, {e}") from e
    return content
