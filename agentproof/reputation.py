"""Versioned, deterministic scoring over a current series and its frozen history."""

import re
from statistics import mean, median, pstdev

from .plans import ROUNDS, Challenge, MatchError
from .score import evaluate_single

HISTORY_LIMIT = 10


def skill_key(test):
    """Keep incompatible tasks, language directions and time limits separate."""
    query = test["query"]
    question = test["question"]
    variant = ""
    if test["mode"] == "translation":
        variant = question.split('" from ')[-1].split(".")[0]
    elif query == "temperature conversion":
        variant = question.split(" degrees ")[-1].split(".")[0]
    elif query == "sorting numbers":
        variant = "descending" if "descending" in question else "ascending"
    elif query == "math calculator":
        operands = re.search(r"(\d+) times (\d+)", question)
        variant = "square" if operands and operands[1] == operands[2] else "multiply"
    return query, variant, test["mode"], test["source"], test.get("deadline_ms")


def samples(check):
    # Never fold previously blended scores back into the historical input.
    return [
        [item["verdict"] == "PASS", item["ms"]] for item in check.get("rounds", [check])
    ]


def metrics(points):
    count = len(points)
    passed = [ms for ok, ms in points if ok]
    answered = [ms for _, ms in points if ms is not None]
    accuracy = len(passed) / count
    latency = median(passed) if passed else None
    speed = 5000 / (5000 + latency) if passed else 0
    # Reward availability and low relative variation in response time.
    stability = 0
    if answered:
        variation = pstdev(answered) / max(1, mean(answered))
        stability = (len(answered) / count) / (1 + variation)
    return {
        "count": count,
        "passed": len(passed),
        "answered": len(answered),
        "accuracy": round(accuracy * 100, 1),
        "median_ms": latency,
        "speed": round(speed * 100, 1),
        "stability": round(stability * 100, 1),
        "score": round(60 * accuracy + 20 * speed + 20 * stability, 2),
    }


def aggregate(profile, rounds, prior):
    current = metrics(samples({"rounds": rounds}))
    old = [point for record in prior for point in record["samples"]]
    past = metrics(old) if old else None
    weight = min(0.30, len(old) / (len(old) + 6))
    score = current["score"]
    if past:
        score = round((1 - weight) * score + weight * past["score"], 2)
    passed = current["passed"]
    uncertain = sum(item["verdict"] == "INCONCLUSIVE" for item in rounds)
    required = len(rounds) // 2 + 1
    verdict = (
        "PASS"
        if passed >= required
        else "INCONCLUSIVE"
        if passed + uncertain >= required
        else "FAIL"
    )
    return {
        "name": profile["name"],
        "address": profile["address"],
        "match": profile["match"],
        "rounds": rounds,
        "started": rounds[0]["started"],
        "verdict": verdict,
        "current": current,
        "history": past,
        "history_weight": round(100 * weight, 1),
        "prior_runs": prior,
        "score": score,
    }


def evaluate_series(run):
    rounds = run["rounds"]
    if len(rounds) != ROUNDS or run["version"] != 2:
        raise ValueError("Expected a three-round comparison")
    tests = [
        Challenge.model_validate(r["test"]).model_dump(exclude_none=True)
        for r in rounds
    ]
    if (
        len({skill_key(t) for t in tests}) != 1
        or len({" ".join(t["question"].casefold().split()) for t in tests}) != ROUNDS
    ):
        raise ValueError("Expected distinct questions testing one skill")
    results = {p["address"]: [] for p in run["profiles"]}
    sessions = set()
    for r in rounds:
        requests = [e for e in r["events"] if e[0] == "request"]
        ids = {e[2] for e in requests}
        if (
            len(ids) != 1
            or ids & sessions
            or len(requests) != len(results)
            or {e[1] for e in requests} != set(results)
        ):
            raise MatchError(
                "Missing or ambiguous round dispatch. No reputation update."
            )
        sessions.update(ids)
        result = evaluate_single({**r, "profiles": run["profiles"]})
        for item in result["checks"]:
            results[item["address"]].append(item)
    checks = []
    for p in run["profiles"]:
        addr = p["address"]
        prior = run["history"].get(addr, [])
        if len(prior) > HISTORY_LIMIT or len({entry["id"] for entry in prior}) != len(
            prior
        ):
            raise ValueError("Duplicate or excessive history")
        checks.append(aggregate(p, results[addr], prior))
    checks.sort(
        key=lambda x: (
            x["verdict"] != "PASS",
            -x["score"],
            -x["current"]["passed"],
            x["address"],
        )
    )
    winner = checks[0] if checks[0]["verdict"] == "PASS" else None
    reason = (
        "Highest score among agents passing at least two rounds."
        if winner
        else "No candidate passed at least two rounds."
    )
    return {
        "version": 2,
        "checks": checks,
        "test": tests[0],
        "tests": tests,
        "recommended": winner["address"] if winner else None,
        "reason": reason,
        "verdict": "PASS"
        if winner
        else "INCONCLUSIVE"
        if any(c["verdict"] == "INCONCLUSIVE" for c in checks)
        else "FAIL",
    }


def describe(report):
    top = report["checks"][0]
    title = (
        f"Recommended · {top['name']}\n{top['address']}"
        if report["recommended"]
        else "No recommendation"
    )
    lines = [title, report["reason"], "Three rounds · " + report["test"]["query"]]
    for c in report["checks"]:
        now = c["current"]
        past = c["history"]
        time = f"{now['median_ms'] / 1000:.3f}s" if now["passed"] else "—"
        history = (
            f"{past['score']:.1f} over {past['count']} prior tests"
            if past
            else "no prior tests"
        )
        lines.append(
            f"{c['name']} · {c['score']:.2f}/100 · {now['passed']}/3 passed · median {time} · stability {now['stability']}% · {history}"
        )
    return "\n".join(lines)
