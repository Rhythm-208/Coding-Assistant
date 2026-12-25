from pathlib import Path

from langsmith import traceable

from State import AgentState
from llm import propose_rewrite_llm
from nodes.Diagnose import format_failures
from nodes.Patch_schema import ProposedPatch
from utils.repo import read_source, to_relative

SYSTEM_PROMPT = """You are a senior engineer proposing a code fix.

Respond ONLY through the structured output schema you've been given - do
not write any prose, explanation, or markdown fences, the schema is your
entire response.

For EDITING an existing file:
- `search` must be the EXACT existing code, copied verbatim (including
  whitespace and indentation) from the file content you were shown.
- Keep `search` as SHORT as possible while still being unique in the
  file - a few lines, not an entire function, unless the whole function
  is actually changing.
- `replace` is the new code that should take its place.
- Blocks are applied in order, each one on the result of the previous.

For CREATING a brand new file:
- Return one block. Leave `search` empty.
- Put the complete file content in `replace`.

Rules:
- Only produce blocks for the file named in CURRENT TASK.
- If prior failed attempts are shown, do not repeat the same change -
  address why it failed.
"""


def _invoke_structured(user_prompt: str) -> ProposedPatch | None:
    return propose_rewrite_llm.with_structured_output(ProposedPatch).invoke([
        ("system", SYSTEM_PROMPT),
        ("user", user_prompt),
    ])


@traceable(name="propose_patch")
def propose_patch(state: AgentState) -> dict:
    """Writes the patch for the first remaining file in changes_to_make."""
    current = state["changes_to_make"][0]
    repo_path = state["repo_path"]
    virtual_files = state.get("virtual_files") or {}
    target = current["file"]
    rel = to_relative(repo_path, target)

    content = virtual_files.get(target)
    if content is None and Path(target).exists():
        content = read_source(target)

    # Go by what actually exists rather than the planner's "action".
    if content is None or not content.strip():
        task, file_section = f"Create the file: {rel}", ""
    else:
        task, file_section = f"Modify the file: {rel}", f"\nCURRENT FILE CONTENTS of {rel}:\n{content}"

    # Other files already patched in this run, so imports and signatures line up.
    done = "\n\n".join(
        f"===== {to_relative(repo_path, p)} =====\n{c}" for p, c in virtual_files.items() if p != target
    )
    done_section = f"\nALREADY CHANGED IN THIS RUN (for reference only):\n{done}\n" if done else ""

    patch = _invoke_structured(f"""REQUEST: {state.get('message') or state.get('prompt') or ''}
DIAGNOSIS: {state.get('Diagnose')}

CURRENT TASK: {task}
INSTRUCTION: {current.get('instruction', '')}
{format_failures(state)}{done_section}{file_section}""")
    return {"Propose_change": patch, "current_change": current}
