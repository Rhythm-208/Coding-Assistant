from langsmith import traceable

from State import AgentState, ApplyResult
from nodes.Patch_matching import apply_blocks
from utils.file_persist import read_disk_version
from utils.repo import resolve_in_repo


@traceable(name="apply_diff")
def apply_diff(state: AgentState) -> dict:
    """
    Applies the validated patch to the in-memory virtual_files. Nothing is
    written to disk here - persist_approved does that after human review.
    """
    repo_path = state["repo_path"]
    target = resolve_in_repo(repo_path, state["current_change"]["file"])
    virtual_files = dict(state.get("virtual_files") or {})
    base_files = dict(state.get("base_files") or {})

    # Remember what the edit was based on, so persist_approved can tell if the
    # user changed the file in the meantime.
    if target not in base_files:
        base_files[target] = read_disk_version(target)

    virtual_files[target] = apply_blocks(
        state["Propose_change"].blocks, target, repo_path, virtual_files
    )

    return {
        "apply_diff": ApplyResult(success=True),
        "virtual_files": virtual_files,
        "base_files": base_files,
        "changes_to_make": state.get("changes_to_make", [])[1:],
    }
