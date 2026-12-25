"""
Runs the repo's tests, with the pending edits overlaid, in a throwaway Docker container.

The container has no network and sees the repo through a read-only mount, so
neither the project's tests nor generated code can touch the user's machine.
When Docker isn't available the code is NOT run on the host: only a syntax
check is done, and the diff review says so.
"""

import io
import os
import re
import tarfile

import docker
import requests
from docker.errors import DockerException, ImageNotFound, NotFound

from State import AgentState, TestResult
from utils.repo import list_repo_files, to_relative

# Set SANDBOX_IMAGE to an image with your project's dependencies (and pytest) installed.
DEFAULT_IMAGE = "coding-assistant-sandbox:py3.11"
DOCKERFILE = b"FROM python:3.11-slim\nRUN pip install --no-cache-dir pytest\n"
TEST_TIMEOUT_SECONDS = int(os.getenv("SANDBOX_TIMEOUT_SECONDS", "60"))
MAX_FAILURE_CHARS = 8_000

_client = None
_containers: dict[str, str] = {}


class SandboxUnavailable(RuntimeError):
    pass


def _get_client():
    """Lazily connect to Docker so import doesn't fail when Docker isn't running."""
    global _client
    if _client is None:
        # The client timeout must outlast a silent test run.
        _client = docker.from_env(timeout=TEST_TIMEOUT_SECONDS + 240)
    return _client


def _ensure_image() -> str:
    custom = os.getenv("SANDBOX_IMAGE")
    if custom:
        return custom
    try:
        _get_client().images.get(DEFAULT_IMAGE)
    except ImageNotFound:
        print(f"Building sandbox image {DEFAULT_IMAGE} (first run only) ...")
        _get_client().images.build(fileobj=io.BytesIO(DOCKERFILE), tag=DEFAULT_IMAGE, rm=True)
    return DEFAULT_IMAGE


def _overlay_archive(repo_path: str, virtual_files: dict) -> bytes:
    """Tar of the pending edits, with names relative to the repo root."""
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as tar:
        for file_path, code in virtual_files.items():
            data = code.encode("utf-8")
            info = tarfile.TarInfo(name=to_relative(repo_path, file_path))
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    return stream.getvalue()


def run_in_sandbox(thread_id: str, repo_path: str, virtual_files: dict | None = None) -> dict:
    """Returns {"exit_code", "output"}. Raises SandboxUnavailable if Docker can't be used."""
    try:
        container = _get_client().containers.run(
            _ensure_image(),
            command="sleep infinity",
            detach=True,
            network_disabled=True,
            mem_limit="512m",
            nano_cpus=1_000_000_000,
            pids_limit=256,
            user="root",
            working_dir="/tmp",
            volumes={os.path.abspath(repo_path): {"bind": "/repo_ro", "mode": "ro"}},
        )
        _containers[thread_id] = container.id

        def setup(cmd: str):
            code, out = container.exec_run(["sh", "-c", cmd], user="root")
            if code != 0:
                raise SandboxUnavailable(f"Sandbox setup failed: {out.decode(errors='replace')[-500:]}")

        # Copy from the read-only mount, skipping heavy directories.
        setup(
            "mkdir -p /tmp/repo && find /repo_ro -mindepth 1 -maxdepth 1 "
            "! -name .git ! -name node_modules ! -name .venv ! -name venv ! -name env ! -name __pycache__ "
            "-exec cp -a {} /tmp/repo/ \\;"
        )
        if virtual_files:
            container.put_archive("/tmp/repo", _overlay_archive(repo_path, virtual_files))
        setup("chown -R nobody /tmp/repo")

        code, out = container.exec_run(
            ["timeout", "-k", "5", str(TEST_TIMEOUT_SECONDS),
             "python", "-m", "pytest", "-q", "-rfE", "--tb=short", "-p", "no:cacheprovider"],
            user="nobody",
            workdir="/tmp/repo",
            environment={
                "PYTHONPATH": "/tmp/repo:/tmp/repo/src",
                "PYTHONDONTWRITEBYTECODE": "1",
                "HOME": "/tmp",
            },
        )
        return {"exit_code": code, "output": out.decode(errors="replace")}
    except (DockerException, requests.RequestException) as e:
        raise SandboxUnavailable(str(e)) from e
    finally:
        cleanup_container(thread_id)


def cleanup_container(thread_id: str) -> None:
    container_id = _containers.pop(thread_id, None)
    if container_id:
        try:
            _get_client().containers.get(container_id).remove(force=True)
        except NotFound:
            pass
        except (DockerException, requests.RequestException) as e:
            print(f"Could not remove sandbox container {container_id[:12]}: {e}")


def check_syntax(repo_path: str, virtual_files: dict) -> str:
    """Compile (never run) the changed Python files. Returns the errors, or ''."""
    errors = []
    for path, code in virtual_files.items():
        if path.endswith(".py"):
            try:
                compile(code, to_relative(repo_path, path), "exec", dont_inherit=True)
            except (SyntaxError, ValueError) as e:
                errors.append(f"{to_relative(repo_path, path)}: {type(e).__name__}: {e}")
    return "\n".join(errors)


def _missing_dependencies(output: str, repo_files: list[str]) -> list[str]:
    """
    Third-party modules the sandbox lacks, if they explain EVERY failure in the
    pytest output. Returns [] when any failure has another cause.
    """
    failures = re.findall(r"^(?:FAILED|ERROR) ", output, re.M)
    missing = [m.split(".")[0] for m in
               re.findall(r"^E\s+ModuleNotFoundError: No module named '([\w.]+)'", output, re.M)]
    local = {part.removesuffix(".py") for f in repo_files for part in f.split("/")}
    if not failures or len(missing) < len(failures) or local.intersection(missing):
        return []
    return sorted(set(missing))


def interpret(result: dict, repo_files: list[str]) -> TestResult:
    """Turn a sandbox run into a TestResult. Only a real test pass gets outcome 'passed'."""
    code, output = result["exit_code"], result["output"]
    if code == 0:
        return TestResult(True, "passed", note="✅ Tests passed.")
    if code == 5:
        return TestResult(True, "no_tests", note="⚠️ No Python tests were found, so these changes are untested.")
    if code in (124, 137):
        return TestResult(False, "timeout", f"The tests timed out or ran out of memory.\n{output[-MAX_FAILURE_CHARS:]}")
    if code in (3, 4):  # pytest itself couldn't start, e.g. its config needs a missing plugin
        return TestResult(True, "inconclusive", note=f"⚠️ pytest could not run in the sandbox, so these changes are untested:\n{output[-600:]}")
    missing = _missing_dependencies(output, repo_files)
    if missing:
        return TestResult(True, "inconclusive", note=(
            f"⚠️ Some tests could not run: the sandbox doesn't have {', '.join(missing)}. "
            "Set SANDBOX_IMAGE to an image with your dependencies."
        ))
    return TestResult(False, "failed", output[-MAX_FAILURE_CHARS:])


def test_node(state: AgentState) -> dict:
    """
    test_result.passed means "good enough to show the user": it is also True when
    tests could not run. test_result.note says what was really checked.
    """
    repo_path = state["repo_path"]
    virtual_files = state.get("virtual_files") or {}

    syntax_errors = check_syntax(repo_path, virtual_files)
    if syntax_errors:
        test_result = TestResult(False, "failed", syntax_errors)
    else:
        try:
            result = run_in_sandbox(state["thread_id"], repo_path, virtual_files)
            files = list_repo_files(repo_path) + [to_relative(repo_path, p) for p in virtual_files]
            test_result = interpret(result, files)
        except SandboxUnavailable as e:
            print(f"Sandbox unavailable: {e}")
            test_result = TestResult(True, "skipped", note=(
                "⚠️ Tests were NOT run because the Docker sandbox is unavailable. "
                "Only Python syntax was checked."
            ))

    update = {"test_result": test_result, "iteration": state.get("iteration", 0) + 1}
    if not test_result.passed:
        update["Prev_Failed_Diagnose"] = [(
            "assistant",
            f"Diagnosis: {state.get('Diagnose')}\nThe resulting change failed:\n{test_result.failure_text}",
        )]
    return update
