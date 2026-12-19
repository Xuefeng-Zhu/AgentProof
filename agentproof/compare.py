"""Recompute a recommendation from the same challenge and every recorded reply."""

import json

from .discovery import ADDRESS, MAX_CANDIDATES
from .plans import Challenge, grade
from .score import collect


def evaluate_match(raw):
    run = json.loads(raw)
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


def summary(report):
    top = report["checks"][0]
    title = (
        f"Recommended · {top['name']}\n{top['address']}"
        if report["recommended"]
        else "No recommendation"
    )
    lines = [
        title,
        report["reason"],
        "Test · " + report["test"]["question"],
        "Reference · " + report["test"]["expected"],
    ]
    if report["test"].get("deadline_ms"):
        lines.append(f"Reply budget · {report['test']['deadline_ms']} ms")
    for c in report["checks"]:
        elapsed = f" · {c['ms'] / 1000:.3f}s" if c["ms"] is not None else ""
        lines.append(f"{c['name']} · {c['verdict']}{elapsed}")
    return "\n".join(lines)
