"""Public release. Only published evidence and directory reads are available."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZipFile

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import proof
from agentproof.audit import reviewed, summary, verify_audit
from agentproof.catalog import COMPARISON, SAMPLE_KEY, SERIES, rankings
from agentproof.discovery import PUBLIC, discover
from agentproof.plans import MatchError, Need, suite
from agentproof.reputation import evaluate_series, skill_key
from proof.evidence import verify

BASE = Path(proof.__file__).resolve().parent
CHAT_URL = "https://asi1.ai/ai/agent1qwm27p9xknxknzzzektgl3dxcnm5y8wvpjymgg90kxcxmfx9dzu0x2kfd6k"
app = FastAPI(openapi_url=None)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
templates = Jinja2Templates(directory=BASE / "templates")
reports = {verify(p, SAMPLE_KEY)["id"]: p for p in (SERIES, COMPARISON)}
record = verify(SERIES, SAMPLE_KEY)
audit_path = SERIES.with_name("review.json")
audit = verify_audit(audit_path, record)
groups = rankings([record, verify(COMPARISON, SAMPLE_KEY)])


def view(request, path, home=False):
    r = verify(path, SAMPLE_KEY)
    with ZipFile(path) as z:
        matches = {
            p["address"]: p["match"]
            for p in json.loads(z.read("exchange.json"))["profiles"]
        }
    return templates.TemplateResponse(
        request=request,
        name="match.html",
        context={
            "r": r,
            "matches": matches,
            "public": True,
            "home": home,
            "chat_url": CHAT_URL,
            "review": audit if path == SERIES else None,
            "deadlines": deadlines if path == SERIES else None,
            "review_rows": reviewed(record, audit["nebius"]["labels"])
            if path == SERIES
            else [],
        },
    )


@app.get("/")
def home(request: Request):
    return view(request, SERIES, True)


@app.get("/review.json")
def signed_review():
    return FileResponse(audit_path, media_type="application/json")


@app.get("/reputation")
def history(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="reputation.html",
        context={"groups": groups, "public": True},
    )


@app.get("/r/{rid}")
def report(request: Request, rid: str):
    if rid not in reports:
        raise HTTPException(404)
    return view(request, reports[rid])


@app.get("/r/{rid}/{file}")
def evidence(rid: str, file: str):
    if rid not in reports:
        raise HTTPException(404)
    if file == "evidence.zip":
        return FileResponse(reports[rid], filename=rid + ".zip")
    if file not in ("exchange.json", "receipt.json"):
        raise HTTPException(404)
    with ZipFile(reports[rid]) as z:
        return Response(z.read(file), media_type="application/json")


def replay(test):
    if skill_key(test)[:-1] != skill_key(record["test"])[:-1]:
        return None
    if not test.get("deadline_ms"):
        return record
    with ZipFile(SERIES) as z:
        run = json.loads(z.read("exchange.json"))
    # Changed constraints are a new comparison. Never mix in unrestricted history.
    run["history"] = {}
    for row in run["rounds"]:
        row["test"]["deadline_ms"] = test["deadline_ms"]
    return evaluate_series(run)


def closest_candidate(rows):
    # First minimize the shortfall, then keep the existing ranking as tiebreaker.
    return max(rows, key=lambda c: (c["current"]["passed"], c["score"]))


def compare_deadlines(short, long):
    """Match the same agents across replays even when their rank changes."""
    by_address = {c["address"]: c for c in long["checks"]}
    rows = []
    for c in short["checks"]:
        other = by_address[c["address"]]
        rows.append(
            {
                "name": c["name"],
                "four": c["current"]["passed"],
                "five": other["current"]["passed"],
                "four_score": c["score"],
                "five_score": other["score"],
                "wins_four": c["address"] == short["recommended"],
                "wins_five": c["address"] == long["recommended"],
            }
        )
    return {
        "rows": rows,
        "closest": closest_candidate(short["checks"])["name"]
        if not short["recommended"]
        else None,
        "winner": long["checks"][0]["name"] if long["recommended"] else None,
    }


# Both views use the same signed replies, scoring rules and empty history.
examples = {ms: replay({**record["test"], "deadline_ms": ms}) for ms in (4000, 5000)}
deadlines = compare_deadlines(examples[4000], examples[5000])


def no_pick(rows, limit):
    closest = closest_candidate(rows)
    passes = closest["current"]["passed"]
    budget = f" at {limit / 1000:g}s" if limit else ""
    title = f"No recommendation{budget} · {closest['name']} came closest ({passes}/3)"
    rule = "An agent needs 2/3 correct replies within the time limit."
    if sum(c["current"]["passed"] == passes for c in rows) > 1:
        rule += " Score breaks the tie on passes."
    if limit and limit < 5000 and examples[5000]["recommended"]:
        rule += " Try 5 seconds per reply."
    return [title, rule]


def inline_comparison():
    """Compact text for chat clients without the web viewer's table."""
    yield "Recorded passes and scores · 4s | 5s"
    for item in deadlines["rows"]:
        yield (
            f"{item['name']} · {item['four']}/3 ({item['four_score']:.2f})"
            f" | {item['five']}/3 ({item['five_score']:.2f})"
        )
    outcomes = [
        f"{ms // 1000}s "
        + (report["checks"][0]["name"] if report["recommended"] else "no pick")
        for ms, report in examples.items()
    ]
    yield "Recorded winner · " + " | ".join(outcomes)


def lookup(need, *, inline_passes=True):
    command = need.strip().casefold().rstrip(".?!。？")
    if command in {
        "audit translations",
        "review translations",
        "check translation evidence",
        "复核译文",
        "复核翻译",
        "audit translations in agentproof",
    }:
        return summary(audit, record)
    if command in {
        "compare 4s and 5s",
        "compare 4s vs 5s",
        "对比4秒和5秒",
    }:
        need = "Translate English to Spanish within 4 seconds"
    tests = suite(need)
    test = tests[0].model_dump(exclude_none=True)
    limit = test.get("deadline_ms")
    scored = replay(test)
    with httpx.Client(timeout=3) as client:
        if scored:
            winner = scored["recommended"]
            rows = scored["checks"]
            lines = []
            if winner:
                status = client.get(PUBLIC + "/almanac/agents/" + winner)
                status.raise_for_status()
                info = status.json()
                active = (
                    info.get("address") == winner
                    and info.get("status") == "active"
                    and datetime.fromisoformat(info["expiry"]) > datetime.now(UTC)
                )
                lines.append(
                    (
                        "Recommended · "
                        if active
                        else "Recorded winner · currently inactive · "
                    )
                    + rows[0]["name"]
                )
                lines.append(
                    "Live Almanac check · " + ("active" if active else "inactive")
                )
                lines.append(
                    "https://agentverse.ai/agents/details/" + winner + "/profile"
                )
            else:
                lines.extend(no_pick(rows, limit))
            if winner and limit:
                lines.append(
                    "An agent needs 2/3 correct replies within the time limit."
                )
            lines.append(
                "English → Spanish · three recorded rounds · " + record["created"][:10]
            )
            lines.append(
                f"Replay with {limit} ms per reply · prior scores excluded"
                if limit
                else "Signed result · includes one prior test per agent"
            )
            if limit and inline_passes:
                lines.extend(inline_comparison())
                lines.append(f"Scores at {limit / 1000:g}s per reply")
            for c in rows:
                s = c["current"]
                timing = (
                    f" · {s['median_ms'] / 1000:.3f}s median" if s["passed"] else ""
                )
                lines.append(
                    f"{c['name']} · {s['passed']}/3 · {c['score']:.2f}/100{timing} · {s['stability']}% stability"
                )
            lines.append(
                "Weights · accuracy 60%, speed 20%, stability 20%. No new probes."
            )
            lines.append(summary(audit, record).splitlines()[0])
            lines.append("Type 'audit translations' for model timing and evidence.")
        else:
            candidates = discover(client, test["query"])
            lines = [
                "Live Agentverse shortlist · " + test["query"],
                "No matching benchmark yet. These candidates are untested.",
            ]
            for p in candidates:
                lines.append(
                    p["name"]
                    + " · "
                    + p["match"]
                    + " · https://agentverse.ai/agents/details/"
                    + p["address"]
                    + "/profile"
                )
            lines.append("Proposed tests · no messages sent")
            lines.extend(t.question for t in tests)
        return "\n".join(lines)


@app.post("/comparisons")
async def compare(order: Need, preview: bool = True, inline_passes: bool = True):
    if not preview:
        raise HTTPException(403, "Public comparisons are read-only.")
    try:
        return {
            "answer": await asyncio.wait_for(
                asyncio.to_thread(lookup, order.need, inline_passes=inline_passes),
                timeout=9,
            )
        }
    except MatchError as exc:
        raise HTTPException(422, str(exc).split(" Configure Nebius")[0]) from exc
    except (TimeoutError, httpx.HTTPError, ValueError, KeyError) as exc:
        raise HTTPException(
            503, "Live lookup unavailable. Try again or open the signed report."
        ) from exc
