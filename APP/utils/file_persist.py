"""
Persisting edited files to disk, and describing pending edits as diffs.

    apply_changes(file_path, new_content)
        Write new_content to disk, keeping the file's line endings and BOM.

    build_diff_payload(virtual_files, repo_path)
        Structured per-file diff (hunks with line numbers) of virtual_files
        against disk, for the frontend diff viewer.
"""

import difflib
from pathlib import Path

from utils.repo import read_source, to_relative

CONTEXT_LINES = 3


def apply_changes(file_path: str, new_content: str) -> None:
    """Overwrite file_path with new_content (whose newlines are \\n).

    Existing files keep their dominant line-ending style and UTF-8 BOM, so a
    one-line edit doesn't show up as a whole-file change in git.
    """
    target = Path(file_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    old = target.read_bytes() if target.exists() else b""
    text = new_content.replace("\r\n", "\n")
    crlf = old.count(b"\r\n")
    if crlf > old.count(b"\n") - crlf:
        text = text.replace("\n", "\r\n")
    data = text.encode("utf-8")
    if old.startswith(b"\xef\xbb\xbf"):
        data = b"\xef\xbb\xbf" + data
    target.write_bytes(data)


def read_disk_version(file_path: str) -> str | None:
    """Current on-disk text, or None if the file doesn't exist."""
    return read_source(file_path) if Path(file_path).exists() else None


def build_hunks(old: str, new: str) -> list[dict]:
    """
    Each hunk:
      {
        "old_start": int, "old_count": int,
        "new_start": int, "new_count": int,
        "lines": [{"type": "context"|"add"|"remove", "content": str}, ...]
      }
    """
    # split("\n") rather than splitlines(): a change that only adds or removes the
    # final newline must still show up as a diff.
    old_lines = old.split("\n") if old else []
    new_lines = new.split("\n") if new else []

    hunks = []
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for group in matcher.get_grouped_opcodes(CONTEXT_LINES):
        lines = []
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                lines += [{"type": "context", "content": l} for l in old_lines[i1:i2]]
            else:
                lines += [{"type": "remove", "content": l} for l in old_lines[i1:i2]]
                lines += [{"type": "add", "content": l} for l in new_lines[j1:j2]]
        i1, i2, j1, j2 = group[0][1], group[-1][2], group[0][3], group[-1][4]
        hunks.append({
            "old_start": i1 + 1 if i2 > i1 else i1, "old_count": i2 - i1,
            "new_start": j1 + 1 if j2 > j1 else j1, "new_count": j2 - j1,
            "lines": lines,
        })
    return hunks


def build_diff_payload(virtual_files: dict, repo_path: str) -> list[dict]:
    """
    One entry per file that differs from disk:
        {
          "file": absolute path (the id used in accept/decline replies),
          "display_path": repo-relative path,
          "is_new": bool,
          "new_content": full proposed text (for the editor's diff view),
          "hunks": [...]   # see build_hunks
        }
    """
    result = []
    for filepath, new_content in virtual_files.items():
        old = read_disk_version(filepath)
        if old == new_content:
            continue
        result.append({
            "file": filepath,
            "display_path": to_relative(repo_path, filepath),
            "is_new": old is None,
            "new_content": new_content,
            "hunks": build_hunks(old or "", new_content),
        })
    return result


def format_unified(files: list[dict]) -> str:
    """Plain-text rendering of build_diff_payload(), for clients without a diff UI."""
    marks = {"add": "+", "remove": "-", "context": " "}
    out = []
    for f in files:
        out.append(f"--- {'/dev/null' if f['is_new'] else f['display_path']}")
        out.append(f"+++ {f['display_path']}")
        for h in f["hunks"]:
            out.append(f"@@ -{h['old_start']},{h['old_count']} +{h['new_start']},{h['new_count']} @@")
            out += [marks[l["type"]] + l["content"] for l in h["lines"]]
    return "\n".join(out)
