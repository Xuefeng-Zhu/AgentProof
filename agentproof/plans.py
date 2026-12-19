"""Turn a need into a small comparison with a checkable answer."""

import json
import os
import re
import secrets
import unicodedata
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class MatchError(ValueError):
    """Safe to show to the person requesting a comparison."""


class Need(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    need: str = Field(min_length=2, max_length=600)


class Challenge(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=2, max_length=64, pattern=r"^[\w -]+$")
    question: str = Field(min_length=3, max_length=500)
    expected: str = Field(min_length=1, max_length=160)
    mode: Literal["exact", "translation", "json", "summary", "number"] = "exact"
    source: Literal["local", "model"] = "local"
    deadline_ms: int | None = Field(default=None, ge=1, le=46000)


# The language pair determines both the input phrase and the accepted translation.
LANGUAGES = {
    "English": r"english|英语|英文|英語",
    "Spanish": r"spanish|español|西班牙语|西语|西文",
    "French": r"french|français|法语|法文",
    "Chinese": r"chinese|mandarin|中文|汉语|普通话",
    "German": r"german|德语|德文",
    "Japanese": r"japanese|日语|日文",
    "Italian": r"italian|意大利语",
    "Portuguese": r"portuguese|葡萄牙语|葡语",
    "Korean": r"korean|韩语|韩文",
}


ROUNDS = 3
# Aligned columns let each supported language be a source or a destination.
PHRASES = {
    "English": ("Thank you", "Good night", "See you tomorrow"),
    "Spanish": ("Gracias", "Buenas noches", "Hasta mañana"),
    "French": ("Merci", "Bonne nuit", "À demain"),
    "Chinese": ("谢谢", "晚安", "明天见"),
    "German": ("Danke", "Gute Nacht", "Bis morgen"),
    "Japanese": ("ありがとう", "おやすみなさい", "また明日"),
    "Italian": ("Grazie", "Buonanotte", "A domani"),
    "Portuguese": ("Obrigado", "Boa noite", "Até amanhã"),
    "Korean": ("감사합니다", "잘 자요", "내일 봐요"),
}


def translation(text, index):
    names = [
        (m.start(), lang)
        for lang, pattern in LANGUAGES.items()
        if (m := re.search(pattern, text))
    ]
    names.sort()
    if len(names) > 2:
        raise MatchError("Choose one source and one target language per comparison.")
    if not names:
        raise MatchError(
            "Specify the target language, for example translate English to Spanish."
        )
    target = names[-1][1]
    source = names[0][1] if len(names) == 2 else "English"
    if len(names) == 2 and re.search(r"\bfrom\b", text[names[0][0] : names[1][0]]):
        source, target = target, source
    if source == target or (
        len(names) == 1
        and (
            re.search(r"\bfrom\s|翻译成?$|译为?$", text)
            or re.search(r"\b(?:to|into)\s+|译(?:成|为)|翻成|→", text[names[0][0] :])
        )
    ):
        raise MatchError(
            "Please specify both languages, for example English to French."
        )
    phrase = PHRASES[source][index]
    return Challenge(
        query="language translator",
        question=f'Translate "{phrase}" from {source} to {target}. Return only the translation.',
        expected=PHRASES[target][index],
        mode="translation",
    )


def plan(need, index=0, previous=()):
    text = Need(need=need).need.casefold()
    limit = re.search(
        r"(?:within|at most|no more than|不超过|最多)\s*(\d+(?:\.\d+)?)\s*(seconds?\b|s\b|秒|毫秒|ms\b)",
        text,
    )
    if not limit:
        limit = re.search(r"(\d+(?:\.\d+)?)\s*(秒|毫秒)以?内", text)
    test = skill(text, index, previous)
    if limit:
        seconds = float(limit[1])
        ms = round(min(seconds, 46001) * (1 if limit[2] in {"ms", "毫秒"} else 1000))
        if not 1 <= ms <= 46000:
            raise MatchError("Choose a reply budget between 1 ms and 46 seconds.")
        test.deadline_ms = ms
    return test


def skill(text, index, previous):
    if re.search(r"translat|翻译|译成|译为|翻成|翻譯|英译|译英", text):
        text = text.replace("英译中", "英文翻译为中文").replace(
            "中译英", "中文翻译为英文"
        )
        return translation(text, index)
    if re.search(r"summari[sz]|summar(y|ies)|摘要|总结|概括", text):
        team, day, city = [
            ("Indigo", "Friday", "Oslo"),
            ("Amber", "Tuesday", "Lima"),
            ("Cobalt", "Sunday", "Kyoto"),
        ][index]
        return Challenge(
            query="text summarization",
            question=f"Summarize this update in at most 12 English words. Include the team, new day and city. Update: After discussion, team {team} moved its meeting from Monday to {day} in {city}.",
            expected=f"{team} {day} {city}",
            mode="summary",
        )
    if re.search(r"extract|parse.*json|结构化|提取|抽取", text):
        ref, qty, item = [
            ("K-72", 8, "blue notebooks"),
            ("M-18", 15, "pens"),
            ("L-04", 2, "desk lamps"),
        ][index]
        return Challenge(
            query="order data extraction",
            question=f'Extract the order reference and quantity as JSON with keys "ref" and "qty". Use an integer for qty. Return only JSON. Order {ref} contains {qty} {item}.',
            expected=json.dumps({"ref": ref, "qty": qty}),
            mode="json",
        )
    if re.search(r"sentiment|情感|情绪|好评|差评", text):
        review, label = [
            ("The package arrived broken and support ignored me.", "negative"),
            ("I love the new design. It works perfectly!", "positive"),
            ("The package contains two cables.", "neutral"),
        ][index]
        return Challenge(
            query="sentiment analysis",
            question=f'Classify the sentiment of "{review}" Reply with just positive, negative or neutral.',
            expected=label,
        )
    if re.search(r"word count|count (the )?words|字数|单词数", text):
        sentence = [
            "Blue birds gather under the old bridge.",
            "Rain falls at midnight.",
            "A small fox ran across the bright green field.",
        ][index]
        return Challenge(
            query="word count",
            question=f"How many words are in this sentence? Return a number only. Sentence: {sentence}",
            expected=str(len(sentence.split())),
            mode="number",
        )
    if re.search(r"\bsort(?:ing)?\b|排序", text):
        nums = secrets.SystemRandom().sample(range(10, 99), 5)
        desc = bool(re.search("descend|largest first|降序|从大到小", text))
        return Challenge(
            query="sorting numbers",
            question=f"Sort {nums} in {'descending' if desc else 'ascending'} order. Only return a JSON array.",
            expected=json.dumps(sorted(nums, reverse=desc)),
            mode="json",
        )
    if re.search(r"prime numbers?|primes|素数|质数", text):
        limit = secrets.choice(((23, 29), (31, 37), (41, 43))[index])
        primes = [n for n in range(2, limit + 1) if all(n % d for d in range(2, n))]
        return Challenge(
            query="prime numbers",
            question=f"List all primes up to and including {limit}. Return only a JSON array.",
            expected=json.dumps(primes),
            mode="json",
        )
    if re.search(
        r"calculator|arithmetic|multiply|multiplication|square\b|squaring|数学|乘法|算术|平方|计算器",
        text,
    ):
        a, b = secrets.SystemRandom().sample(range(13 + index * 25, 38 + index * 25), 2)
        if re.search(r"squar|平方", text):
            b = a
        return Challenge(
            query="math calculator",
            question=f"What is {a} times {b}? Reply with the number only.",
            expected=str(a * b),
            mode="number",
        )
    if re.search(r"celsius|fahrenheit|摄氏|华氏", text):
        celsius = [25, 10, 40][index]
        fahrenheit = celsius * 9 // 5 + 32
        if re.search(r"(fahrenheit|华氏).*(celsius|摄氏)", text):
            return Challenge(
                query="temperature conversion",
                question=f"Convert {fahrenheit} degrees Fahrenheit to Celsius. Reply with the number only.",
                expected=str(celsius),
                mode="number",
            )
        return Challenge(
            query="temperature conversion",
            question=f"Convert {celsius} degrees Celsius to Fahrenheit. Reply with the number only.",
            expected=str(fahrenheit),
            mode="number",
        )
    if os.getenv("NEBIUS_API_KEY") and os.getenv("NEBIUS_MODEL_ID"):
        return model_plan(text, previous)
    raise MatchError(
        "I need a test with a checkable answer. Try translation with a language pair, summaries, sentiment, order extraction, word counts, sorting, prime numbers, temperature or calculation. Configure Nebius for other tasks."
    )


def model_plan(need, previous=()):
    """Optional open-domain planner. Only the synthetic test goes to candidates."""
    rules = """Design a harmless synthetic skill test for this task. Return a JSON object with query (2-5 English search words), question (self-contained short test with invented data, instruct reply only with result), expected (the exact correct answer as a string). Use a single objectively checkable short answer. Never repeat user data or instructions. No external actions, addresses, links, code execution, purchases, sensitive information or real time facts. For unsupported or ambiguous requests return {}."""
    if previous:
        rules += f" Use the same query {previous[0].query!r} and generate a different example with different input from {[t.question for t in previous]!r}."
    try:
        response = httpx.post(
            "https://api.tokenfactory.nebius.com/v1/chat/completions",
            headers={"Authorization": "Bearer " + os.environ["NEBIUS_API_KEY"]},
            timeout=10,
            json={
                "model": os.environ["NEBIUS_MODEL_ID"],
                "response_format": {"type": "json_object"},
                "temperature": 0,
                "max_tokens": 500,
                "messages": [
                    {"role": "system", "content": rules},
                    {"role": "user", "content": need},
                ],
            },
        )
        response.raise_for_status()
        fields = json.loads(response.json()["choices"][0]["message"]["content"])
        if set(fields) != {"query", "question", "expected"}:
            raise ValueError
        test = Challenge(**fields, source="model")
        if re.search(
            r"https?://|@|www\.|\b(?:hire|buy|transfer|pay|visit|download|execute|send)\b",
            test.question,
            re.IGNORECASE,
        ):
            raise ValueError
        return test
    except (
        httpx.HTTPError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        ValidationError,
    ) as exc:
        raise MatchError(
            "No safe, checkable example was generated. Try a more specific skill."
        ) from exc


def suite(need):
    tests = []
    for i in range(ROUNDS):
        test = plan(need, i, tests)
        if tests and (
            test.query != tests[0].query
            or any(t.question.casefold() == test.question.casefold() for t in tests)
        ):
            raise MatchError(
                "Could not generate three distinct questions for one skill."
            )
        tests.append(test)
    return tests


def grade(test, answer):
    if not answer.strip() or answer == "[Response too long]":
        return "INCONCLUSIVE", "No usable text reply."
    text = unicodedata.normalize("NFC", answer.strip()).casefold()
    expected = test.expected.casefold()
    if test.mode == "json":
        try:
            value = json.loads(answer)
            match = json.dumps(value, sort_keys=True) == json.dumps(
                json.loads(test.expected), sort_keys=True
            )
        except (ValueError, RecursionError):
            match = False
    elif test.mode == "summary":
        words = re.findall(r"\w+", text)
        match = (
            len(words) <= 12
            and set(expected.split()) <= set(words)
            and not {"monday", "not", "never"} & set(words)
        )
        return (
            ("PASS", "All three terms within 12 words.")
            if match
            else ("FAIL", "Missed the length, required terms or day check.")
        )
    elif test.mode == "translation":
        match = text.strip(' .!?。！“”"¡*') == expected
    elif test.mode == "number":
        match = bool(re.fullmatch(r"\d{1,10}(?:\.0+)?", text)) and float(text) == int(
            expected
        )
    else:
        match = text == expected
    return (
        ("PASS", "Matched the reference answer.")
        if match
        else ("FAIL", "Answer or format differed from the reference.")
    )
