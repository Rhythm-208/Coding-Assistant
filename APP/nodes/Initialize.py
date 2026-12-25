import os
import uuid

from State import AgentState
from utils.repo import list_repo_files


def initialize_workspace(state: AgentState):
    """Checks the repo path, lists its files and creates an id for the sandbox container."""
    repo_path = state.get("repo_path", "")
    if not repo_path or not os.path.isdir(repo_path):
        raise ValueError(f"Repository folder not found: {repo_path!r}")

    repo_path = os.path.realpath(repo_path)
    return {
        "repo_path": repo_path,
        "thread_id": str(uuid.uuid4()),
        "repo_files": list_repo_files(repo_path),
    }
