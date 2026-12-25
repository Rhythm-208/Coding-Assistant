from pathlib import Path
from typing import List, Literal

from pydantic import BaseModel, Field

from State import AgentState
from llm import gemini_llm
from utils.repo import build_repo_context, is_secret_file, is_test_file, resolve_in_repo, to_relative


class FileChange(BaseModel):
    file: str = Field(description="Path of the file to change or create, relative to the repository root")
    instruction: str = Field(description="Specific instruction for what to change or create in the file")
    action: Literal["edit", "create"] = Field(default="edit", description="'create' for a brand-new file that does not exist yet, 'edit' to modify an existing file")


class DiagnoseAndPlan(BaseModel):
    diagnosis: str = Field(description="What is wrong, in which files, and what needs to be changed.")
    changes_to_make: List[FileChange] = Field(description="Files to change, in dependency order. Empty if nothing needs to change.")


def format_failures(state: AgentState) -> str:
    """The latest failed attempts, so the model doesn't repeat them."""
    failures = state.get("Prev_Failed_Diagnose") or []
    if not failures:
        return ""
    text = "\n".join(f"- {getattr(m, 'content', m)}" for m in failures[-4:])
    return f"\nPREVIOUS FAILED ATTEMPTS (do NOT repeat these mistakes):\n{text}\n"


def _invoke_structured(prompt: str) -> DiagnoseAndPlan | None:
    return gemini_llm.with_structured_output(DiagnoseAndPlan).invoke(prompt)


def _normalise_changes(changes: list[FileChange], repo_path: str) -> tuple[list[dict], list[str]]:
    """Resolve paths and drop entries the workflow would refuse to apply anyway."""
    kept, notes = [], []
    for change in changes:
        try:
            full = resolve_in_repo(repo_path, change.file)
        except ValueError as e:
            notes.append(f"Skipped: {e}")
            continue
        rel = to_relative(repo_path, full)
        exists = Path(full).exists()
        if exists and is_test_file(rel):
            notes.append(f"Skipped {rel}: existing test files are never modified.")
        elif is_secret_file(rel):
            notes.append(f"Skipped {rel}: files that may hold secrets are never modified.")
        else:
            kept.append({
                "file": full,
                "display_path": rel,
                "instruction": change.instruction,
                "action": "edit" if exists else "create",
            })
    return kept, notes


def Diagnose(state: AgentState) -> dict:
    repo_path = state["repo_path"]
    request = state.get("message") or state.get("prompt") or ""
    virtual_files = state.get("virtual_files") or {}

    extra = ""
    if virtual_files:
        extra = (
            "\nA previous attempt is already applied to the files shown below, but it failed. "
            "Plan only the further changes needed on top of it.\n"
        )
    elif state.get("plan_feedback"):
        old_plan = "\n".join(
            f"- {c.get('display_path', c['file'])}: {c['instruction']}"
            for c in state.get("changes_to_make") or []
        )
        extra = (
            f"\nPREVIOUS PLAN FEEDBACK:\nThe user reviewed this plan:\n{old_plan}\n"
            f"and asked for this change to it: {state['plan_feedback']}\n"
        )

    prompt = f"""You are a senior software developer. There is the following issue/request:
{request}
{extra}{format_failures(state)}
{build_repo_context(repo_path, request, virtual_files)}

Based on the files above:
1. Diagnose what is wrong, in which files, and what needs to be changed.
2. List the files that need to be changed, with a specific, self-contained instruction for each one.
   Only change what the request needs.

Set action to "create" for a file that does not exist yet, otherwise "edit".
Never plan a change to an existing test file. If the change deserves a test, you may create a new
test file, in the style of the existing tests.
If your diagnosis says some code is wrong or missing, the file to fix MUST be in the list.
Return an empty list only when the request is already satisfied or too unclear to act on, and say
which in the diagnosis.
"""
    response = _invoke_structured(prompt)
    if response is None:
        changes, diagnosis = [], "The model did not return a usable plan. Please try again."
    else:
        changes, notes = _normalise_changes(response.changes_to_make, repo_path)
        diagnosis = "\n".join([response.diagnosis, *notes])

    return {"Diagnose": diagnosis, "changes_to_make": changes}


def route_after_diagnosis(state: AgentState) -> str:
    if state.get("changes_to_make"):
        return "plan_review"
    return "escalate" if state.get("iteration", 0) > 0 else "no_changes"


def no_changes(state: AgentState) -> dict:
    return {
        "status": "no_changes",
        "messages": [("assistant", f"I have no changes to propose.\n\n{state.get('Diagnose')}")],
    }
