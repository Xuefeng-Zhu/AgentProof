"""Select distinct, currently registered chat agents from public Agentverse search."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import httpx

from .plans import MatchError

PUBLIC = "https://agentverse.ai/v1"
ADDRESS = re.compile("agent1[qpzry9x8gf2tvdw0s3jn54khce6mua7l]{59}")
MAX_CANDIDATES = 3


def search(client, query):
    r = client.post(
        PUBLIC + "/search/agents",
        json={
            "search_text": query,
            "filters": {"state": ["active"], "agent_type": ["hosted"]},
            "limit": 50,
        },
    )
    r.raise_for_status()
    return r.json()["agents"]


def eligible(row):
    if not (
        row.get("type") == "hosted"
        and row.get("status") == "active"
        and row.get("is_effectful") is False
        and not row.get("unresponsive")
        and row.get("name")
        and ADDRESS.fullmatch(row.get("address", ""))
    ):
        return False
    protocols = row.get("protocols") or []
    if any("payment" in p["name"].lower() for p in protocols):
        return False
    description = (row.get("readme") or "").casefold()
    if re.search(
        r"pay-per-job|\bx402\b|\d+\s*fet\b|payment required|paid only", description
    ):
        return False
    return any(
        p["name"] == "AgentChatProtocol" and p["version"] == "0.3.0" for p in protocols
    )


# Match explicit skills in the profile introduction. Common words such as
# "data" and "text" also occur in protocol examples for unrelated agents.
SKILLS = {
    "language translator": r"\b(?:translat\w*|multilingual|traducci\w*)\b",
    "order data extraction": r"\b(?:order|invoice|receipt)s?\b.{0,80}\b(?:extract\w*|pars\w*|json)\b|\b(?:extract\w*|pars\w*)\b.{0,80}\b(?:order|invoice|receipt)s?\b|\btext to json\b",
    "text summarization": r"\b(?:summari[sz]\w*|summaries|summary)\b",
    "sentiment analysis": r"\bsentiment\b",
    "word count": r"\b(?:word count\w*|counts? words)\b",
    "sorting numbers": r"\b(?:sort(?:ing)? (?:numbers|lists|arrays)|number sort\w*)\b",
    "prime numbers": r"\bprime numbers?\b",
    "temperature conversion": r"\b(?:temperature conver\w*|unit conver\w*)\b",
    "math calculator": r"\b(?:arithmetic|mathematics|math calculator|math solver|multiplication|mathematical expressions)\b",
}


def relevance(row, query):
    name = row["name"].casefold()
    readme = re.sub(r"!\[.*?\]\(.*?\)", "", (row.get("readme") or "")[:2000])
    intro = ((row.get("description") or "") + " " + readme).casefold()[:450]
    text = name + " " + intro
    if re.search(
        r"\b(?:tts|text.to.speech|audio generation|voice translation|supervisor / director)\b",
        text,
    ):
        return 0
    pattern = SKILLS.get(query, re.escape(query.casefold()))
    if re.search(pattern, name):
        return 3
    if re.search(pattern, intro):
        return 2
    return int(bool(re.search(r"\bgeneral.purpose\b|\b(?:ai|chat) assistant\b", text)))


def registered(client, row):
    try:
        address = row["address"]
        chat = next(
            p
            for p in row["protocols"]
            if p["name"] == "AgentChatProtocol" and p["version"] == "0.3.0"
        )
        r = client.get(PUBLIC + "/almanac/agents/" + address)
        r.raise_for_status()
        info = r.json()
        if (
            info["address"] == address
            and info["type"] == "hosted"
            and info["status"] == "active"
            and datetime.fromisoformat(info["expiry"]) > datetime.now(UTC)
            and chat["digest"].removeprefix("proto:") in info["protocols"]
            and any(ep["url"] == PUBLIC + "/hosting/submit" for ep in info["endpoints"])
        ):
            return {
                "name": row["name"][:100],
                "address": address,
                "protocol": chat["version"],
                "expiry": info["expiry"],
            }
    except (KeyError, ValueError, TypeError, httpx.HTTPError):
        pass
    return None


def discover(client, query):
    seen = set()
    owners = set()
    profiles = []
    for term in (query, "general purpose AI assistant"):
        rows = search(client, term)
        ranked = []
        for item in rows:
            if not eligible(item) or item["address"] in seen:
                continue
            seen.add(item["address"])
            score = relevance(item, query)
            if score:
                ranked.append((score, item))
        ranked.sort(key=lambda x: -x[0])
        with ThreadPoolExecutor(max_workers=4) as pool:
            for start in (0, 4):
                batch = ranked[start : start + 4]
                for (score, item), profile in zip(
                    batch,
                    pool.map(
                        registered, [client] * len(batch), [row for _, row in batch]
                    ),
                    strict=True,
                ):
                    owner = item.get("owner") or item["address"]
                    if profile and owner not in owners:
                        owners.add(owner)
                        profiles.append(
                            {**profile, "match": "skill" if score > 1 else "general"}
                        )
                    if len(profiles) == MAX_CANDIDATES:
                        return profiles
        if len(profiles) >= 2:
            return profiles
    raise MatchError(
        "Fewer than two compatible agents are registered for this task. No tests sent."
    )
