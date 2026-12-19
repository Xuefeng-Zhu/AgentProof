import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4
from zipfile import ZipFile

import pytest

from agentproof import probe, reports
from agentproof.compare import evaluate_match, summary
from agentproof.plans import MatchError, grade, suite
from agentproof.reputation import metrics
from proof.evidence import verify


@pytest.mark.parametrize(
    "task",
    [
        "翻译英文到西班牙语",
        "中译英",
        "summary",
        "extract order",
        "sentiment",
        "word count",
        "sort descending",
        "prime numbers",
        "square",
        "multiply",
        "fahrenheit to celsius",
        "摄氏转华氏",
    ],
)
def test_three_different_questions(task):
    tests = suite(task)
    assert len({t.question for t in tests}) == 3
    assert all(grade(test, test.expected)[0] == "PASS" for test in tests)


def series(
    delays=((1500, 1500, 1500), (500, 1500, 2500), (300, 300, 300)),
    task="Translate English to Spanish",
    wrong=(),
):
    with ZipFile(reports.COMPARISON) as archive:
        profiles = json.loads(archive.read("exchange.json"))["profiles"]
    rounds = []
    for i, test in enumerate(suite(task)):
        session = str(uuid4())
        start = datetime(2026, 12, 19, 10, 30) + timedelta(seconds=i * 12)
        events = []
        for j, profile in enumerate(profiles):
            addr = profile["address"]
            events.append(["request", addr, session, start.isoformat(), str(uuid4())])
            ms = delays[j][i]
            if ms is not None:
                end = start + timedelta(milliseconds=ms)
                events.append(
                    [
                        "reply",
                        addr,
                        session,
                        end.isoformat(),
                        "wrong" if (j, i) in wrong else test.expected,
                    ]
                )
        rounds.append(
            {
                "test": test.model_dump(exclude_none=True),
                "questions": {p["address"]: test.question for p in profiles},
                "events": events,
            }
        )
    return {"version": 2, "profiles": profiles, "rounds": rounds, "history": {}}


def test_stability_speed_and_accuracy():
    data = series(wrong={(2, 0), (2, 1)})
    result = evaluate_match(json.dumps(data))
    first, second, third = result["checks"]
    assert result["recommended"] == data["profiles"][0]["address"]
    assert first["current"]["stability"] == 100
    assert second["current"]["speed"] == first["current"]["speed"]
    assert first["score"] > second["score"]
    assert third["verdict"] == "FAIL"
    assert third["current"]["speed"] > first["current"]["speed"]
    assert "3/3 passed" in summary(result)
    assert metrics([[False, None]] * 3)["score"] == 0


def test_missing_replies_late_and_ambiguous_sessions():
    data = series(
        delays=((None, None, None), (500, 1500, 2500), (500, 4000, None)),
        task="Translate English to Spanish within 1 second",
    )
    outcome = evaluate_match(json.dumps(data))
    assert outcome["recommended"] is None
    assert all(c["current"]["passed"] < 2 for c in outcome["checks"])
    data["rounds"][1]["events"] = data["rounds"][0]["events"]
    with pytest.raises(MatchError):
        evaluate_match(json.dumps(data))


def test_duplicate_task_or_missing_dispatch():
    data = series()
    data["rounds"][1]["test"] = data["rounds"][0]["test"]
    with pytest.raises(ValueError):
        evaluate_match(json.dumps(data))
    data = series()
    data["rounds"][1]["events"].pop(0)
    with pytest.raises(MatchError):
        evaluate_match(json.dumps(data))


def test_history_reorders_and_replays_without_prior_files(tmp_path):
    first = reports.save(series(wrong={(2, 0), (2, 1), (2, 2)}), tmp_path)
    close = series(delays=((1100, 1100, 1100), (1200, 1200, 1200), (1000, 1000, 1000)))
    assert (
        evaluate_match(json.dumps(close))["recommended"]
        == close["profiles"][2]["address"]
    )
    second = reports.save(close, tmp_path)
    assert second["recommended"] == close["profiles"][0]["address"]
    for check in second["checks"]:
        assert check["history_weight"] == 30
        assert check["history"]["count"] == 3
    third = reports.save(series(), tmp_path)
    assert all(c["history"]["count"] == 6 for c in third["checks"])
    for r in [first, second]:
        (tmp_path / (r["id"] + ".zip")).write_bytes(b"corrupted")
    assert reports.latest(tmp_path) == third
    after = reports.save(series(), tmp_path)
    assert all(c["history"]["count"] == 3 for c in after["checks"])


def test_history_scoped_to_address_skill_deadline_and_signer(tmp_path):
    first = reports.save(series(), tmp_path)
    other = tmp_path / "other"
    foreign = reports.save(series(), other)
    filename = foreign["id"] + ".zip"
    (tmp_path / filename).write_bytes((other / filename).read_bytes())
    for task in [
        "sentiment",
        "Translate Spanish to English",
        "Translate English to Spanish within 2 seconds",
    ]:
        assert all(
            c["history"] is None
            for c in reports.save(series(task=task), tmp_path)["checks"]
        )
    latest = reports.save(series(), tmp_path)
    assert all(
        c["prior_runs"][0]["id"] == first["id"] and c["history"]["count"] == 3
        for c in latest["checks"]
    )
    assert verify(tmp_path / (first["id"] + ".zip"), first["issuer"]) == first


def test_interval_relay_never_resends_a_round():
    questions = {
        p["address"]: [t.question for t in suite("sentiment")]
        for p in series()["profiles"]
    }
    namespace = {"agent": MagicMock()}
    namespace["agent"].on_interval.return_value = lambda callback: callback
    exec(probe.relay_code(questions), namespace)  # noqa: S102 - our relay template and local test fixtures only
    state = {}
    store = SimpleNamespace(
        get=state.get, set=state.__setitem__, has=state.__contains__
    )
    ctx = SimpleNamespace(storage=store, send=AsyncMock(), logger=MagicMock())
    for _ in range(5):
        ctx.session = uuid4()
        asyncio.run(namespace["ask"](ctx))
    assert ctx.send.await_count == 9
    assert [call.args[1].content[0].text for call in ctx.send.await_args_list] == [
        q for q in next(iter(questions.values())) for _ in range(3)
    ]
    logs = [{"log_entry": call.args[0]} for call in ctx.logger.info.call_args_list]
    parsed = probe.events(logs, questions)
    assert len({row[2] for row in parsed}) == 3
    assert {row[5] for row in parsed} == {"0", "1", "2"}


def test_leaderboard_keeps_recent_rounds_and_links_sources(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from proof import web

    monkeypatch.setattr(web, "ROOT", tmp_path)
    client = TestClient(web.app)
    assert "No local comparisons" in client.get("/reputation").text
    ids = []
    for index in range(11):
        data = series()
        for batch in data["rounds"]:
            for event in batch["events"]:
                event[3] = (
                    datetime.fromisoformat(event[3]) + timedelta(minutes=index)
                ).isoformat()
        ids.append(reports.save(data, tmp_path)["id"])
    groups = reports.leaderboard(tmp_path)
    assert len(groups) == 1
    assert all(row["stats"]["count"] == 30 for row in groups[0]["agents"])
    html = client.get("/reputation").text
    assert ids[0] not in html
    assert f"/r/{ids[-1]}" in html and "3/3 passed" in html
    assert "English to Spanish" in html
