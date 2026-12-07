"""Reproducible RAG evaluations against a NexusAI deployment (EVAL-004).

Commands:

    uv run python scripts/rag_eval.py setup --workspace <id>
        Installs the bundled benchmark (examples/rag-benchmark) in the workspace through the API: the
        "Banking policies (sample)" knowledge base with its 10 documents and the 30-item dataset. Waits until
        every document is ingested and prints the knowledge base and dataset IDs.

    uv run python scripts/rag_eval.py run --workspace <id> --dataset <id> --knowledge-base <id> \\
            --strategy classic --strategy rerank --strategy hybrid --strategy graph --out exports/
        Starts an evaluation run (extractive by default; see --mode, --model, --judge-model, --top-k), waits
        for it to finish, and downloads the JSON and CSV exports into the output directory.

    uv run python scripts/rag_eval.py verify exports/evaluation-run-<id>.json
        Recomputes every deterministic metric and every per-strategy mean from the export with the
        definitions in `nexus_knowledge.evaluation` and exits with status 1 on any difference.

Credentials come only from the environment: `NEXUS_API_KEY` (an API key with evaluation and knowledge
permissions) or `NEXUS_ACCESS_TOKEN`. The API base URL is `NEXUS_URL` (default http://localhost:8300).
The script uses only the standard library, plus the metric definitions when they can be imported (`uv run`).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

API = "/api/v1/knowledge"
_TOLERANCE = 1e-9


class ApiError(RuntimeError):
    pass


def _headers() -> dict[str, str]:
    api_key = os.environ.get("NEXUS_API_KEY")
    token = os.environ.get("NEXUS_ACCESS_TOKEN")
    if api_key:
        return {"X-API-Key": api_key}
    if token:
        return {"Authorization": f"Bearer {token}"}
    raise ApiError("Set NEXUS_API_KEY or NEXUS_ACCESS_TOKEN.")


def _request(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, bytes]:
    base = os.environ.get("NEXUS_URL", "http://localhost:8300").rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise ApiError("NEXUS_URL must be an http or https URL.")
    data = json.dumps(body).encode() if body is not None else None
    headers = {**_headers(), "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base + path, data=data, method=method, headers=headers)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310  # nosec B310
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        raise ApiError(
            f"{method} {path} failed with {exc.code}: {exc.read().decode()[:500]}"
        ) from exc


def _json(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    return json.loads(_request(method, path, body)[1])


def setup(workspace: str, timeout: float) -> int:
    sample = _json(
        "POST", f"{API}/evaluations/samples/banking-policies", {"workspace_id": workspace}
    )
    kb = sample["knowledge_base_id"]
    deadline = time.monotonic() + timeout
    while True:
        documents = _json("GET", f"{API}/bases/{kb}/documents?limit=200")["results"]
        statuses = [(d["latest_version"] or {}).get("status") for d in documents]
        if statuses and all(status == "ready" for status in statuses):
            break
        if any(status == "failed" for status in statuses):
            print("A sample document failed to ingest.", file=sys.stderr)
            return 1
        if time.monotonic() > deadline:
            print("Timed out waiting for ingestion.", file=sys.stderr)
            return 1
        time.sleep(2)
    print(json.dumps({"knowledge_base_id": kb, "dataset_id": sample["dataset"]["id"]}))
    return 0


def run(args: argparse.Namespace) -> int:
    body: dict[str, Any] = {
        "workspace_id": args.workspace,
        "dataset_id": args.dataset,
        "knowledge_base_ids": args.knowledge_base,
        "strategies": args.strategy,
        "top_k": args.top_k,
        "mode": args.mode,
        "rerank": args.rerank,
    }
    for key in ("model", "judge_model", "name"):
        if getattr(args, key):
            body[key] = getattr(args, key)
    created = _json("POST", f"{API}/evaluations/runs", body)
    run_id = created["id"]
    deadline = time.monotonic() + args.timeout
    while True:
        current = _json("GET", f"{API}/evaluations/runs/{run_id}")
        progress = current["progress"]
        print(
            f"{current['status']}: {progress['completed'] + progress['failed']}/{progress['total']}"
        )
        if current["status"] in {"completed", "failed", "cancelled"}:
            break
        if time.monotonic() > deadline:
            print(f"Timed out; run {run_id} is still {current['status']}.", file=sys.stderr)
            return 1
        time.sleep(3)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for fmt in ("json", "csv"):
        _, content = _request("GET", f"{API}/evaluations/runs/{run_id}/export?format={fmt}")
        (out / f"evaluation-run-{run_id}.{fmt}").write_bytes(content)
    print(f"Exports written to {out}")
    return 0 if current["status"] == "completed" else 1


def _close(left: Any, right: Any) -> bool:
    if left is None or right is None:
        return left is None and right is None
    return math.isclose(float(left), float(right), rel_tol=0.0, abs_tol=_TOLERANCE)


def verify_export(document: dict[str, Any]) -> list[str]:
    """Differences between the stored metrics and summary of an export and their recomputation."""
    from nexus_knowledge.evaluation import metrics
    from nexus_knowledge.evaluation.scoring import DETERMINISTIC_METRICS, metrics_from_record

    problems: list[str] = []
    k = int(document["run"]["config"]["top_k"])
    by_strategy: dict[str, list[dict[str, Any]]] = {}
    for result in document["results"]:
        if result["status"] != "ok":
            continue
        by_strategy.setdefault(result["strategy"], []).append(result)
        recomputed = metrics_from_record(
            result["ranked"], result["citations"], result["expected"], k
        )
        for key in DETERMINISTIC_METRICS:
            if not _close(result["metrics"].get(key), recomputed[key]):
                problems.append(
                    f"item {result['position']} {result['strategy']} {key}: stored "
                    f"{result['metrics'].get(key)!r}, recomputed {recomputed[key]!r}"
                )
    for entry in (document.get("summary") or {}).get("strategies", []):
        rows = by_strategy.get(entry["strategy"], [])
        for key in DETERMINISTIC_METRICS:
            values = [row["metrics"].get(key) for row in rows]
            mean = metrics.mean(values)
            defined = sum(1 for value in values if value is not None)
            stored = entry["metrics"][key]
            if not _close(stored["mean"], mean) or stored["defined"] != defined:
                problems.append(
                    f"summary {entry['strategy']} {key}: stored {stored!r}, recomputed "
                    f"{{'mean': {mean!r}, 'defined': {defined}}}"
                )
        if entry["ok"] != len(rows):
            problems.append(
                f"summary {entry['strategy']}: stored ok={entry['ok']}, export has {len(rows)}"
            )
    return problems


def verify(path: str) -> int:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    problems = verify_export(document)
    if problems:
        print(f"{len(problems)} difference(s):", file=sys.stderr)
        for problem in problems[:50]:
            print(f"  {problem}", file=sys.stderr)
        return 1
    results = sum(1 for r in document["results"] if r["status"] == "ok")
    print(
        f"Verified {results} results and {len(document['summary']['strategies'])} strategy summaries."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_setup = sub.add_parser("setup", help="Install the bundled benchmark and wait for ingestion.")
    p_setup.add_argument("--workspace", required=True)
    p_setup.add_argument("--timeout", type=float, default=600)
    p_run = sub.add_parser("run", help="Run an evaluation and download its exports.")
    p_run.add_argument("--workspace", required=True)
    p_run.add_argument("--dataset", required=True)
    p_run.add_argument("--knowledge-base", action="append", required=True)
    p_run.add_argument("--strategy", action="append", required=True)
    p_run.add_argument("--mode", choices=["extractive", "generative"], default="extractive")
    p_run.add_argument("--top-k", type=int, default=5)
    p_run.add_argument("--rerank", action="store_true")
    p_run.add_argument("--model")
    p_run.add_argument("--judge-model")
    p_run.add_argument("--name")
    p_run.add_argument("--out", default="evaluation-exports")
    p_run.add_argument("--timeout", type=float, default=3600)
    p_verify = sub.add_parser("verify", help="Recompute the metrics of a JSON export.")
    p_verify.add_argument("export")
    args = parser.parse_args(argv)
    try:
        if args.command == "setup":
            return setup(args.workspace, args.timeout)
        if args.command == "run":
            return run(args)
        return verify(args.export)
    except ApiError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
