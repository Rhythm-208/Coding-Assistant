from langgraph.types import interrupt

from State import AgentState
from utils.file_persist import build_diff_payload


def diff_review_hitl(state: AgentState) -> dict:
    """
    Human-in-the-loop node that fires after the sandbox step.

    Interrupt payload:
        {"type": "diff_review", "files": [see build_diff_payload], "message": str}

    Resume payload:
        {"accepted_files": ["path/a.py", ...], "declined_files": ["path/b.py", ...]}
    """
    files = build_diff_payload(state.get("virtual_files") or {}, state["repo_path"])
    if not files:
        # Nothing actually changed - skip review and proceed
        return {"diff_review_decision": {"accepted_files": [], "declined_files": []}}

    test_result = state.get("test_result")
    note = test_result.note if test_result else ""
    decision = interrupt({
        "type": "diff_review",
        "files": files,
        "message": f"{note}\n\nI've prepared changes to {len(files)} file(s). Nothing is written until you accept.".strip(),
    })
    return {"diff_review_decision": {
        "accepted_files": decision.get("accepted_files", []),
        "declined_files": decision.get("declined_files", []),
    }}
