"""Turn a user's test description into a bounded list of browser operations."""

import os
import re
from time import monotonic
from typing import Literal, Self

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .network import validate_url


class WorkflowError(ValueError):
    """A message safe to return to the person describing a test."""


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    url: str = Field(min_length=1, max_length=2048)
    workflow: str = Field(min_length=1, max_length=1500)


ASSERTIONS = {"visible", "absent", "url", "title", "value", "download"}


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    action: Literal[
        "click",
        "add",
        "fill",
        "select",
        "check",
        "uncheck",
        "press",
        "search",
        "visible",
        "absent",
        "url",
        "title",
        "value",
        "download",
    ]
    target: str = Field(min_length=1, max_length=240)
    value: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def valid(self) -> Self:
        if bool(self.value) != (self.action in ("fill", "select", "value")):
            raise ValueError("Unexpected or missing value")
        if self.action == "press" and self.target not in {
            "Enter",
            "Tab",
            "Escape",
            "ArrowDown",
            "ArrowUp",
            "Space",
        }:
            raise ValueError("Unsupported key")
        return self


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[Step] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def ends_in_check(self) -> Self:
        if self.steps[-1].action not in ASSERTIONS:
            raise ValueError("Missing expected result")
        return self


GUIDE = (
    "Describe the controls and the expected result. For example: "
    'Enter "Oats" in "New task", click "Add", then verify "Oats" is visible.'
)
PROMPT = """Translate a browser test into JSON {"steps":[{"action":"click","target":"Add"},{"action":"visible","target":"Added"}]}.
The URL is opened automatically. Use at most 12 steps. Use visible names, never code or selectors.
Actions: click/check/uncheck (target=control name); fill/select (target=field label,value=text);
search (target=query, includes Enter); press (target=Enter, Tab, Escape, Space, ArrowDown or ArrowUp).
Assertions: visible/absent (target=literal rendered text), title/url (target=substring), value (target=label,value=expected field contents),
download (target=filename substring). Include all requested checks. End with an assertion of the user's observable outcome.
Use only values and actions supported by the user's request. No new destinations, purchases, sending messages, account actions, credentials, or destructive operations.
For vague or unsupported tasks return {"steps":[]}."""


def clean(s):
    return s.strip().strip("\"'").strip()


def instruction(s):
    def match(pattern):
        return re.fullmatch(pattern, s, flags=re.IGNORECASE)

    if m := match(
        r"(?:add|create) (?:a |an )?(?:new )?(?:task|to-?do|item)(?: named| called| titled)? (.+)"
    ):
        return Step(action="add", target=clean(m[1]))
    if m := match(
        r"(?:enter|type|put|input) (.+?) (?:in(?:to)?|to) (?:the )?(.+?)(?: field| box)?"
    ):
        return Step(action="fill", target=clean(m[2]), value=clean(m[1]))
    if m := match(r"(?:fill(?: in)?|set) (?:the )?(.+?)(?: field)? (?:with|to) (.+)"):
        return Step(action="fill", target=clean(m[1]), value=clean(m[2]))
    if m := match(
        r"(?:choose|select) (.+?) (?:from|in|for) (?:the )?(.+?)(?: dropdown)?"
    ):
        return Step(action="select", target=clean(m[2]), value=clean(m[1]))
    if m := match(
        r"(?:click(?: on)?|tap|open|follow|go to|choose) (?:the )?(?:button |link )?(.+?)(?: button| link| tab)?"
    ):
        return Step(action="click", target=clean(m[1]))
    if m := match(r"(?:search(?: for)?|look up) (.+)"):
        return Step(action="search", target=clean(m[1]))
    if m := match(r"press (?:the )?(.+?)(?: key)?"):
        key = clean(m[1]).replace(" ", "").lower()
        return Step(
            action="press",
            target={
                "arrowdown": "ArrowDown",
                "arrowup": "ArrowUp",
                "return": "Enter",
            }.get(key, key.capitalize()),
        )
    if m := match(r"(check|uncheck|tick|untick) (?:the )?(.+?) checkbox"):
        return Step(
            action="uncheck" if m[1].lower().startswith("un") else "check",
            target=clean(m[2]),
        )
    s = re.sub(
        r"^(?:verify|confirm|expect|assert|check|ensure|make sure|see|look for)(?: that)? +",
        "",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"^(?:the |we |i )?(?:page |screen |results? )?(?:should )?(?:shows?|includes?|contains?|displays?|can see|see) +",
        "",
        s,
        flags=re.IGNORECASE,
    )
    if m := match(
        r"(?:the )?(?:page )?(url|title)(?: should)? (?:contains?|includes?|is|ends? (?:in|with)) (.+)"
    ):
        return Step(action=m[1].lower(), target=clean(m[2]))
    if m := match(r"(?:the )?(?:field|value of) (.+?) (?:is|equals|reads) (.+)"):
        return Step(action="value", target=clean(m[1]), value=clean(m[2]))
    if m := match(
        r"(?:a |the )?(?:download|downloaded file|file)(?: named| called| contains)? (.+?)(?: downloads| is downloaded)?"
    ):
        return Step(action="download", target=clean(m[1]))
    if m := match(
        r"(.+?) (?:is (?:not visible|absent|hidden|gone)|disappears|does not appear)"
    ):
        return Step(action="absent", target=clean(m[1]))
    if m := match(
        r"(.+?) (?:is |should be )?(?:visible|shown|displayed|present|appears?|shows? up|exists?)(?: (?:on|in) (?:the )?(?:page|screen|list|results|cart))?"
    ):
        return Step(action="visible", target=clean(m[1]))
    if re.match(
        r"^(?:type|enter|fill|set|select|add|create|put|input|look up|uncheck|tick|untick) ",
        s,
        re.IGNORECASE,
    ):
        raise WorkflowError(GUIDE)
    return Step(action="visible", target=clean(s))


def parse(text):
    text = text.translate(str.maketrans("“”‘’", chr(34) * 2 + chr(39) * 2))
    # Protect quoted labels such as "Save and close" from sentence splitting.
    quoted = []

    def mask(m):
        quoted.append(m[0])
        return f"\x00{len(quoted) - 1}\x00"

    text = re.sub(r""""[^"\n]*"|(?<!\w)'[^'\n]*'(?!\w)""", mask, text)
    chunks = re.split(
        r"(?:[,;\n]+|\.\s+|\s+\bthen\b|\s+and\s+(?=then |click |press |verify |check |confirm |ensure |expect |enter |select |type |fill |make sure |assert |open |search |tap ))",
        text,
        flags=re.IGNORECASE,
    )
    steps = []
    last_value = ""
    for chunk in chunks:
        s = re.sub(
            r"^(?:(?:and |then |please |first )+|\d+[.)] )",
            "",
            chunk.strip().rstrip("."),
            flags=re.IGNORECASE,
        )
        if not s:
            continue
        s = re.sub(r"\x00(\d+)\x00", lambda m: quoted[int(m[1])], s)
        if not re.match(
            r"^(?:add|create|click|tap|open|go to|choose|follow|fill|enter|put|input|set|type|press|select|tick|untick|uncheck|search|look up|verify|confirm|expect|assert|check|ensure|make sure|see|look for)\b",
            s,
            re.IGNORECASE,
        ) and not re.search(
            r" (?:should |is visible|appears|disappears)", s, re.IGNORECASE
        ):
            raise WorkflowError(GUIDE)
        step = instruction(s)
        if step.action in {"fill", "select"}:
            last_value = step.value
        elif step.action in {"search", "add"}:
            last_value = step.target
        elif step.action in {"visible", "absent"} and step.target.lower() in (
            "it",
            "the task",
            "the item",
            "the new task",
            "the new item",
        ):
            if not last_value:
                raise WorkflowError(GUIDE)
            step = Step(action=step.action, target=last_value)
        steps.append(step)
    if steps and steps[-1].action == "add":
        steps.append(Step(action="visible", target=last_value))
    return Plan(steps=steps)


def plan(request):
    try:
        validate_url(request.url, os.getenv("PROOF_LOCAL_ORIGIN", ""))
    except ValueError as e:
        raise WorkflowError(
            "Use a public HTTP(S) app URL without credentials, or a configured local test origin."
        ) from e
    if re.search(
        r"\b(password|passcode|secret key|credit card|place order|buy now|delete account|send email)\b",
        request.workflow,
        re.IGNORECASE,
    ):
        raise WorkflowError(
            "Use a non-destructive test with synthetic data and no credentials."
        )
    start = monotonic()
    try:
        parsed = parse(request.workflow)
        return parsed.model_dump()["steps"], None
    except (ValueError, IndexError):
        if not os.getenv("NEBIUS_API_KEY") or not os.getenv("NEBIUS_MODEL_ID"):
            raise WorkflowError(GUIDE) from None
    model = os.environ["NEBIUS_MODEL_ID"]
    try:
        reply = httpx.post(
            "https://api.tokenfactory.nebius.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['NEBIUS_API_KEY']}"},
            timeout=4,
            json={
                "model": model,
                "temperature": 0,
                "max_tokens": 900,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": PROMPT},
                    {"role": "user", "content": request.workflow},
                ],
            },
        )
        reply.raise_for_status()
        parsed = Plan.model_validate_json(
            reply.json()["choices"][0]["message"]["content"]
        )
    except (KeyError, IndexError, TypeError, ValueError):
        raise WorkflowError(GUIDE) from None
    except httpx.HTTPError:
        raise WorkflowError("The language model is unavailable. " + GUIDE) from None
    return parsed.model_dump()["steps"], {
        "model": model,
        "ms": round((monotonic() - start) * 1000),
    }
