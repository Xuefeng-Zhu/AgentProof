import json
import logging
import os
from pathlib import Path
from threading import BoundedSemaphore
from zipfile import BadZipFile, ZipFile

import httpx
from cryptography.exceptions import InvalidSignature
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from agentproof import probe
from agentproof.plans import MatchError, Need
from agentproof.reports import (
    COMPARISON,
    SAMPLE,
    SAMPLE_KEY,
    SERIES,
    latest,
    leaderboard,
)

from .evidence import key_for, verify
from .service import ROOT, Order, check
from .workflow import Workflow, WorkflowError

HERE = Path(__file__).parent
app = FastAPI(title="AgentProof", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")
slots = BoundedSemaphore(2)
match_slot = BoundedSemaphore(1)


def issuer():
    ROOT.mkdir(parents=True, exist_ok=True)
    return key_for(ROOT).public_key().public_bytes_raw().hex()


def bundle(rid):
    if len(rid) != 24 or any(c not in "0123456789abcdef" for c in rid):
        raise HTTPException(404)
    path = ROOT / (rid + ".zip")
    try:
        if not path.is_file():
            for archive in (SERIES, COMPARISON, SAMPLE):
                sample = verify(archive, SAMPLE_KEY)
                if sample["id"] == rid:
                    return archive, sample
            raise HTTPException(404)
        return path, verify(path, issuer())
    except (BadZipFile, InvalidSignature, ValueError, KeyError, OSError):
        raise HTTPException(409, "Unable to verify this evidence bundle.")


def local_runs(request):
    return (
        os.getenv("PROOF_WEB_RUNS") == "1"
        and request.client
        and request.client.host in {"127.0.0.1", "::1"}
        and request.url.hostname in {"127.0.0.1", "localhost", "::1"}
    )


def render(request, receipt=None, *, home=False):
    target = receipt["job"]["target"] if receipt else "browser"
    matches = {}
    if target == "comparison":
        path = ROOT / (receipt["id"] + ".zip")
        with ZipFile(path if path.is_file() else bundle(receipt["id"])[0]) as archive:
            matches = {
                p["address"]: p["match"]
                for p in json.loads(archive.read("exchange.json"))["profiles"]
            }
    return templates.TemplateResponse(
        request=request,
        name={"comparison": "match.html", "agentproof": "agents.html"}.get(
            target, "index.html"
        ),
        context={
            "r": receipt,
            "matches": matches,
            "home": home,
            "local": local_runs(request),
            "live": bool(os.getenv("AGENTVERSE_API_KEY")),
            "model": bool(os.getenv("NEBIUS_API_KEY") and os.getenv("NEBIUS_MODEL_ID")),
            "backend": os.getenv("PROOF_BACKEND", "local"),
            "can_run": os.getenv("PROOF_WEB_RUNS", "0") == "1",
            "staging": bool(os.getenv("PROOF_STAGING_URL")),
        },
    )


@app.get("/")
def home(request: Request):
    try:
        receipt = latest(ROOT)
    except (BadZipFile, InvalidSignature, ValueError, KeyError, OSError):
        raise HTTPException(409, "Unable to verify the recorded benchmark.")
    if receipt["job"]["target"] == "agentproof":
        receipt = verify(SERIES, SAMPLE_KEY)
    return render(request, receipt, home=True)


@app.post("/comparisons")
def compare(request: Request, order: Need, preview: bool = False):
    if not local_runs(request) or request.headers.get("origin") != str(
        request.base_url
    ).rstrip("/"):
        raise HTTPException(403, "Run comparisons from the local viewer.")
    if not match_slot.acquire(blocking=False):
        raise HTTPException(429, "A comparison is already in progress.")
    try:
        if preview:
            tests, profiles = probe.shortlist(order.need)
            return {"tests": tests, "profiles": profiles}
        receipt = probe.run(order.need, ROOT)
        return {"url": "/r/" + receipt["id"]}
    except MatchError as exc:
        raise HTTPException(422, str(exc))
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in {401, 403}:
            raise HTTPException(
                503, "Agentverse denied access. Check the hosting key and its expiry."
            )
        raise HTTPException(
            503,
            "Agentverse could not complete this comparison. Check the local relay log.",
        )
    except (httpx.HTTPError, OSError, ValueError, KeyError, RuntimeError) as exc:
        logging.getLogger(__name__).warning(
            "Agent comparison incomplete (%s)", type(exc).__name__
        )
        raise HTTPException(
            503, "Comparison incomplete. Check the relay log and verify cleanup."
        )
    finally:
        match_slot.release()


@app.get("/reputation")
def reputation(request: Request):
    return templates.TemplateResponse(
        request=request, name="reputation.html", context={"groups": leaderboard(ROOT)}
    )


@app.get("/browser")
def browser(request: Request):
    return render(request)


@app.get("/r/{rid}")
def report(request: Request, rid: str):
    return render(request, bundle(rid)[1])


@app.get("/r/{rid}/{name}")
def artifact(rid: str, name: str):
    path, receipt = bundle(rid)
    if name == "evidence.zip":
        return FileResponse(path, filename=f"proof-{rid}.zip")
    types = {
        "before.jpg": "image/jpeg",
        "after.jpg": "image/jpeg",
        "exchange.json": "application/json",
        "trace.json": "application/json",
        "form.png": "image/png",
        "receipt.json": "application/json",
        "invoice.pdf": "application/pdf",
    }
    if name not in types or (name != "receipt.json" and name not in receipt["sha256"]):
        raise HTTPException(404)
    with ZipFile(path) as z:
        return Response(
            z.read(name),
            media_type=types[name],
            headers={"Content-Disposition": "attachment"}
            if name == "invoice.pdf"
            else {},
        )


@app.get("/issuer")
def public_key():
    return Response(issuer(), media_type="text/plain")


@app.post("/runs")
def start(order: Workflow | Order):
    if os.getenv("PROOF_WEB_RUNS", "0") != "1":
        raise HTTPException(403, "Web runs disabled.")
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Both browsers are busy. Try again shortly.")
    try:
        receipt = check(order)
        return {"url": "/r/" + receipt["id"]}
    except WorkflowError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - keep provider errors out of the HTTP response
        logging.getLogger(__name__).warning("Run incomplete (%s)", type(exc).__name__)
        raise HTTPException(
            503, "Run incomplete. Check the browser and target configuration."
        )
    finally:
        slots.release()
