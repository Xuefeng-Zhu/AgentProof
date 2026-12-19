"""Run a browser workflow or invoice check for a release pipeline."""

import argparse
import json
import sys

from .service import ROOT, Order, check
from .workflow import Workflow, WorkflowError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", choices=["sample", "broken", "staging"])
    parser.add_argument("--url")
    parser.add_argument("--workflow")
    parser.add_argument("--qty", type=int, default=3)
    parser.add_argument("--price", default="24.50")
    args = parser.parse_args()
    try:
        if args.url and args.workflow and not args.target:
            order = Workflow(url=args.url, workflow=args.workflow)
        elif args.target and not (args.url or args.workflow):
            order = Order(target=args.target, qty=args.qty, price=args.price)
        else:
            parser.error("Choose an invoice target or supply both --url and --workflow")
        receipt = check(order)
    except Exception as exc:  # noqa: BLE001 - map provider and local errors to a separate CI status
        print(
            json.dumps(
                {
                    "verdict": "INCONCLUSIVE",
                    "error": str(exc)
                    if isinstance(exc, WorkflowError)
                    else type(exc).__name__,
                }
            ),
            file=sys.stderr,
        )
        return 2
    print(
        json.dumps(
            {"evidence": str(ROOT / (receipt["id"] + ".zip")), **receipt}, indent=2
        )
    )
    return {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}[receipt["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
