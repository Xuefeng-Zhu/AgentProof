# Translation review

Which replies preserve meaning, and how fast must the agent be to qualify? AgentProof checks the same nine public replies from the [three-round benchmark](translation-v1.zip) a second time. This review leaves the original recommendation intact.

## What ran

On 2026-12-19 at 21:19:28 UTC, Nebius Token Factory returned nine positive judgments for the nine translations. The model accepted “Buenos días” for “Good morning” and rejected it for “Thank you”. These two controls check for a reviewer that simply accepts or rejects everything. They do not measure performance beyond these examples.

| Provider | Model | Client elapsed | Input tokens | Output tokens |
| --- | --- | ---: | ---: | ---: |
| Nebius Token Factory | `Qwen/Qwen3-30B-A3B-Instruct-2507` | 1,288 ms | 283 | 59 |

The [signed receipt](review.json) records the model returned by the live API, its usage counts, the response labels, the prompt digest and the benchmark archive digest. The [request builder](../agentproof/audit.py) sends the English phrases and Spanish answers with opaque row numbers. It omits agent names, timing, expected labels, sender addresses and chat content. AgentProof signs the receipt. The signature attests to AgentProof’s record of the call. The providers do not sign it.

## Reproduce the time limits

The [guest program](../agentproof/deadlines.py) counts replies passing both the benchmark and the model check. With three trials, the second-fastest passing reply is the smallest qualifying time limit. A reply exactly at the limit counts.

| Candidate | At 4 s | At 5 s | Minimum for two passes |
| --- | ---: | ---: | ---: |
| multilingual-ai-agent | 1/3 | 3/3 | 4.293 s |
| Multilingual Edu Tutor | 1/3 | 3/3 | 4.324 s |
| Universal | 0/3 | 1/3 | 5.627 s |

These time limits were reproduced locally. A real Luxor session is still pending. The viewer only identifies a Luxor run if its signed receipt contains a successful, reproducible sandbox result.

Run these offline checks from the repository root.

```sh
uv run python -m release.run_audit verify --path docs/review.json
uv run python -m pytest tests/test_audit.py
uv run uvicorn api.index:app --port 8766
```

Choose **Audit translations** and run the search, or open `/review.json` on the viewer. The hosted chat handler forwards the same prompt to `/comparisons`. Both use recorded results so visitors cannot spend provider credits.

## Publisher workflow

The [publisher](../release/run_audit.py) requires the original benchmark issuer key and local provider credentials. The viewer has neither. Each step is explicit and may consume provider credits. Store the Nebius Token Factory key in `AGENTPROOF_REVIEW_KEY` and the Luxor workspace key in `LUXOR_API_KEY` in the private local `.env`. The general-purpose Nebius planner uses separate settings.

```sh
uv run python -m release.run_audit nebius
uv run python -m release.run_audit luxor
uv run python -m release.run_audit verify
```

The first command creates a signed local record in `data/review.json`. The second resumes that record without repeating inference. It runs a fixed Python command in a Luxor sandbox with a 60-second maximum lifetime, disabled inbound and outbound networking, and JSON on standard input. The SDK context manager terminates the session even on a command failure. The publisher checks the output against a local replay before signing. After reviewing the results, copy only the signed JSON to `docs/review.json` for the next release.
