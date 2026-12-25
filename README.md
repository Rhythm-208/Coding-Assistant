# Coding-Assistant

An AI coding assistant built on [LangGraph](https://github.com/langchain-ai/langgraph) that diagnoses issues in a codebase, plans a set of file changes, writes patches, validates and tests them in an isolated Docker sandbox, and asks for human approval before anything is written back to disk. It's exposed over a FastAPI chat endpoint intended for an editor integration (e.g. a VS Code extension).

## Repository Structure

- `APP/`: The core Python backend. Contains the FastAPI server, the conversational agent (`APP/Agent2.py`), the LangGraph state machines (`APP/Assistant.py` and `APP/nodes/`), and the sandbox environment handlers.
- `FrontEnd/`: The VS Code extension (TypeScript/Node.js). Provides a graphical chat UI integrated right into the editor to communicate with the `APP/` backend, display proposed plans, show inline diffs, and handle human-in-the-loop (HITL) approvals seamlessly.

## How it works (Backend)

There are two layers:

1. **Chat agent** (`Agent2.py`) — a conversational agent that talks to the user and holds the conversation thread. It answers questions about the code itself with read-only tools (`list_files`, `search_code`, `read_file`), and delegates any code change to the workflow below through `run_assistant`.
2. **Assistant workflow** (`Assistant.py`) — a `StateGraph` that does the real work: diagnosing the problem, proposing a plan, generating diffs, validating and applying them, running the result in a sandboxed container, and pausing for human-in-the-loop (HITL) review at key checkpoints.

The chat agent and the workflow communicate through LangGraph's `interrupt()` / `Command(resume=...)` mechanism, so a long-running workflow can pause mid-graph, surface a question to the user in chat, and resume exactly where it left off once they reply.

### Workflow graph (`Assistant.py`)

```
initialize_workspace
        │
        ▼
     Diagnose ◄────────────────────────┐
        │ (nothing to change → END)    │
        ▼                              │
   plan_review  (HITL: approve/reject/edit)
        │
        ▼
  propose_patch ◄───┐
        │           │
        ▼           │
  validate_diff ────┘ (invalid → propose_patch, or → escalate)
        │
        ▼
   apply_diff ──► (more files? → propose_patch)
        │ (no more files)
        ▼
   test_node  (runs in a Docker sandbox) ──(fail, retries left)──► Diagnose
        │
        ▼ (pass)
 diff_review_hitl (HITL: per-file accept/decline)
        │
        ▼
 persist_approved (writes changes to disk)
        │
        ▼
       END
```

- **`initialize_workspace`** — checks `repo_path` and lists its files (honouring `.gitignore`).
- **`Diagnose`** — gets the file tree plus file contents (up to 200k characters, files most relevant to the request first) and returns a diagnosis and a structured plan: a list of `{file, instruction, action}`. Entries outside the repo, existing test files and secret files such as `.env` are dropped, and the contents of secret files are never sent to the model.
- **`plan_review`** — **pauses the graph** (`interrupt`) and shows the plan. The user can approve, cancel, or send feedback, which goes back into `Diagnose`. The revised plan then runs without a second plan review; the diff review still applies.
- **`propose_patch`** — takes one planned file at a time. New files are written in full, existing files are edited with search/replace blocks.
- **`validate_diff`** — dry-runs the patch. A search block that is missing or ambiguous sends the graph back to `propose_patch` with the reason.
- **`apply_diff`** — applies the patch to the in-memory `virtual_files`, then moves on to the next file.
- **`test_node`** — checks the syntax of changed Python files, then runs `pytest` on the repo plus `virtual_files` in a throwaway Docker container with no network. Failures are fed back to `Diagnose`. If tests can't run (no Docker, no tests, missing dependencies) the change still goes to review, with a warning that says so.
- **`diff_review_hitl`** — **pauses the graph** for a per-file accept/decline.
- **`persist_approved`** — writes the accepted files, keeping their line endings. A file you changed on disk during the review is left alone and reported.
- **`escalate`** — reached after too many failed iterations (`MAX_ITERATIONS`); ends the run without writing anything.

### Chat layer (`Agent2.py`)

- Exposes `POST /sessions` with `{ message, thread_id, repo_path }`, returning `{ response, interrupt }`. `response` is always readable on its own; `interrupt` holds the structured plan or diff while a review is pending, for rich UIs. `GET /health` reports whether the server is up.
- `INTERRUPT_HANDLERS` maps each interrupt `type` (`plan_review`, `diff_review`, plus a generic fallback) to a pair of functions: one turns the payload into a chat message, the other turns the user's reply into the payload the paused node expects. A reply to a diff review that isn't clearly a decision writes nothing and asks again.
- When a workflow is paused, the next chat message resumes it directly instead of going through the LLM. If a step crashes (e.g. a rate limit), reply `retry` to continue from that step or `n` to cancel.
- The server can write to your files, so it listens on `127.0.0.1` only and sends no CORS headers.
- Sessions live in memory and are lost when the server restarts.

## Repo layout

| File | Purpose |
|---|---|
| `Agent2.py` | Current FastAPI chat server + HITL interrupt registry (main entry point). |
| `Assistant.py` | The compiled LangGraph workflow used by `Agent2.py`. |
| `State.py` | `AgentState` (TypedDict) and the `ValidationResult` / `TestResult` / `ApplyResult` dataclasses shared across nodes. |
| `llm.py` | Central LLM factory — rate-limited Gemini / OpenAI / local (Ollama-compatible) models, plus the pre-built ReAct agents used by each node. |
| `nodes/` | One module per graph node. `Patch_matching.py` holds the search/replace logic. (`HITL`, `Plan` and `Routing_changes` are only used by the older workflows.) |
| `utils/repo.py` | Path safety, file listing, and what the model gets to see. |
| `utils/file_persist.py` | Writing files and building diffs. |
| `tools.py` | Tools for the older `Agent.py`. |
| `../tests/` | Test suite. The LLM and Docker are faked, so it needs neither keys nor Docker. |
| `Agent.py` | Earlier, simpler chat-agent prototype (single tool, no interrupt registry). Superseded by `Agent2.py`. |
| `Fixing_issue.py` | Earlier standalone version of the workflow graph (no plan review, references a `nodes.commit` module not present in this repo). Superseded by `Assistant.py`. |

## Requirements

Python dependencies are listed in `requirements.txt` (install with `pip install -r requirements.txt`). Notable ones:

- `langchain-google-genai` — if using Gemini models
- `langchain-openai` — if using OpenAI or an OpenAI-compatible local endpoint

You'll also need:
- **Docker** running locally to test changes. The first run builds a small image (`python:3.11-slim` + pytest). Without Docker the assistant still works, but changes are only syntax-checked.
- A `.env` file at the repository root:

| Variable | Purpose |
|---|---|
| `GOOGLE_API_KEY` | Required for the default Gemini model. |
| `CODING_MODEL` | Model to use instead of the default. It must support tool calling and structured output. |
| `LOCAL_LLM_ENDPOINT` | OpenAI-compatible endpoint for non-Gemini, non-GPT model names. Default `http://localhost:11434/v1` (Ollama). |
| `LANGSMITH_API_KEY` | Optional. Enables LangSmith tracing, which sends prompts, including your code, to LangSmith. |
| `SANDBOX_IMAGE` | Optional. Docker image with pytest and your project's dependencies. |
| `SANDBOX_TIMEOUT_SECONDS` | Optional. Test time limit, default 60. |

Small local models (7–8B) can produce patches, but are unreliable at the tool calling the chat layer needs.

## Running the Backend (APP)

On Windows, the easiest way is the start script. It creates/repairs `.venv`, installs dependencies when `requirements.txt` changes, warns if Docker isn't running, and serves on `http://127.0.0.1:8000`:

```powershell
powershell -ExecutionPolicy Bypass -File .\start_backend.ps1
```

Or manually:

```bash
pip install -r requirements.txt
python APP/Agent2.py              # serves on http://127.0.0.1:8000
```

Then send chat turns to it:

```bash
curl -X POST http://localhost:8000/sessions \
  -H "Content-Type: application/json" \
  -d '{"message": "Fix the auth bypass bug", "thread_id": "demo", "repo_path": "/path/to/your/repo"}'
```

The response will either be a normal chat reply, or — once the workflow kicks in — a plan for you to approve/reject/edit, followed later by a diff to approve before anything is written to your repo.

## Running the Frontend (VS Code Extension)

1. Open the `FrontEnd/Assistant2/vscode-agent-chat/` folder in VS Code.
2. Run `npm install` to install extension dependencies.
3. Press `F5` to open a new Extension Development Host window.
4. Open the AI Coding Assistant panel in the activity bar.

To install it permanently, run `npx @vscode/vsce package` in that folder, then `code --install-extension ai-coding-assistant-chat-0.2.0.vsix`.

Plans have Approve / Cancel buttons. Diffs can be accepted or declined per file, and **Open in editor** shows a change in VS Code's own diff view. If the backend runs elsewhere, set `aiCodingAssistant.serverUrl`.

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

## Notes

- Existing test files are never modified; new ones can be created.
- Every workflow run gets its own `thread_id`, separate from the chat session's `thread_id`, so the underlying LangGraph checkpointer can track multiple in-flight workflows without cross-talk.
- `MAX_ITERATIONS` (4, in `Agent2.py`) bounds the Diagnose → patch → test retry loop before the run escalates instead of looping forever.

## Future Improvements

- **Parallel patch generation** — `propose_patch` currently processes planned files sequentially. Files that are independent of each other could be patched in parallel (e.g. via `asyncio.gather`) to cut wall-clock time on multi-file fixes.
- **Plan diffing on re-plan** — when the user rejects a plan and provides feedback, the new plan is shown in full. Highlighting what *changed* between the previous plan and the revised one (added/removed/modified steps) would help the user quickly verify their feedback was incorporated.
- **Languages other than Python** — the sandbox only runs `pytest`; changes in other languages reach the review untested.
- **Persistent sessions** — swap the in-memory checkpointers for SQLite so a restart doesn't lose a pending review.
