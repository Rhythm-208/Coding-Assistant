"""End-to-end runs through the HTTP API. Only the LLM and Docker are faked."""

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

import Agent2
import nodes.Diagnose as diagnose
import nodes.Propose_rewrite as rewrite
import nodes.test as sandbox
from nodes.Diagnose import DiagnoseAndPlan, FileChange
from nodes.Patch_schema import ProposedPatch, SearchReplaceBlock as Block

GOOD = Block(file_path="app.py", search="def a():\n    return 1", replace="def a():\n    return 2")
BAD_SYNTAX = Block(file_path="app.py", search="def a():", replace="def a(:")
FIXED_SYNTAX = Block(file_path="app.py", search="def a(:\n    return 1", replace="def a():\n    return 2")


def plan(*files):
    return DiagnoseAndPlan(diagnosis="a() is wrong", changes_to_make=[
        FileChange(file=f, instruction=f"fix {f}") for f in files])


class Harness:
    def __init__(self, repo, monkeypatch):
        self.repo, self.prompts, self.sandbox_runs = repo, [], []
        self.plans, self.patches, self.results = [], [], []
        self.client = TestClient(Agent2.app, base_url="http://127.0.0.1")
        self.thread = repo.parent.name

        def next_from(queue):
            def call(prompt):
                self.prompts.append(prompt)
                item = queue.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item
            return call

        def run(thread_id, repo_path, virtual_files=None):
            self.sandbox_runs.append(dict(virtual_files))
            item = self.results.pop(0) if self.results else {"exit_code": 0, "output": ""}
            if isinstance(item, Exception):
                raise item
            return item

        class ChatModel:
            """Calls run_assistant with whatever the user says."""
            def invoke(_, inputs, config):
                text = agent_tools["run_assistant"].invoke({"instruction": inputs["messages"][0][1]})
                return {"messages": [AIMessage(text)]}

        agent_tools = {}

        def fake_create_agent(model, tools, **_):
            agent_tools.update({t.name: t for t in tools})
            return ChatModel()

        self.tools = agent_tools
        monkeypatch.setattr(diagnose, "_invoke_structured", next_from(self.plans))
        monkeypatch.setattr(rewrite, "_invoke_structured", next_from(self.patches))
        monkeypatch.setattr(sandbox, "run_in_sandbox", run)
        monkeypatch.setattr(Agent2, "create_agent", fake_create_agent)

    def say(self, message, status=200):
        r = self.client.post("/sessions", json={
            "message": message, "thread_id": self.thread, "repo_path": str(self.repo)})
        assert r.status_code == status, r.text
        return r.json()

    def app(self):
        return (self.repo / "app.py").read_bytes()


@pytest.fixture
def h(repo, monkeypatch):
    return Harness(repo, monkeypatch)


ORIGINAL = b"def a():\r\n    return 1\r\n\r\ndef b():\r\n    return 1\r\n"
FIXED = b"def a():\r\n    return 2\r\n\r\ndef b():\r\n    return 1\r\n"


def test_fix_is_planned_tested_reviewed_and_written(h):
    h.plans += [plan("app.py")]
    h.patches += [ProposedPatch(blocks=[GOOD])]

    reply = h.say("fix a")
    assert reply["interrupt"]["type"] == "plan_review" and "a() is wrong" in reply["response"]
    assert "def b()" in h.prompts[0], "the planner must see the code"

    reply = h.say("y")
    assert reply["interrupt"]["type"] == "diff_review" and "+    return 2" in reply["response"]
    assert list(h.sandbox_runs[0].values()) == [FIXED.decode().replace("\r\n", "\n")]
    assert h.app() == ORIGINAL, "nothing is written before approval"

    reply = h.say("all")
    assert reply["interrupt"] is None and "app.py" in reply["response"]
    assert h.app() == FIXED


def test_question_during_diff_review_does_not_accept(h):
    h.plans += [plan("app.py")]
    h.patches += [ProposedPatch(blocks=[GOOD])]
    h.say("fix a"), h.say("y")
    for reply in ("what does app.py do?", "a", "don't apply app.py"):
        assert h.say(reply)["interrupt"]["type"] == "diff_review"
    assert h.app() == ORIGINAL
    h.say("none")
    assert h.app() == ORIGINAL


def test_partial_accept_with_new_file(h):
    h.plans += [plan("app.py", "pkg/new.py")]
    h.patches += [ProposedPatch(blocks=[GOOD]),
                  ProposedPatch(blocks=[Block(file_path="pkg/new.py", search="", replace="X = 1\n")])]
    h.say("fix a"), h.say("y")
    h.say("pkg/new.py")
    assert h.app() == ORIGINAL and (h.repo / "pkg/new.py").read_text() == "X = 1\n"


def test_user_edit_during_review_is_not_overwritten(h):
    h.plans += [plan("app.py")]
    h.patches += [ProposedPatch(blocks=[GOOD])]
    h.say("fix a"), h.say("y")
    (h.repo / "app.py").write_text("mine")
    assert "changed on disk" in h.say("all")["response"]
    assert h.app() == b"mine"


def test_failures_are_fed_back_and_retried(h):
    h.plans += [plan("app.py"), plan("app.py")]
    h.patches += [ProposedPatch(blocks=[Block(file_path="app.py", search="nope", replace="x")]),  # invalid
                  ProposedPatch(blocks=[BAD_SYNTAX]),                                              # breaks the file
                  ProposedPatch(blocks=[FIXED_SYNTAX])]
    h.say("fix a")
    assert h.say("y")["interrupt"]["type"] == "diff_review"
    assert "not found" in h.prompts[2][:] and "SyntaxError" in h.prompts[3] and "def a(:" in h.prompts[3]
    assert len(h.sandbox_runs) == 1, "broken syntax never reaches the sandbox"
    h.say("all")
    assert h.app() == FIXED


def test_escalates_after_max_iterations(h):
    bad = ProposedPatch(blocks=[Block(file_path="app.py", search="nope", replace="x")])
    h.plans += [plan("app.py")]
    h.patches += [bad] * Agent2.MAX_ITERATIONS
    h.say("fix a")
    reply = h.say("y")
    assert reply["interrupt"] is None and "Escalated" in reply["response"] and "not found" in reply["response"] and not h.patches
    assert h.app() == ORIGINAL


def test_plan_feedback_cancel_and_empty_plan(h):
    h.plans += [plan("app.py"), plan(), plan("app.py")]
    h.say("fix a")
    assert "no changes" in h.say("leave it alone")["response"]
    assert "leave it alone" in h.prompts[1]
    h.say("fix a")
    assert h.say("n")["interrupt"] is None


def test_planner_cannot_touch_tests_secrets_or_other_folders(h):
    h.plans += [plan("test_app.py", ".env", "../outside.py")]
    reply = h.say("fix a")
    assert reply["interrupt"] is None and reply["response"].count("Skipped") == 3


def test_missing_docker_is_reported_not_hidden(h):
    h.plans += [plan("app.py")]
    h.patches += [ProposedPatch(blocks=[GOOD])]
    h.results += [sandbox.SandboxUnavailable("no docker")]
    h.say("fix a")
    response = h.say("y")["response"]
    assert "NOT run" in response and "passed" not in response


def test_llm_error_can_be_retried_from_the_failed_step(h):
    h.plans += [plan("app.py")]
    h.patches += [RuntimeError("rate limited"), ProposedPatch(blocks=[GOOD])]
    h.say("fix a")
    assert "retry" in h.say("y", status=500)["detail"]
    assert h.say("hm")["interrupt"] is None
    assert h.say("retry")["interrupt"]["type"] == "diff_review"


def test_many_files(h):
    names = [f"m{i}.py" for i in range(20)]
    h.plans += [plan(*names)]
    h.patches += [ProposedPatch(blocks=[Block(file_path=n, search="", replace="x = 1\n")]) for n in names]
    h.say("add modules")
    assert len(h.say("y")["interrupt"]["files"]) == 20


def test_read_tools(h):
    h.plans += [plan()]
    h.say("hi")
    assert "app.py" in h.tools["list_files"].invoke({})
    assert "1: def a():" in h.tools["read_file"].invoke({"file_path": "app.py"})
    assert "app.py:4: def b():" in h.tools["search_code"].invoke({"text": "DEF B"})
    assert "Error" in h.tools["read_file"].invoke({"file_path": ".env"})
    assert "Error" in h.tools["read_file"].invoke({"file_path": "../../x"})
    assert "No matches" in h.tools["search_code"].invoke({"text": "hunter2"})


def test_web_pages_cannot_reach_the_server(h):
    r = h.client.options("/sessions", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in r.headers
    assert h.client.get("/health", headers={"Host": "evil.example"}).status_code == 400
    assert h.client.get("/health").json() == {"status": "ok"}
