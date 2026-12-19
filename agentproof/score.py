"""Offline checks for a recorded Agentverse run. ACK alone never counts as success."""

import json
import re
from datetime import datetime
from math import isqrt

SQUARE = "agent1qwupthvvdng4dpj53sl9wte7mvvrwql7aj27qcn7zmy5smequsefwzdcwfg"
PRIMES = "agent1qf82pzf9d0fc724etlftvrpxdv73uxpd6psn2ksew0ekhugtuucd600eczf"
TARGETS = {SQUARE: "Number Squarer", PRIMES: "Prime Number Generator"}


def messages(number):
    if type(number) is not int or not 2 <= number <= 999:
        raise ValueError("Choose a whole number from 2 through 999.")
    return {
        SQUARE: f"What is {number} squared?",
        PRIMES: "Generate all prime numbers up to 100",
    }


def grade(address, number, text):
    if address == SQUARE:
        expected = number * number
        m = re.fullmatch(
            rf"(?:The square of {number} is |{number}(?:²|\^2)\s*=\s*)?(-?\d+)\.?",
            text.strip(),
            re.IGNORECASE,
        )
        if not m:
            return "INCONCLUSIVE", "Unrecognized square response."
        actual = int(m[1])
        if actual != expected:
            return "FAIL", f"Expected {expected}, received {actual}."
        return "PASS", f"{number} × {number} = {expected:,}"
    if address != PRIMES:
        raise ValueError("Unknown test")
    want = [n for n in range(2, 101) if all(n % d for d in range(2, isqrt(n) + 1))]
    m = re.fullmatch(
        r"(?:Prime numbers up to (\d+):\s*)?(\d+(?:\s*,\s*\d+)*)\.?",
        text.strip(),
        re.IGNORECASE,
    )
    if not m:
        return "INCONCLUSIVE", "Unrecognized prime list."
    actual = [int(n) for n in m[2].split(",")]
    extra = [n for n in actual if n > 100]
    if extra:
        return (
            "FAIL",
            f"{len(extra)} out of range · {len(actual)} returned, {len(want)} expected",
        )
    if sorted(actual) != want or (m[1] and int(m[1]) != 100):
        return "FAIL", "The list or stated limit differs from the requested set."
    return "PASS", "All 25 primes match."


def evaluate_run(raw):
    run = json.loads(raw)
    number = run["number"]
    if run["questions"] != messages(number) or [
        p["address"] for p in run["profiles"]
    ] != list(TARGETS):
        raise ValueError("Unexpected benchmark tasks")
    checks = []
    for address, name in TARGETS.items():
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
        result["verdict"], result["reason"] = grade(address, number, reply[4])
    states = {c["verdict"] for c in checks}
    return {
        "checks": checks,
        "verdict": "FAIL"
        if "FAIL" in states
        else "INCONCLUSIVE"
        if "INCONCLUSIVE" in states
        else "PASS",
    }


def summarize(report):
    lines = ["AgentProof · recorded run " + report["created"]]
    for c in report["checks"]:
        elapsed = f" · {c['ms'] / 1000:.2f}s" if c["ms"] is not None else ""
        lines.append(
            f"{c['name']} · {c['verdict']}{elapsed} · {c['question']} · {c['reason']}"
        )
    return "\n".join(lines)
