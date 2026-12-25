from typing import TypedDict, List, Annotated , Optional
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from dataclasses import dataclass, field



@dataclass
class ValidationResult:
    valid: bool
    reason: str = ""              # why it failed, if it did
    cleaned_diff: str = ""         # diff text with markdown fences stripped, ready to apply
    touched_files: list[str] = field(default_factory=list)

@dataclass
class TestResult:
    passed:bool
    outcome: str = "" # "passed" | "no_tests" | "inconclusive" | "skipped" | "failed" | "timeout"
    failure_text: str = ""
    note: str = ""  # what was actually checked, shown to the user in the diff review


@dataclass
class ApplyResult:
    success: bool
    error_message: str = ""

class AgentState(TypedDict):
    # --- Shared fields (both workflows) ---
    repo_path: str

    messages: Annotated[List[BaseMessage],add_messages]

    Propose_change: Optional[str]

    validation_result: Optional[ValidationResult]

    apply_diff : Optional[ApplyResult]

    thread_id: Optional[str]
    file_path: Optional[str] # The script to run in the sandbox for testing
    repo_files: Optional[List[str]]
    test_result: Optional[TestResult]
    virtual_files: Optional[dict] # tracks modified file content without writing to disk
    base_files: Optional[dict] # on-disk content each virtual file was based on (None = new file)

    plan_approval_status: Optional[str] # "approved", "rejected", "edit"
    plan_feedback: Optional[str]
    plan_review_skipped: Optional[bool]

    approved: Optional[bool]

    status: Optional[str]  # "done" | "rejected" | "escalated" | "failed" | "no_changes"

    iteration: int
    max_iterations: int

    Prev_Failed_Diagnose : Annotated[List[BaseMessage],add_messages]

    # --- Fixing_issue workflow fields ---
    message: Optional[str]
    Diagnose: Optional[str]
    repo_contents: Optional[str]  # cached repo text to avoid re-reading on retries

    # --- Changes workflow fields ---
    prompt: Optional[str]           # user's natural-language change request
    Analysis: Optional[str]         # analyze node's understanding of what to change
    file_summaries: Optional[dict]
    project_analysis: Optional[str]

    # --- Assistant Workflow specific tracking fields ---
    changes_to_make: list[dict]
    current_change: Optional[dict]

    # Structured per-file accept/decline decision from diff_review_hitl
    # Shape: {"accepted_files": [...], "declined_files": [...]}
    diff_review_decision: Optional[dict]
