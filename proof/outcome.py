"""Reconstruct a workflow verdict from the signed plan and observations."""

import json


def matches(step, observed):
    op = step["action"]
    if op in {"visible", "absent"}:
        return observed == op
    if op in {"url", "title", "download"}:
        return step["target"].casefold() in observed.casefold()
    if op == "value":
        return step["value"] == observed
    return observed is None


def inspect_trace(raw, job):
    rows = json.loads(raw)
    steps = job["steps"]
    if not rows or len(rows) > len(steps):
        raise ValueError("Incorrect trace length")
    checks = []
    verdict = "PASS"
    reason = "All steps completed."
    for i, (step, row) in enumerate(zip(steps, rows, strict=False), start=1):
        op, name, value = step["action"], step["target"], step["value"]
        if verdict != "PASS":
            raise ValueError("Unexpected steps after a stop")
        if row["error"]:
            verdict = "INCONCLUSIVE"
            reason = f"Step {i} could not run."
        elif not matches(step, row["observed"]):
            verdict = "FAIL"
            reason = f"Step {i} did not match."
        expected = f"{name} → {value}" if value else name
        actual = row["error"] or (
            row["observed"] if row["observed"] is not None else "Completed"
        )
        checks.append(
            {
                "field": op,
                "expected": expected,
                "actual": actual or "No result",
                "ok": verdict == "PASS",
                "ms": row["ms"],
            }
        )
    if verdict == "PASS" and len(rows) != len(steps):
        raise ValueError("Incomplete trace")
    return {"verdict": verdict, "reason": reason, "checks": checks}
