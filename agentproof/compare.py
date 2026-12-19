"""Recompute a recommendation from the same challenge and every recorded reply."""

import json

from .reputation import describe, evaluate_series
from .score import evaluate_single


def evaluate_match(raw):
    run = json.loads(raw)
    if "rounds" in run:
        return evaluate_series(run)
    return evaluate_single(run)


def summary(report):
    if "tests" in report:
        return describe(report)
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
