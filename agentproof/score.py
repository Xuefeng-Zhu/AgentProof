"""Bind a recorded answer to one request by sender, session and time."""

from datetime import datetime

from .discovery import ADDRESS, MAX_CANDIDATES
from .plans import Challenge, grade


def collect(run, targets, assess):
    checks = []
    for address, name in targets.items():
        events = [e for e in run["events"] if e[1] == address]
        requests = [e for e in events if e[0] == "request"]
        result = {
            "address": address,
            "name": name,
            "question": run["questions"][address],
            "verdict": "INCONCLUSIVE",
            "reason": "No unique matching answer.",
            "answer": "",
            "ack": False,
            "ms": None,
            "started": None,
        }
        checks.append(result)
        if len(requests) != 1:
            continue
        _, _, session, begin, msg_id = requests[0]
        result["started"] = begin
        related = [e for e in events if e[2] == session and e[3] >= begin]
        result["ack"] = any(e[0] == "ack" and e[4] == msg_id for e in related)
        replies = [e for e in related if e[0] == "reply"]
        if len(replies) != 1:
            continue
        reply = replies[0]
        result["answer"] = reply[4]
        result["ms"] = round(
            (
                datetime.fromisoformat(reply[3]) - datetime.fromisoformat(begin)
            ).total_seconds()
            * 1000
        )
        result["verdict"], result["reason"] = assess(address, reply[4])
    return checks


def evaluate_single(run):
    test = Challenge.model_validate(run["test"])
    targets = {p["address"]: p["name"] for p in run["profiles"]}
    if not (
        2 <= len(targets) <= MAX_CANDIDATES
        and len(targets) == len(run["profiles"])
        and all(ADDRESS.fullmatch(a) for a in targets)
        and run["questions"] == {a: test.question for a in targets}
    ):
        raise ValueError("Expected distinct candidates and a shared task")
    checks = collect(run, targets, lambda _, text: grade(test, text))
    if test.deadline_ms:
        for c in checks:
            if c["verdict"] == "PASS" and c["ms"] > test.deadline_ms:
                c.update(
                    verdict="FAIL",
                    reason=f"Correct but over the {test.deadline_ms} ms limit.",
                )
    priority = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}
    checks.sort(
        key=lambda c: (
            priority[c["verdict"]],
            c["ms"] if c["ms"] is not None else float("inf"),
            c["address"],
        )
    )
    winners = [c for c in checks if c["verdict"] == "PASS"]
    top = winners[0]["address"] if winners else None
    if len(winners) > 1:
        reason = f"Fastest of {len(winners)} matching replies."
    elif winners:
        reason = (
            "Only this agent met the answer and time requirements."
            if test.deadline_ms
            else "Only this agent matched the reference."
        )
    else:
        reason = (
            "No candidate met the answer and time requirements."
            if test.deadline_ms
            else "No candidate matched the reference. Try another test."
        )
    return {
        "checks": checks,
        "test": test.model_dump(exclude_none=True),
        "recommended": top,
        "reason": reason,
        "verdict": "PASS"
        if winners
        else "INCONCLUSIVE"
        if any(c["verdict"] == "INCONCLUSIVE" for c in checks)
        else "FAIL",
    }
