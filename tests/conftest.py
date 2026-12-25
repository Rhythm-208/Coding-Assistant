import os

# Must be set before llm.py is imported: no real keys, no tracing, no network.
os.environ["GOOGLE_API_KEY"] = "test-key"
os.environ["LANGSMITH_API_KEY"] = ""
os.environ["LANGSMITH_TRACING"] = "false"

import pytest


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "Testing"   # "test" in the repo's own path must not matter
    root.mkdir()
    (root / "app.py").write_bytes(b"def a():\r\n    return 1\r\n\r\ndef b():\r\n    return 1\r\n")
    (root / "test_app.py").write_bytes(b"from app import a\n\ndef test_a():\n    assert a() == 2\n")
    (root / ".env").write_bytes(b"SECRET=hunter2\n")
    return root
