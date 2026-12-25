# Coding-Assistant

An AI coding assistant that lives in your VS Code sidebar. Ask it about your code, or describe a bug or feature. It plans the change, writes it, tests it in a Docker sandbox and shows you the diff. **Nothing is written to your files until you accept it.**

Built with [LangGraph](https://github.com/langchain-ai/langgraph), FastAPI and a TypeScript VS Code extension. Uses Gemini by default, and can use OpenAI or local models.

## What a session looks like

1. **You ask:** "10% off 200 gives 190, fix it."
2. **It plans.** You see the diagnosis and the files it wants to change, then approve, cancel, or say what to do differently.
3. **It writes and tests the change** on a copy of your repo. If the tests fail, it reads the errors and tries again, up to 4 failed attempts.
4. **You review the diff** and accept or decline each file.
5. **Accepted files are written to disk.**

Questions such as "what does `checkout` do?" are answered directly, without this process.

## Quick start (Windows)

You need [Python 3.11+](https://www.python.org/downloads/), [VS Code](https://code.visualstudio.com/), [Node.js](https://nodejs.org/), and [Docker Desktop](https://www.docker.com/products/docker-desktop/) for running tests. Without Docker the assistant still works, but it only checks Python syntax.

**1. Add your API key.** Create a file called `.env` in the root of this repo, with a key from [Google AI Studio](https://aistudio.google.com/apikey):

```
GOOGLE_API_KEY=your-key-here
```

**2. Start the backend** from the repo root. The script creates `.venv`, installs the dependencies and serves on `http://127.0.0.1:8000`:

```powershell
powershell -ExecutionPolicy Bypass -File .\start_backend.ps1
```

**3. Build and install the extension** in a second terminal:

```powershell
cd FrontEnd\Assistant2\vscode-agent-chat
npm install
npx @vscode/vsce package --skip-license
code --install-extension ai-coding-assistant-chat-0.2.0.vsix
```

**4. Use it.** Open the project you want to work on in VS Code, click the AI Coding Assistant icon in the activity bar, and send a message.

The first test run takes longer because it builds the sandbox image.

<details>
<summary>macOS / Linux</summary>

Run the backend manually. Step 3 is the same.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python APP/Agent2.py
```

</details>

## Configuration

Settings go in `.env`. Restart the backend after changing them.

| Variable | Purpose |
|---|---|
| `GOOGLE_API_KEY` | Gemini API key. Needed for the default model. |
| `CODING_MODEL` | Use a different model. It must support tool calling and structured output. |
| `OPENAI_API_KEY` | Needed if `CODING_MODEL` starts with `gpt`. |
| `LOCAL_LLM_ENDPOINT` | OpenAI-compatible server for any other model name. Default: `http://localhost:11434/v1` (Ollama). |
| `LOCAL_LLM_API_KEY` | Key for that server, if it needs one. |
| `SANDBOX_IMAGE` | Docker image to run tests in. See [Testing projects with dependencies](#testing-projects-with-dependencies). |
| `SANDBOX_TIMEOUT_SECONDS` | Time limit for a test run. Default: `60`. |
| `LANGSMITH_API_KEY` | Turns on [LangSmith](https://smith.langchain.com/) tracing. This sends your prompts, including your code, to LangSmith. |

To use a local Ollama model, set for example `CODING_MODEL=qwen2.5-coder:7b`. In our tests, models of this size could write patches but were unreliable in the chat, which depends on tool calling.

In VS Code, `aiCodingAssistant.serverUrl` sets the backend address.

### Testing projects with dependencies

The default sandbox has only Python 3.11 and pytest, and no network access. If your tests import other packages, build an image that includes them:

```dockerfile
FROM python:3.11-slim
COPY requirements.txt .
RUN pip install pytest -r requirements.txt
```

```bash
docker build -t my-project-sandbox .
```

Then set `SANDBOX_IMAGE=my-project-sandbox`.

## Reviewing changes

In the extension, use the buttons. **Open in editor** shows a change in VS Code's own diff view. You can also type a reply:

| When it shows you | Reply | Result |
|---|---|---|
| A plan | `y` | Go ahead |
| | `n` | Cancel |
| | anything else | Revises the plan, then goes ahead without asking about the plan again |
| A diff | `all` / `none` | Accept or decline everything |
| | `app.py, utils/db.py` | Accept only these files |
| An error during a run | `retry` / `n` | Continue from the failed step, or cancel |

An unclear reply to a diff writes nothing, and it asks again.

The diff review also says what was tested:

- ✅ **Tests passed:** pytest ran on the changed code and passed.
- ⚠️ **Anything else:** the change is untested or only partly tested, for example because there are no tests, Docker isn't running or a package is missing. The message gives the reason.

## Safety

- **You approve every write.** Changes stay in memory until you accept them.
- **Your own edits are kept.** If you change a file on disk during the review, that file is skipped and reported.
- **Edits stay inside the open project**, and existing test files are never changed, so it can't make a test pass by editing it. It can add new test files.
- **Secret files are not read or edited.** This covers common names such as `.env`, `*.pem`, `*.key` and `credentials.json`. Secrets written in other files are not detected.
- **Tests run in a throwaway container** with no network and a read-only view of your repo. The code is never run directly on your machine.
- **The backend only listens on your own machine.** It has no login, so don't expose it to a network.

Your code is sent to the model provider you choose. With a local model and no LangSmith key, it stays on your machine.

## How it works

```mermaid
flowchart TD
    UI[VS Code extension] <-->|POST /sessions| Chat[Chat agent]
    Chat -->|questions| Read[Read-only tools]
    Chat -->|code changes| Init[initialize_workspace]
    Init --> Diagnose
    Diagnose -->|nothing to change| NoChanges[no_changes]
    Diagnose --> Plan{{plan_review: you decide}}
    Plan -->|feedback| Diagnose
    Plan -->|approved| Propose[propose_patch]
    Propose --> Validate[validate_diff]
    Validate -->|doesn't apply| Propose
    Validate --> Apply[apply_diff]
    Apply -->|more files| Propose
    Apply --> Test[test_node: Docker sandbox]
    Test -->|failed| Diagnose
    Test --> Review{{diff_review_hitl: you decide}}
    Review --> Persist[persist_approved: write files]
    Validate -->|too many failures| Escalate[escalate: stop, write nothing]
    Test -->|too many failures| Escalate
```

There are two layers:

- **Chat agent** (`APP/Agent2.py`): holds the conversation and answers questions using `list_files`, `search_code` and `read_file`. It passes code changes to the workflow through a fourth tool, `run_assistant`.
- **Workflow** (`APP/Assistant.py`): a LangGraph graph that makes the change. It pauses with `interrupt()` when it needs you, and your next message resumes it with `Command(resume=...)`.

| Step | What it does |
|---|---|
| `initialize_workspace` | Checks the project folder and lists its files, respecting `.gitignore`. |
| `Diagnose` | Reads the file list and up to 200,000 characters of code, most relevant files first. Returns a diagnosis and a plan. |
| `plan_review` | Pauses for your decision on the plan. Skipped for revised plans and for retries after a failed test. |
| `propose_patch` | Writes the change for one file: search/replace edits for existing files, full content for new ones. |
| `validate_diff` | Checks that each edit matches exactly one place in the file. If not, `propose_patch` tries again with the reason. |
| `apply_diff` | Applies the edit in memory, then moves on to the next file. |
| `test_node` | Checks the syntax of changed Python files, then runs pytest in Docker. Failures go back to `Diagnose`. |
| `diff_review_hitl` | Pauses for your decision on each file. |
| `persist_approved` | Writes the accepted files, keeping their line endings. |
| `escalate` | Stops after 4 failed attempts (`MAX_ITERATIONS`) and explains the last failure. |

## API

The extension uses one endpoint, which you can also call yourself:

```bash
curl -X POST http://127.0.0.1:8000/sessions \
  -H "Content-Type: application/json" \
  -d '{"message": "Fix the discount bug", "thread_id": "demo", "repo_path": "/path/to/your/repo"}'
```

| Field | Meaning |
|---|---|
| `message` | Your message, or your reply to a plan or diff |
| `thread_id` | Any ID for the conversation. Reuse it to continue. |
| `repo_path` | Absolute path of the project |

The reply is `{"response": "...", "interrupt": null}`. While it waits for a review, `interrupt` contains the plan or diff as structured data, and `response` contains the same thing as text. `GET /health` tells you whether the server is running.

## Project structure

```
APP/
  Agent2.py              Chat server; start here
  Assistant.py           The workflow graph
  State.py               Data passed between workflow steps
  llm.py                 Model setup
  nodes/                 The workflow steps
  utils/repo.py          Path checks, file listing, what the model may see
  utils/file_persist.py  Diffs and writing files
FrontEnd/Assistant2/vscode-agent-chat/
  src/                   Extension code
  media/                 Chat panel UI
tests/                   Automated tests
start_backend.ps1        Sets up and starts the backend
```

`Agent.py`, `Fixing_issue.py`, `tools.py`, and `HITL.py`, `Plan.py` and `Routing_changes.py` in `nodes/` belong to earlier versions. The current app doesn't use them.

## Development

Run the tests from the repo root, inside the virtual environment. They use a fake model and a fake sandbox, so they need no API key or Docker:

```bash
pip install -r requirements-dev.txt
pytest
```

After changing the extension, run `npm run compile` in its folder. To try it without installing it, run this from the repo root with an absolute path:

```bash
code --extensionDevelopmentPath=/absolute/path/to/FrontEnd/Assistant2/vscode-agent-chat
```

To add another point where the workflow asks the user something, call `interrupt({"type": "your_type", ...})` in a node and register the type in `INTERRUPT_HANDLERS` in `Agent2.py`.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Could not reach the agent server" | Start the backend with `start_backend.ps1`. |
| `API key not valid` (401) | Replace `GOOGLE_API_KEY` in `.env`, then restart the backend. |
| "Tests were NOT run" | Start Docker Desktop. |
| "The sandbox doesn't have …" | [Use an image with your dependencies](#testing-projects-with-dependencies). |
| "No workspace folder is open" | Open a project folder in VS Code. |
| The chat replies with raw JSON such as `{"name": "search_code", ...}` | The model is poor at tool calling. Use a more capable one. |

## Limitations

- Only Python projects are tested, using pytest. Changes in other languages reach the review untested.
- Conversations and pending reviews are kept in memory, so restarting the backend loses them.
- Files are patched one at a time, so large changes can take several minutes.
- Only UTF-8 text files can be edited.
