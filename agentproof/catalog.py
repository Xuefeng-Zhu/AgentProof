"""Verified demo archives and shared reputation views."""

from collections import defaultdict
from pathlib import Path

from .reputation import HISTORY_LIMIT, metrics, samples, skill_key

SAMPLE = Path(__file__).resolve().parents[1] / "docs" / "agentproof.zip"
COMPARISON = SAMPLE.with_name("translation.zip")
SERIES = SAMPLE.with_name("translation-v1.zip")
SAMPLE_KEY = "e6f70c9c7d8eab1ddbd9868f04d1e0ccf0efbbf0f09bb67c4e44d93ffd8f0a0e"


def grouped_history(receipts, *, skill=None, addresses=None):
    records = defaultdict(list)
    for prior in receipts:
        key = skill_key(prior["test"])
        if skill is not None and key != skill:
            continue
        for check in prior["checks"]:
            if check["started"] and (
                addresses is None or check["address"] in addresses
            ):
                records[key, check["address"]].append(
                    {
                        "id": prior["id"],
                        "name": check["name"],
                        "created": prior["created"],
                        "samples": samples(check),
                    }
                )
    for (key, address), rows in records.items():
        rows.sort(key=lambda r: (r["created"], r["id"]), reverse=True)
        yield key, address, rows[:HISTORY_LIMIT]


def rankings(receipts):
    groups = defaultdict(list)
    for key, addr, rows in grouped_history(receipts):
        stats = metrics([point for row in rows for point in row["samples"]])
        groups[key].append(
            {"name": rows[0]["name"], "address": addr, "runs": rows, "stats": stats}
        )
    result = []
    for key, agents in groups.items():
        query, variant, _mode, source, deadline = key
        agents.sort(key=lambda a: (-a["stats"]["score"], a["address"]))
        result.append(
            {
                "query": query,
                "variant": variant,
                "source": source,
                "deadline": deadline,
                "agents": agents,
                "latest": max(a["runs"][0]["created"] for a in agents),
            }
        )
    return sorted(result, key=lambda g: g["latest"], reverse=True)
