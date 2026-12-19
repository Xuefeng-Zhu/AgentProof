import json
import socket
import sys
from zipfile import ZipFile

import httpx
import pytest
from fastapi.testclient import TestClient

from proof import __main__ as cli
from proof import agent, service, web
from proof.evidence import verify
from proof.network import DEMO, PublicNetwork, validate_url
from proof.outcome import inspect_trace
from proof.workflow import Workflow, WorkflowError, parse, plan

TASK = DEMO + "/tasks"
SHOP = DEMO + "/shop"


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    for key in (
        "NEBIUS_API_KEY",
        "NEBIUS_MODEL_ID",
        "PROOF_LOCAL_ORIGIN",
        "PROOF_BACKEND",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(web, "ROOT", tmp_path)
    monkeypatch.setenv("PROOF_WEB_RUNS", "1")
    monkeypatch.setattr(web, "check", lambda w: service.check(w, root=tmp_path))
    monkeypatch.setattr(agent, "check", lambda w: service.check(w, root=tmp_path))


@pytest.mark.parametrize(
    "text,actions,expected",
    [
        (
            'Enter "oats, eggs" into "Groceries", click "Save and close", verify it appears',
            ["fill", "click", "visible"],
            "oats, eggs",
        ),
        (
            "Search for coffee and verify the results include beans",
            ["search", "visible"],
            "beans",
        ),
        (
            "Open Pricing. Confirm the page title contains Plans.",
            ["click", "title"],
            "Plans",
        ),
        (
            "Check the Terms checkbox, then verify the URL contains /done",
            ["check", "url"],
            "/done",
        ),
        (
            "Select Large from Size; verify the field Size is Large",
            ["select", "value"],
            "Size",
        ),
        (
            'Click "Export" and verify the downloaded file contains "orders.csv"',
            ["click", "download"],
            "orders.csv",
        ),
        (
            'Add a task called "Check in" and verify it appears in the list',
            ["add", "visible"],
            "Check in",
        ),
        ("Verify “Busy” is not visible.", ["absent"], "Busy"),
    ],
)
def test_language(text, actions, expected):
    steps = parse(text).steps
    assert [s.action for s in steps] == actions
    assert steps[-1].target == expected


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/test",
        "data:text/html,hi",
        "https://localhost/",
        "http://127.0.0.1:7777/",
        "https://user@example.org/",
        "http://[::1]",
        "http://192.168.1.1",
        "https://example.org:4444",
        "https://bad.example\\path",
    ],
)
def test_url_restrictions(url):
    assert (
        TestClient(web.app)
        .post("/runs", json={"url": url, "workflow": "Verify Hello"})
        .status_code
        == 422
    )


def test_dns_checked_on_connect(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(None, None, None, None, ("127.0.0.1", 80))],
    )
    with pytest.raises(ValueError):
        PublicNetwork("").connect_tcp("example.org", 80)
    assert (
        validate_url("http://localhost:9000/app", "http://localhost:9000")
        == "http://localhost:9000"
    )


def test_unclear_description():
    with pytest.raises(WorkflowError):
        plan(Workflow(url=SHOP, workflow="click Add"))
    with pytest.raises(WorkflowError):
        plan(Workflow(url=SHOP, workflow="Make the site work"))


def test_nebius_plan(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "test")
    monkeypatch.setenv("NEBIUS_MODEL_ID", "test-model")
    data = {"steps": [{"action": "title", "target": "Daybook"}]}

    def reply(url, **kwargs):
        assert "demo.proofofuse" not in json.dumps(kwargs["json"])
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": json.dumps(data)}}]},
        )

    monkeypatch.setattr(httpx, "post", reply)
    request = Workflow(url=TASK, workflow="Is Daybook in the browser tab?")
    steps, model = plan(request)
    assert steps[0]["target"] == "Daybook" and model["model"] == "test-model"
    data["steps"][0]["action"] = "script"
    with pytest.raises(WorkflowError):
        plan(request)


def test_workflow_evidence(tmp_path):
    client = TestClient(web.app)
    response = client.post(
        "/runs",
        json={
            "url": TASK,
            "workflow": 'Add a task called "Water basil" and make sure it appears',
        },
    )
    assert response.status_code == 200, response.text
    url = response.json()["url"]
    assert "PASS" in client.get(url).text
    path = tmp_path / (url.split("/")[-1] + ".zip")
    key = client.get("/issuer").text
    r = verify(path, key)
    assert r["verdict"] == "PASS"
    assert client.get(url + "/invoice.pdf").status_code == 404
    assert (
        client.get(url + "/before.jpg").content
        != client.get(url + "/after.jpg").content
    )
    with ZipFile(path) as zipped:
        files = {n: zipped.read(n) for n in zipped.namelist()}
    with ZipFile(path, "w") as zipped:
        for name, content in files.items():
            zipped.writestr(name, b"[]" if name == "trace.json" else content)
    with pytest.raises(ValueError):
        verify(path, key)


def test_chat_failure():
    result = agent.answer(
        f'{SHOP} Click "Add to cart", then verify "Large notebook added".'
    )
    assert result.startswith("FAIL") and "absent" in result


def test_missing_control_inconclusive(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "check", lambda w: service.check(w, root=tmp_path))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "proof",
            "--url",
            SHOP,
            "--workflow",
            'Click "Missing control" and verify "Field notebook"',
        ],
    )
    assert cli.main() == 2
    result = json.loads(capsys.readouterr().out)
    assert result["verdict"] == "INCONCLUSIVE" and len(result["checks"]) == 1


def test_never_pass_incomplete_trace():
    job = {"steps": parse('Click "Continue" and verify "Done"').model_dump()["steps"]}
    with pytest.raises(ValueError):
        inspect_trace(b'[{"observed":null,"error":"","ms":50}]', job)
