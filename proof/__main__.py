"""Run a synthetic invoice check for a release pipeline."""

import argparse
import json
import sys

from .service import ROOT, Order, check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=["sample", "broken", "staging"])
    parser.add_argument("--qty", type=int, default=3)
    parser.add_argument("--price", default="24.50")
    args = parser.parse_args()
    try:
        receipt = check(Order(**vars(args)))
    except Exception as exc:  # noqa: BLE001 - map provider and local errors to a separate CI status
        print(
            json.dumps({"verdict": "INCONCLUSIVE", "error": type(exc).__name__}),
            file=sys.stderr,
        )
        return 2
    print(
        json.dumps(
            {"evidence": str(ROOT / (receipt["id"] + ".zip")), **receipt}, indent=2
        )
    )
    return 0 if receipt["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
