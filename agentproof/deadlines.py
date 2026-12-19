"""Standalone Luxor guest. Input is data only. No installs or network required."""

import json
import sys


def thresholds(rows):
    """Count replies accepted by both checks at each observed deadline."""
    limits = sorted({4000, 5000} | {r["ms"] for r in rows})
    output = []
    for name in sorted({r["name"] for r in rows}):
        times = sorted(
            r["ms"]
            for r in rows
            if r["name"] == name and r["reference_ok"] and r["meaning_ok"]
        )
        output.append(
            {
                "name": name,
                "minimum_ms": times[1] if len(times) >= 2 else None,
                "passes": {str(t): sum(ms <= t for ms in times) for t in limits},
            }
        )
    return output


if __name__ == "__main__":
    print(json.dumps(thresholds(json.load(sys.stdin))))
