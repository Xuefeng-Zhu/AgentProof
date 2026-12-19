import json
import subprocess
import sys
from unittest.mock import MagicMock

import luxor_ai
import pytest
from cryptography.exceptions import InvalidSignature
from fastapi.testclient import TestClient

from agentproof.audit import (
    GUEST,
    MODEL,
    canonical,
    review_input,
    reviewed,
    thresholds,
    verify_audit,
)
from api import index
from release import run_audit
from release.files import FILES


def evidence():
    return index.audit["nebius"]["labels"].copy()


def test_real_receipt_and_public_replay(monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail("public replay attempted a new call")

    monkeypatch.setattr(run_audit.httpx, "post", offline)
    monkeypatch.setattr(luxor_ai.Sandbox, "create", offline)
    client = TestClient(index.app)
    assert "docs/review.json" in FILES and "release/run_audit.py" not in FILES
    assert client.get("/review.json").content == index.audit_path.read_bytes()
    assert verify_audit(index.audit_path, index.record) == index.audit
    body = client.get("/").text
    assert "9 of 9" in body and MODEL in body
    for need in ["Audit translations.", "复核译文"]:
        answer = client.post("/comparisons", json={"need": need}).json()["answer"]
        assert MODEL in answer and "9/9" in answer and "2/2 controls" in answer
        assert ("Luxor sandbox" in answer) == ("luxor" in index.audit)
        assert str(index.audit["nebius"]["elapsed_ms"]) + " ms" in answer


def test_check_signature(tmp_path):
    altered = json.loads(index.audit_path.read_bytes())
    altered["report"]["nebius"]["elapsed_ms"] += 1
    p = tmp_path / "changed.json"
    p.write_bytes(canonical(altered))
    with pytest.raises(InvalidSignature):
        verify_audit(p, index.record)


def test_blind_review_controls():
    messages = review_input(index.record)
    samples = json.loads(messages[1]["content"])
    assert len(samples) == 11
    assert all(set(r) == {"id", "source", "translation"} for r in samples)
    for wrong in [
        {"r10": True},
        {"r11": False},
        {"r1": 1},
        {"r1": "true"},
        {"r12": True},
    ]:
        with pytest.raises(ValueError):
            reviewed(index.record, evidence() | wrong)
    labels = evidence()
    labels.pop("r1")
    with pytest.raises(ValueError):
        reviewed(index.record, labels)


def test_isolated_python_replay():
    rows = reviewed(index.record, evidence())
    proc = subprocess.run(
        [sys.executable, "-I", "-c", GUEST.read_text()],
        input=canonical(rows),
        capture_output=True,
        check=True,
        timeout=5,
    )
    results = json.loads(proc.stdout)
    assert results == thresholds(rows)
    assert sorted(r["minimum_ms"] for r in results) == [4293, 4324, 5627]
    assert all(r["passes"]["4000"] < 2 for r in results)
    assert sum(r["passes"]["5000"] >= 2 for r in results) == 2
    assert all(r["passes"][str(r["minimum_ms"])] == 2 for r in results)
    rows[0]["reference_ok"] = False
    rows[1]["meaning_ok"] = False
    assert thresholds(rows)[0]["minimum_ms"] is None


@pytest.mark.parametrize("mode", ["ok", "mismatch", "timeout"])
def test_luxor_cleanup_and_replay(monkeypatch, mode):
    rows = reviewed(index.record, evidence())
    create = MagicMock()
    vm = create.return_value.__enter__.return_value
    vm.id = "local-double"
    result = vm.exec.return_value
    result.stdout = canonical(thresholds(rows)) if mode == "ok" else b"[]"
    result.exit_code = 0
    result.stdout_truncated = False
    result.duration_ms = 18
    monkeypatch.setenv("LUXOR_API_KEY", "test")
    monkeypatch.setattr(luxor_ai.Sandbox, "create", create)
    if mode == "timeout":
        vm.exec.side_effect = TimeoutError
    if mode == "ok":
        run = run_audit.execute(rows)
        assert run["results"] == thresholds(rows)
        assert run["terminated"] and vm.id not in str(run)
    else:
        with pytest.raises(TimeoutError if mode == "timeout" else ValueError):
            run_audit.execute(rows)
    create.return_value.__exit__.assert_called_once()
    assert create.call_args.kwargs["max_duration"] == 60
    assert create.call_args.kwargs["allow_outbound"] is False
    assert vm.exec.call_args.kwargs["input"] == canonical(rows)
