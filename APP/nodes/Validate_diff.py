"""
Dry-runs the proposed patch. Uses the same apply_blocks() as apply_diff, so a
patch that validates is guaranteed to be appliable.
"""

from langsmith import traceable

from State import AgentState, ValidationResult
from nodes.Patch_matching import apply_blocks


@traceable(name="validate_diff")
def validate_diff(state: AgentState) -> dict:
    patch = state.get("Propose_change")
    target = (state.get("current_change") or {}).get("file", "")

    try:
        if not patch or not patch.blocks:
            raise ValueError("No edit blocks were proposed.")
        apply_blocks(patch.blocks, target, state["repo_path"], state.get("virtual_files") or {})
    except ValueError as e:  # PatchError is a ValueError
        return {
            "validation_result": ValidationResult(valid=False, reason=str(e)),
            "iteration": state.get("iteration", 0) + 1,
            "Prev_Failed_Diagnose": [("assistant", f"The patch could not be applied: {e}")],
        }

    return {"validation_result": ValidationResult(valid=True, touched_files=[target])}


def route_after_validation(state: AgentState) -> str:
    vr = state.get("validation_result")
    if vr and vr.valid:
        return "apply_diff"
    if state.get("iteration", 0) >= state.get("max_iterations", 5):
        return "escalate"
    return "propose_patch"
