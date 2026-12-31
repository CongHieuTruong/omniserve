from __future__ import annotations

import argparse
import asyncio
import json
import math
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DATASET = Path(__file__).with_name("golden_dataset.json")


def percentile(values: list[float], percentile_value: float) -> float:
    if not values:
        raise ValueError("percentiles require at least one observation")
    ordered = sorted(values)
    index = max(0, math.ceil(percentile_value * len(ordered)) - 1)
    return ordered[index]


def score_case(
    case: dict[str, Any],
    search_results: list[dict[str, Any]],
    answer: str,
) -> tuple[bool, float]:
    hit = any(
        result.get("document_id") == case["gold_document_id"]
        for result in search_results
    )
    expected = [term.lower() for term in case["expected_terms"]]
    answer_lower = answer.lower()
    answer_accuracy = (
        sum(term in answer_lower for term in expected) / len(expected) if expected else 1.0
    )
    return hit, answer_accuracy


def _request(base_url: str, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = Request(
        f"{base_url.rstrip('/')}{endpoint}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=65) as response:
            data = json.loads(response.read())
    except (HTTPError, URLError, TimeoutError) as exc:
        raise RuntimeError(f"Eval request {endpoint} failed: {exc}") from exc
    if not isinstance(data, dict):
        raise TypeError(f"Eval endpoint {endpoint} returned invalid JSON")
    return data


async def evaluate(base_url: str) -> dict[str, Any]:
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    for document in dataset["documents"]:
        await asyncio.to_thread(_request, base_url, "/api/documents", document)

    latencies: list[float] = []
    hits = 0
    keyword_scores: list[float] = []
    for case in dataset["cases"]:
        search = await asyncio.to_thread(
            _request,
            base_url,
            "/api/search",
            {"query": case["query"], "limit": 5},
        )
        started = time.perf_counter()
        chat = await asyncio.to_thread(
            _request,
            base_url,
            "/api/chat",
            {"question": case["query"], "limit": 5},
        )
        latencies.append((time.perf_counter() - started) * 1000)
        hit, keyword_score = score_case(case, search.get("results", []), chat["answer"])
        hits += int(hit)
        keyword_scores.append(keyword_score)

    total = len(dataset["cases"])
    return {
        "cases": total,
        "retrieval_hit_rate": hits / total if total else 0.0,
        "answer_keyword_accuracy": (
            sum(keyword_scores) / total if total else 0.0
        ),
        "chat_latency_ms_p50": round(percentile(latencies, 0.50), 2),
        "chat_latency_ms_p95": round(percentile(latencies, 0.95), 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run OmniServe Hybrid RAG golden eval.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8090")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        result = asyncio.run(evaluate(args.base_url))
    except (RuntimeError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    output = json.dumps(result, indent=2)
    if args.report:
        args.report.write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
