"""
Everything that reads the user's repository: path resolution, file listing,
text reading and the "what does the model get to see" policy.

All paths kept in the graph state are absolute and have been through
resolve_in_repo(), so the rest of the code can compare them as plain strings.
"""

import os
import re
import subprocess
from pathlib import Path

SKIP_DIRS = {
    ".git", "__pycache__", "node_modules", ".venv", "venv", "env", ".idea",
    ".vs", ".vscode", "dist", "build", ".mypy_cache", ".pytest_cache", ".tox",
}
MAX_FILE_CHARS = 50_000       # a single file larger than this is not inlined in a prompt
MAX_CONTEXT_CHARS = 200_000   # total budget for inlined file contents
MAX_TREE_ENTRIES = 1_500


def resolve_in_repo(repo_path: str, file_path: str) -> str:
    """Absolute path of file_path, which may be absolute or repo-relative.

    Raises ValueError if it points outside the repository. Paths come from an
    LLM, so this is the check that keeps edits inside the user's project.
    """
    if not file_path or not file_path.strip():
        raise ValueError("Empty file path.")
    root = os.path.realpath(repo_path)
    full = os.path.realpath(os.path.join(root, file_path.strip()))
    try:
        inside = os.path.normcase(os.path.commonpath([root, full])) == os.path.normcase(root)
    except ValueError:  # different drives on Windows
        inside = False
    if not inside:
        raise ValueError(f"{file_path} is outside the repository.")
    if ".git" in Path(os.path.relpath(full, root)).parts:
        raise ValueError(f"{file_path} is inside .git.")
    return full


def to_relative(repo_path: str, file_path: str) -> str:
    """Repo-relative path with forward slashes (for display and for the Linux sandbox)."""
    return Path(os.path.relpath(file_path, os.path.realpath(repo_path))).as_posix()


def is_test_file(rel_path: str) -> bool:
    """Looks only at the repo-relative path, so a repo in a folder called 'Testing' is fine."""
    parts = rel_path.lower().replace("\\", "/").split("/")
    name = parts[-1]
    return (
        any(p in ("test", "tests", "__tests__") for p in parts[:-1])
        or name == "conftest.py"
        or name.startswith("test_")
        or bool(re.search(r"(_test|\.test|\.spec)\.\w+$", name))
    )


def is_secret_file(rel_path: str) -> bool:
    """Files whose contents must never be sent to a model provider."""
    name = rel_path.lower().replace("\\", "/").split("/")[-1]
    if name in (".env.example", ".env.sample", ".env.template"):
        return False
    return (
        name == ".env" or name.startswith(".env.")
        or name.endswith((".pem", ".key", ".pfx", ".p12"))
        or name.startswith(("id_rsa", "id_ed25519", "id_ecdsa"))
        or name in ("credentials.json", ".netrc", ".npmrc", ".pypirc")
    )


def read_source(file_path: str) -> str:
    """Text of a file with line endings normalised to \\n.

    apply_changes() restores the original line endings and BOM on write.
    Raises ValueError for non-UTF-8 files: decoding them lossily would silently
    corrupt them when the edited text is written back.
    """
    data = Path(file_path).read_bytes()
    if b"\0" in data[:8192]:
        raise ValueError(f"{file_path} is a binary file.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise ValueError(f"{file_path} is not UTF-8 text.") from e
    return text.replace("\r\n", "\n")


def list_repo_files(repo_path: str) -> list[str]:
    """Repo-relative file paths. Honours .gitignore when the folder is a git repo."""
    root = Path(repo_path)
    names = None
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=repo_path, capture_output=True, timeout=30,
        )
        if out.returncode == 0:
            names = [n for n in out.stdout.decode("utf-8", "replace").split("\0") if n]
    except (OSError, subprocess.TimeoutExpired):
        pass

    if names is None:
        names = []
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            names += [(Path(folder) / f).relative_to(root).as_posix() for f in files]

    return sorted({
        n for n in names
        if not SKIP_DIRS.intersection(Path(n).parts[:-1]) and (root / n).is_file()
    })


def build_repo_context(repo_path: str, query: str, virtual_files: dict | None = None) -> str:
    """File tree plus file contents for a prompt.

    Files are ranked by how well they match the words in `query`, so when a repo
    is too big for the budget the likely relevant files are the ones inlined.
    virtual_files (pending, unsaved edits) take precedence over disk.
    """
    virtual = {to_relative(repo_path, p): c for p, c in (virtual_files or {}).items()}
    names = sorted(set(list_repo_files(repo_path)) | set(virtual))
    words = set(re.findall(r"[a-z_][a-z0-9_]{2,}", query.lower()))

    ranked = []
    for name in names:
        if is_secret_file(name):
            continue
        text = virtual.get(name)
        if text is None:
            full = os.path.join(repo_path, name)
            try:
                if os.path.getsize(full) > MAX_FILE_CHARS * 4:
                    continue
                # resolve_in_repo rejects symlinks that lead out of the repo
                text = read_source(resolve_in_repo(repo_path, name))
            except (OSError, ValueError):
                continue
        if len(text) > MAX_FILE_CHARS:
            continue
        path_l, text_l = name.lower(), text.lower()
        score = sum(5 * (w in path_l) + min(text_l.count(w), 5) for w in words)
        ranked.append((-score, name, text))
    ranked.sort()

    used, chosen = 0, []
    for _, name, text in ranked:
        if used + len(text) <= MAX_CONTEXT_CHARS:
            used += len(text)
            chosen.append((name, text))

    tree = "\n".join(names[:MAX_TREE_ENTRIES])
    if len(names) > MAX_TREE_ENTRIES:
        tree += f"\n... and {len(names) - MAX_TREE_ENTRIES} more"
    shown = {n for n, _ in chosen}
    omitted = [n for n in names if n not in shown]

    out = f"FILES IN THE REPOSITORY:\n{tree}\n\n"
    if omitted:
        out += (
            "The contents of these files are NOT shown (too large, binary or private): "
            + ", ".join(omitted[:100]) + "\n\n"
        )
    return out + "\n\n".join(f"===== {n} =====\n{t}" for n, t in chosen)
