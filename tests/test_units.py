import io
import os
import tarfile

import pytest

import nodes.test as sandbox
from nodes.Patch_matching import PatchError, apply_blocks, apply_match
from nodes.Patch_schema import SearchReplaceBlock as Block
from utils.file_persist import apply_changes, build_hunks
from utils.repo import build_repo_context, is_test_file, read_source, resolve_in_repo


def test_edit_keeps_the_rest_of_the_file(repo):
    out = apply_blocks([Block(file_path="app.py", search="def a():\n    return 1", replace="def a():\n    return 2")],
                       "app.py", str(repo), {})
    assert out == "def a():\n    return 2\n\ndef b():\n    return 1\n"


def test_ambiguous_and_missing_searches_are_rejected():
    with pytest.raises(PatchError, match="2 places"):
        apply_match("return 1", "return 2", "return 1\nreturn 1")
    with pytest.raises(PatchError, match="not found"):
        apply_match("nope", "x", "return 1")


def test_match_tolerates_surrounding_newlines_and_deletes_cleanly():
    assert apply_match("\nb\n", "\nB\n", "a\nb\nc") == "a\nB\nc"
    assert apply_match("b", "", "a\nb\nc") == "a\nc"


@pytest.mark.parametrize("search,replace", [
    ("if x:\n    return 1", "if x:\n    return 2"),              # whole block dedented
    ("if x:\n        return 1", "if x:\n        return 2"),      # only the first line stripped
    ("if x:\n    return 1", "    if x:\n        return 2"),      # replacement already right
])
def test_missing_indentation_is_restored(search, replace):
    code = "def f(x):\n    if x:\n        return 1\n"
    assert apply_match(search, replace, code) == "def f(x):\n    if x:\n        return 2\n"


def test_missing_indentation_must_still_be_unique_and_consistent():
    with pytest.raises(PatchError, match="2 places"):
        apply_match("return 1", "return 2", "def a():\n    return 1\ndef b():\n    return 1")
    with pytest.raises(PatchError, match="not found"):
        apply_match("a\nb\nc", "x", "  a\n    b\n  c")


@pytest.mark.parametrize("target,blocks,error", [
    ("test_app.py", [Block(file_path="test_app.py", search="2", replace="1")], "test file"),
    ("app.py", [Block(file_path="other.py", search="", replace="x")], "targets"),
    ("app.py", [Block(file_path="app.py", search="", replace="x")], "already has content"),
    ("new.py", [Block(file_path="new.py", search="x", replace="y")], "does not exist"),
    ("../evil.py", [Block(file_path="evil.py", search="", replace="x")], "outside"),
])
def test_unsafe_patches_are_rejected(repo, target, blocks, error):
    with pytest.raises(ValueError, match=error):
        apply_blocks(blocks, target, str(repo), {})


def test_resolve_in_repo(repo):
    assert resolve_in_repo(str(repo), "app.py") == os.path.realpath(repo / "app.py")
    for bad in ("..", "../x", str(repo.parent / "x"), ".git/config", ""):
        with pytest.raises(ValueError):
            resolve_in_repo(str(repo), bad)


def test_is_test_file():
    assert is_test_file("tests/helpers.py") and is_test_file("src/foo.spec.ts") and is_test_file("foo_test.py")
    assert not is_test_file("latest.py") and not is_test_file("contest/app.py")


def test_write_keeps_crlf_and_bom(tmp_path):
    f = tmp_path / "x.py"
    f.write_bytes(b"\xef\xbb\xbfa\r\nb\r\n")
    apply_changes(str(f), read_source(str(f)).replace("b", "é"))
    assert f.read_bytes() == b"\xef\xbb\xbfa\r\n\xc3\xa9\r\n"
    apply_changes(str(tmp_path / "new.py"), "a\nb\n")
    assert (tmp_path / "new.py").read_bytes() == b"a\nb\n"


def test_non_utf8_files_are_refused(tmp_path):
    f = tmp_path / "x.py"
    f.write_bytes(b"caf\xe9")
    with pytest.raises(ValueError):
        read_source(str(f))


def test_hunks_keep_lines_that_look_like_diff_headers():
    # "-- comment" removed renders as "--- comment"
    [hunk] = build_hunks("-- comment\nx\n", "x\n")
    assert {"type": "remove", "content": "-- comment"} in hunk["lines"]
    assert build_hunks("x", "x\n")


def test_context_has_contents_and_pending_edits_but_no_secrets(repo):
    text = build_repo_context(str(repo), "fix a", {os.path.realpath(repo / "app.py"): "PENDING"})
    assert "PENDING" in text and "assert a() == 2" in text
    assert "hunter2" not in text and "return 1" not in text


def test_overlay_uses_repo_relative_names(repo):
    data = sandbox._overlay_archive(str(repo), {os.path.realpath(repo / "pkg" / "m.py"): "x"})
    assert tarfile.open(fileobj=io.BytesIO(data)).getnames() == ["pkg/m.py"]


MISSING = "E   ModuleNotFoundError: No module named '{}'\n"


@pytest.mark.parametrize("code,output,passed,outcome", [
    (0, "1 passed", True, "passed"),
    (5, "no tests ran", True, "no_tests"),
    (124, "", False, "timeout"),
    (1, "FAILED test_app.py::test_a", False, "failed"),
    (2, MISSING.format("requests") + "ERROR test_app.py", True, "inconclusive"),
    (1, MISSING.format("requests") + "ERROR test_app.py\nFAILED test_b.py::x", False, "failed"),
    (2, MISSING.format("app") + "ERROR test_app.py", False, "failed"),
])
def test_interpret(code, output, passed, outcome):
    result = sandbox.interpret({"exit_code": code, "output": output}, ["app.py"])
    assert (result.passed, result.outcome) == (passed, outcome)
