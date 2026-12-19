"""Bind a recorded answer to one request by sender, session and time."""

from datetime import datetime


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
