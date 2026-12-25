from State import AgentState
from utils.file_persist import apply_changes, read_disk_version
from utils.repo import to_relative


def persist_approved(state: AgentState) -> dict:
    """
    Writes the user-approved files from virtual_files to real disk.

    Only files listed in diff_review_decision["accepted_files"] are persisted.
    A file that changed on disk since the patch was made is left alone, so the
    user's own edits are never overwritten.
    """
    accepted = (state.get("diff_review_decision") or {}).get("accepted_files", [])
    virtual_files = state.get("virtual_files") or {}
    base_files = state.get("base_files") or {}

    written, problems = [], []
    for filepath in accepted:
        if filepath not in virtual_files:
            continue
        name = to_relative(state["repo_path"], filepath)
        try:
            if read_disk_version(filepath) != base_files.get(filepath):
                problems.append(f"{name}: it changed on disk while you were reviewing")
                continue
            apply_changes(filepath, virtual_files[filepath])
            written.append(name)
        except (OSError, ValueError) as e:
            problems.append(f"{name}: {e}")

    if written:
        status = "done"
        summary = f"Applied changes to: {', '.join(written)}"
    elif problems:
        status = "failed"
        summary = "No files were modified."
    else:
        status = "rejected"
        summary = "No changes were accepted - no files modified."
    if problems:
        summary += "\n\nNot written:\n" + "\n".join(f"- {p}" for p in problems)

    return {"status": status, "messages": [("assistant", summary)]}
