import json
from zipfile import ZipFile

import httpx
import pytest
from fastapi.testclient import TestClient

from agentproof import probe, reports
from agentproof.score import PRIMES, SQUARE, TARGETS, evaluate_run, grade, messages
from proof import agent, web
from proof.evidence import verify


@pytest.fixture
def exchange():
    with ZipFile(reports.SAMPLE) as archive:
        return json.loads(archive.read("exchange.json"))


def test_real_exchange_and_chat(monkeypatch):
    receipt = verify(reports.SAMPLE, reports.SAMPLE_KEY)
    square, primes = receipt["checks"]
    assert square["ack"] and primes["ack"]
    assert (square["verdict"], square["ms"]) == ("PASS", 2403)
    assert (primes["verdict"], primes["ms"]) == ("FAIL", 2753)
    assert "21 out of range" in primes["reason"]
    monkeypatch.setattr(agent, "latest", lambda: receipt)
    summary = agent.answer("compare agents")
    assert "recorded run" in summary and "21 out of range" in summary
    assert receipt["id"] in summary


@pytest.mark.parametrize(
    "case", ["ack-only", "sender", "session", "duplicate", "early"]
)
def test_reject_unmatched_answer(exchange, case):
    events = exchange["events"]
    reply = next(e for e in events if e[:2] == ["reply", SQUARE])
    if case == "ack-only":
        events.remove(reply)
    elif case == "sender":
        reply[1] = PRIMES
    elif case == "session":
        reply[2] = "another-session"
    elif case == "early":
        reply[3] = "2026-01-01T00:00:00"
    else:
        events.append(reply.copy())
    check = evaluate_run(json.dumps(exchange))["checks"][0]
    assert check["ack"] and check["verdict"] == "INCONCLUSIVE"
    assert check["ms"] is None


def test_answers_and_question_binding(exchange):
    primes = "2,3,5,7,11,13,17,19,23,29,31,37,41,43,47,53,59,61,67,71,73,79,83,89,97"
    assert grade(PRIMES, 137, primes)[0] == "PASS"
    assert grade(PRIMES, 137, primes + ",97")[0] == "FAIL"
    assert grade(SQUARE, 137, "18768")[0] == "FAIL"
    assert grade(SQUARE, 137, "I think it is 18769 or 13")[0] == "INCONCLUSIVE"
    exchange["questions"][PRIMES] = "Generate all prime numbers up to 200"
    with pytest.raises(ValueError):
        evaluate_run(json.dumps(exchange))


def test_viewer_and_local_replay(monkeypatch, tmp_path, exchange):
    monkeypatch.setattr(web, "ROOT", tmp_path)
    client = TestClient(web.app)
    sample = reports.latest(tmp_path)
    assert "Both agents replied" in client.get("/").text
    assert "Browser checks" in client.get("/browser").text
    local = reports.save(exchange, tmp_path)
    assert reports.latest(tmp_path) == local
    assert local["issuer"] != sample["issuer"]
    for report in (local, sample):
        path = "/r/" + report["id"]
        assert "One passed" in client.get(path).text
        assert client.get(path + "/exchange.json").json() == exchange
        assert client.get(path + "/receipt.json").json() == report
        assert client.get(path + "/evidence.zip").content.startswith(b"PK")
    (tmp_path / (local["id"] + ".zip")).write_bytes(b"damaged")
    assert client.get("/").status_code == 409


def test_discovery_rejects_stale_registration():
    def handle(req):
        assert "authorization" not in req.headers
        if req.method == "POST":
            return httpx.Response(
                200,
                json={
                    "agents": [
                        {
                            "address": SQUARE,
                            "name": TARGETS[SQUARE],
                            "is_effectful": False,
                            "status": "active",
                            "protocols": [
                                {
                                    "name": "AgentChatProtocol",
                                    "version": "0.3.0",
                                    "digest": "proto:test",
                                }
                            ],
                        }
                    ]
                },
            )
        return httpx.Response(
            200, json={"address": SQUARE, "type": "hosted", "status": "offline"}
        )

    with (
        httpx.Client(transport=httpx.MockTransport(handle)) as client,
        pytest.raises(ValueError, match="Almanac"),
    ):
        probe.discover(client, SQUARE)


@pytest.mark.parametrize("broken", [False, True])
def test_relay_lifecycle(exchange, monkeypatch, broken):
    calls = []
    relay = exchange["relay"]
    base = probe.HOST + "/" + relay

    def handle(req):
        url = str(req.url)
        calls.append((req.method, url))
        if url == probe.HOST:
            if req.method == "GET":
                return httpx.Response(200, json=[{"address": "other-agent"}])
            return httpx.Response(201, json={"address": relay})
        assert url.startswith(base)
        if url == base + "/logs/latest":
            return httpx.Response(
                503 if broken else 200,
                json=[
                    {"log_entry": "INFO AP_EVENT " + json.dumps(event)}
                    for event in reversed(exchange["events"])
                ],
            )
        if url == base + "/code":
            script = json.loads(json.loads(req.content)["code"])[0]["value"]
            compile(script, "agent.py", "exec")
            assert all(question in script for question in messages(137).values())
        return httpx.Response(200)

    monkeypatch.setattr(probe.time, "sleep", lambda _: None)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        if broken:
            with pytest.raises(httpx.HTTPStatusError):
                probe.temporary(client, messages(137))
        else:
            assert probe.temporary(client, messages(137)) == (relay, exchange["events"])
    assert calls[-3:] == [
        ("POST", base + "/stop"),
        ("DELETE", base),
        ("GET", probe.HOST),
    ]


def test_separate_signed_delivery_records():
    from agentproof.delivery import RECORD, verify_delivery

    pairs = json.loads(RECORD.read_bytes())
    for target, item in zip(TARGETS, pairs, strict=True):
        assert verify_delivery(item, target)
    pairs[0]["ack"] = pairs[1]["ack"]
    with pytest.raises(ValueError, match="does not match"):
        verify_delivery(pairs[0], SQUARE)
