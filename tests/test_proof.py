import asyncio
import base64
import json
from unittest.mock import AsyncMock, MagicMock
from zipfile import ZipFile

import httpx
import pytest
from cryptography.exceptions import InvalidSignature
from fastapi.testclient import TestClient
from pydantic import ValidationError

from proof import agent, service, web
from proof.evidence import inspect_pdf, verify
from proof.worker import invoice

JOB = {"qty": 3, "price": "0.10", "ref": "POU-001", "target": "sample"}


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    for key in (
        "NEBIUS_API_KEY",
        "PROOF_WEB_RUNS",
        "PROOF_STAGING_URL",
        "PROOF_BACKEND",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(web, "ROOT", tmp_path)


def fake_files(job, backend):
    return {
        "invoice.pdf": invoice(job, job["target"] == "broken"),
        "form.png": b"screen",
    }


def test_reference_and_precision():
    pdf = invoice(JOB, False)
    result = inspect_pdf(pdf, JOB)
    assert result["verdict"] == "PASS"
    assert result["checks"][-1]["actual"] == "$0.30"
    assert inspect_pdf(pdf, {**JOB, "ref": "POU-002"})["verdict"] == "FAIL"
    assert inspect_pdf(b"not a pdf", JOB)["verdict"] == "FAIL"


@pytest.mark.parametrize(
    "invalid",
    [
        {"target": "https://example.org"},
        {"qty": 0},
        {"price": "2.777"},
        {"qty": True},
        {"url": "file:"},
    ],
)
def test_limits(invalid):
    with pytest.raises(ValidationError):
        service.Order(**invalid)


@pytest.mark.parametrize("name", ["form.png", "invoice.pdf", "receipt.json"])
def test_changed_file(tmp_path, monkeypatch, name):
    monkeypatch.setattr(service, "execute", fake_files)
    r = service.check(service.Order(), root=tmp_path)
    path = tmp_path / (r["id"] + ".zip")
    assert verify(path, r["issuer"]) == r
    with ZipFile(path) as z:
        items = {n: z.read(n) for n in z.namelist()}
    items[name] += b" "
    with ZipFile(path, "w") as z:
        for k, v in items.items():
            z.writestr(k, v)
    with pytest.raises((ValueError, InvalidSignature)):
        verify(path, r["issuer"])
    assert TestClient(web.app).get("/r/" + r["id"]).status_code == 409


def test_web(tmp_path, monkeypatch):
    client = TestClient(web.app)
    assert client.post("/runs", json={}).status_code == 403
    monkeypatch.setenv("PROOF_WEB_RUNS", "1")
    monkeypatch.setattr(service, "execute", fake_files)
    monkeypatch.setattr(web, "check", lambda order: service.check(order, root=tmp_path))
    url = client.post("/runs", json={"target": "broken"}).json()["url"]
    assert "FAIL" in client.get(url).text
    assert (
        client.get(url + "/receipt.json").json()["issuer"] == client.get("/issuer").text
    )
    assert client.get(url + "/signing.key").status_code == 404
    assert client.get("/r/unknown").status_code == 404
    assert client.get(url + "/evidence.zip").content.startswith(b"PK")


def test_nebius(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "test")
    monkeypatch.setenv("NEBIUS_MODEL_ID", "test-model")

    def respond(url, **kwargs):
        assert kwargs["json"]["model"] == "test-model"
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"target": "broken", "qty": 5, "price": "1.20"}
                            )
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx, "post", respond)
    order, trace = service.interpret("try five at $1.20 against the broken demo")
    assert order.qty == 5 and trace["model"] == "test-model"


def test_luxor(monkeypatch):
    import luxor_ai

    create = MagicMock()
    monkeypatch.setattr(luxor_ai.Sandbox, "create", create)
    monkeypatch.setenv("LUXOR_SNAPSHOT_ID", "test-snapshot")
    vm = create.return_value.__enter__.return_value
    files = fake_files(JOB, "luxor")
    vm.exec.return_value.stdout_text = json.dumps(
        {k: base64.b64encode(v).decode() for k, v in files.items()}
    )
    assert service.execute(JOB, "luxor") == files
    assert create.call_args.kwargs["allow_outbound"] is False
    assert json.loads(vm.exec.call_args.args[2]) == JOB
    create.return_value.__exit__.assert_called_once()


def test_agent_rejects_unapproved_target():
    assert agent.answer("check https://example.org") == agent.HELP
    assert "No staging" in agent.answer("check staging invoice")


def test_inconclusive(monkeypatch):
    def unavailable(text):
        raise TimeoutError()

    monkeypatch.setattr(agent, "answer", unavailable)
    ctx = MagicMock()
    ctx.send = AsyncMock()
    msg = agent.ChatMessage(content=[agent.TextContent(text="check sample invoice")])
    asyncio.run(agent.receive(ctx, "tester", msg))
    assert "INCONCLUSIVE" in ctx.send.await_args.args[1].content[0].text


@pytest.mark.parametrize(
    "target,expected,total",
    [("sample", "PASS", "$73.50"), ("broken", "FAIL", "$72.50")],
)
def test_chat_to_browser(tmp_path, monkeypatch, target, expected, total):
    monkeypatch.setattr(
        agent, "check", lambda order, planner: service.check(order, planner, tmp_path)
    )
    ctx = MagicMock()
    ctx.send = AsyncMock()
    msg = agent.ChatMessage(
        content=[agent.TextContent(text=f"check {target} invoice 3 at $24.50")]
    )
    asyncio.run(agent.receive(ctx, "tester", msg))
    ack, reply = [call.args[1] for call in ctx.send.await_args_list]
    assert ack.acknowledged_msg_id == msg.msg_id
    assert reply.content[0].text.startswith(expected)
    assert total in reply.content[0].text
    assert len(list(tmp_path.glob("*.zip"))) == 1


def test_cli_exit_codes(monkeypatch, tmp_path, capsys):
    import sys

    from proof import __main__ as cli

    monkeypatch.setattr(service, "execute", fake_files)
    monkeypatch.setattr(cli, "check", lambda order: service.check(order, root=tmp_path))
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    for name, code in [("sample", 0), ("broken", 1), ("staging", 2)]:
        monkeypatch.setattr(sys, "argv", ["proof", name])
        assert cli.main() == code
        streams = capsys.readouterr()
        output = json.loads(streams.err if code == 2 else streams.out)
        assert output["verdict"] == ["PASS", "FAIL", "INCONCLUSIVE"][code]


def test_example_can_be_reverified():
    from pathlib import Path

    data = verify(
        Path("docs/example.zip"),
        "e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e",
    )
    assert data["verdict"] == "FAIL" and data["checks"][-1]["actual"] == "$72.50"
