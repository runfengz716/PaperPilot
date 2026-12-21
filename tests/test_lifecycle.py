import json

import pytest
from mini_harness.llm import ModelReply, ToolCall

from paper_triage.engine import approve, create_run, diagnose, reject, rollback
from paper_triage.fixtures import CLEAN
from paper_triage.runtime_tools import build_registry
from paper_triage.storage import load_run, run_lock


def fake_verifier(work):
    passed = (work / "collector.py").read_text(encoding="utf-8") == CLEAN
    return {"passed": passed, "total": 8, "passed_count": 8 if passed else 3, "tests": []}


@pytest.fixture
def pending(tmp_path):
    id = create_run("mixed", "offline", tmp_path)
    state = diagnose(id, tmp_path, verifier=fake_verifier)
    return tmp_path, id, state


def test_proposal_does_not_write_and_can_resume_process(pending):
    root, id, state = pending
    folder, _ = load_run(id, root)
    assert state["status"] == "awaiting_approval"
    assert (folder / "workspace/collector.py").read_text(encoding="utf-8") != (CLEAN)
    assert diagnose(id, root, verifier=fake_verifier)["proposal_id"] == state["proposal_id"]
    accepted = approve(id, state["proposal_id"], root, verifier=fake_verifier)
    assert accepted["status"] == "verified"
    assert (folder / "workspace/collector.py").read_text(encoding="utf-8") == CLEAN


def test_rejection_keeps_files(pending):
    root, id, state = pending
    folder, _ = load_run(id, root)
    before = (folder / "workspace/collector.py").read_bytes()
    assert reject(id, root=root)["status"] == "rejected"
    assert (folder / "workspace/collector.py").read_bytes() == before
    with pytest.raises(ValueError):
        approve(id, state["proposal_id"], root, verifier=fake_verifier)


def test_stale_base_rejected(pending):
    root, id, state = pending
    folder, _ = load_run(id, root)
    (folder / "workspace/collector.py").write_text("# changed manually\n", encoding="utf-8")
    with pytest.raises(ValueError, match="发生变化"):
        approve(id, state["proposal_id"], root, verifier=fake_verifier)


def test_tampered_proposal_rejected(pending):
    root, id, state = pending
    folder, _ = load_run(id, root)
    p = folder / "proposals" / f"{state['proposal_id']}.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data["content"] = "# tampered"
    p.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="发生变化"):
        approve(id, state["proposal_id"], root, verifier=fake_verifier)


def test_approval_replay_and_wrong_id(pending):
    root, id, state = pending
    with pytest.raises(ValueError):
        approve(id, "wrong", root, verifier=fake_verifier)
    approve(id, state["proposal_id"], root, verifier=fake_verifier)
    with pytest.raises(ValueError):
        approve(id, state["proposal_id"], root, verifier=fake_verifier)


def test_rollback_preserves_original_and_refuses_overwrite(pending):
    root, id, state = pending
    folder, _ = load_run(id, root)
    approve(id, state["proposal_id"], root, verifier=fake_verifier)
    assert rollback(id, root)["status"] == "rolled_back"
    assert (folder / "workspace/collector.py").read_bytes() == (folder / "original.py").read_bytes()
    with pytest.raises(ValueError):
        rollback(id, root)


def test_rollback_does_not_overwrite_external_edits(pending):
    root, id, state = pending
    folder, _ = load_run(id, root)
    approve(id, state["proposal_id"], root, verifier=fake_verifier)
    (folder / "workspace/collector.py").write_text("# external edit", encoding="utf-8")
    with pytest.raises(ValueError, match="其他修改"):
        rollback(id, root)


def test_tool_permissions_and_validation(pending):
    root, id, state = pending
    folder, _ = load_run(id, root)
    registry = build_registry(folder, state, fake_verifier)
    for path in ["../state.json", "../../.env", "/verifier.py", "C:/Windows/win.ini", "tests/test_any.py"]:
        assert registry.execute("read_file", {"path": path}).startswith("ERROR:")
    assert registry.execute("read_file", {"path": "collector.py", "extra": "bad"}).startswith("ERROR:")
    assert registry.execute("read_file", "{not-json").startswith("ERROR:")
    assert registry.execute("run_shell", {"command": "whoami"}).startswith("ERROR:")
    assert registry.execute(
        "propose_repair", {"path": "verifier.py", "content": CLEAN, "diagnosis": "bypass"}
    ).startswith("ERROR:")


def test_failed_verification_cannot_be_success(pending):
    root, id, state = pending
    state = approve(id, state["proposal_id"], root, verifier=lambda _: {"passed": False, "tests": []})
    assert state["status"] == "verification_failed"


def test_final_text_is_not_success(tmp_path):
    class Fake:
        name = "fake"

        def complete(self, *args):
            return ModelReply("已经修好，所有测试通过。")

    id = create_run("mixed", "offline", tmp_path)
    assert diagnose(id, tmp_path, model=Fake())["status"] == "diagnosed_no_patch"


def test_after_proposal_extra_calls_not_executed(tmp_path):
    class Fake:
        name = "fake"

        def complete(self, *args):
            return ModelReply(
                "",
                [
                    ToolCall("a", "run_tests", "{}"),
                    ToolCall(
                        "b",
                        "propose_repair",
                        json.dumps({"path": "collector.py", "content": CLEAN, "diagnosis": "fixed"}),
                    ),
                    ToolCall("c", "read_file", '{"path":"collector.py"}'),
                ],
            )

    id = create_run("mixed", "offline", tmp_path)
    state = diagnose(id, tmp_path, model=Fake(), verifier=fake_verifier)
    assert state["status"] == "awaiting_approval"
    assert state["messages"][-1]["content"].startswith("NOT_EXECUTED")
    assert [m["tool_call_id"] for m in state["messages"] if m["role"] == "tool"] == ["a", "b", "c"]


def test_run_lock_rejects_parallel_approval(pending):
    root, id, state = pending
    folder, _ = load_run(id, root)
    with run_lock(folder):
        with pytest.raises(RuntimeError):
            approve(id, state["proposal_id"], root, verifier=fake_verifier)


def test_task_id_path_traversal(tmp_path):
    with pytest.raises(ValueError):
        load_run("../other", tmp_path)


def test_budget_stops_endless_tools(tmp_path):
    class Fake:
        name = "fake"

        def complete(self, *args):
            return ModelReply("", [ToolCall("a", "list_files", "{}")])

    id = create_run("pagination", "offline", tmp_path)
    state = diagnose(id, tmp_path, model=Fake(), max_steps=2)
    assert state["status"] == "step_limit" and state["steps"] == 2


def test_model_failure_is_resumable(tmp_path):
    class Fake:
        name = "fake"

        def complete(self, *args):
            raise RuntimeError("simulated network failure")

    id = create_run("pagination", "offline", tmp_path)
    assert diagnose(id, tmp_path, model=Fake())["status"] == "error"
    assert diagnose(id, tmp_path, verifier=fake_verifier)["status"] == "awaiting_approval"


def test_infrastructure_failure_does_not_allow_patch(tmp_path):
    id = create_run("pagination", "offline", tmp_path)
    state = diagnose(
        id, tmp_path, verifier=lambda _: {"passed": False, "infrastructure_error": True}, max_steps=4
    )
    assert state["status"] == "step_limit" and not state.get("proposal_id")
