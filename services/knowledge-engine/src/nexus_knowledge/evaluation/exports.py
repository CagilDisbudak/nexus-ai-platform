"""Serialization of runs and results for the API and for CSV/JSON exports (EVAL-004, ADR-0035).

The API and the exports use the same functions on the same stored rows, so an export reproduces exactly what
the dashboard displays; nothing is recomputed with new retrieval. `scripts/rag_eval.py verify` recomputes the
deterministic metrics and the per-strategy means from a JSON export and compares them with the stored values.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from nexus_knowledge.evaluation.scoring import (
    DETERMINISTIC_METRICS,
    JUDGE_METRICS,
    METRIC_DEFINITIONS,
)
from nexus_knowledge.models import EvaluationItem, EvaluationResult, EvaluationRun

FORMAT_VERSION = 1
CSV_COLUMNS = (
    "position",
    "item_id",
    "question",
    "strategy",
    "status",
    "answer_status",
    *DETERMINISTIC_METRICS,
    *(f"judge_{key}" for key in JUDGE_METRICS),
    "judge_model",
    "judge_simulated",
    "latency_ms",
    "retrieval_latency_ms",
    "model_calls",
    "prompt_tokens",
    "completion_tokens",
    "cost_usd",
    "usage_simulated",
    "ranked_documents",
    "cited_documents",
    "answer",
    "error_code",
    "error_message",
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _money(value: Decimal) -> str:
    return str(Decimal(value).quantize(Decimal("0.00000001")))


def result_out(row: EvaluationResult) -> dict[str, Any]:
    metrics = {"k": None, **dict.fromkeys(DETERMINISTIC_METRICS), **(row.metrics or {})}
    return {
        "id": str(row.id),
        "run_id": str(row.run_id),
        "item_id": str(row.item_id),
        "position": row.position,
        "strategy": row.strategy,
        "status": row.status,
        "question": row.question,
        "expected": row.expected,
        "ranked": row.ranked,
        "answer_status": row.answer_status,
        "answer": row.answer,
        "citations": row.citations,
        "answer_model": row.answer_model,
        "metrics": metrics,
        "judge": row.judge,
        "steps": row.steps,
        "warnings": row.warnings,
        "latency_ms": row.latency_ms,
        "retrieval_latency_ms": row.retrieval_latency_ms,
        "model_calls": row.model_calls,
        "prompt_tokens": row.prompt_tokens,
        "completion_tokens": row.completion_tokens,
        "cost_usd": _money(row.cost_usd),
        "usage_simulated": row.usage_simulated,
        "error": {"code": row.error_code, "detail": row.error_message or ""}
        if row.status == "error"
        else None,
        "created_at": _iso(row.created_at),
    }


def run_out(
    run: EvaluationRun, dataset_name: str, by_strategy: dict[str, dict[str, int]]
) -> dict[str, Any]:
    config = dict(run.config)
    done = run.completed + run.failed
    return {
        "id": str(run.id),
        "workspace_id": str(run.workspace_id),
        "dataset_id": str(run.dataset_id),
        "dataset_name": dataset_name,
        "name": run.name,
        "status": run.status,
        "knowledge_base_ids": list(run.knowledge_base_ids),
        "strategies": list(run.strategies),
        "config": {
            key: config.get(key)
            for key in (
                "top_k",
                "score_threshold",
                "rerank",
                "candidates",
                "query_variants",
                "mode",
                "model",
                "judge_model",
                "max_tokens",
                "reasoning_effort",
                "embedding_simulated",
            )
        },
        "progress": {
            "completed": run.completed,
            "failed": run.failed,
            "total": run.total,
            "percent": round(100 * done / run.total, 1) if run.total else 0.0,
            "by_strategy": [
                {
                    "strategy": strategy,
                    "completed": by_strategy.get(strategy, {}).get("ok", 0),
                    "errors": by_strategy.get(strategy, {}).get("error", 0),
                }
                for strategy in run.strategies
            ],
        },
        "summary": run.summary,
        "warnings": list(run.warnings),
        "error": {"code": run.error_code, "detail": run.error_message or ""}
        if run.error_code
        else None,
        "delegation_expires_at": _iso(run.delegation_expires_at),
        "created_by": str(run.created_by),
        "created_at": _iso(run.created_at),
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "heartbeat_at": _iso(run.heartbeat_at),
        "cancel_requested_at": _iso(run.cancel_requested_at),
    }


def item_out(item: EvaluationItem) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "dataset_id": str(item.dataset_id),
        "position": item.position,
        "question": item.question,
        "expected_answer": item.expected_answer,
        "relevant_documents": list(item.relevant_documents),
        "expected_evidence": list(item.expected_evidence),
        "metadata": dict(item.item_metadata),
        "created_at": _iso(item.created_at),
    }


def json_export(
    run: dict[str, Any],
    dataset: dict[str, Any],
    items: list[dict[str, Any]],
    results: list[dict[str, Any]],
) -> bytes:
    document = {
        "format_version": FORMAT_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "run": {**run, "resolution": dataset.get("resolution", {})},
        "dataset": {"id": dataset["id"], "name": dataset["name"], "items": items},
        "metric_definitions": METRIC_DEFINITIONS,
        "summary": run["summary"],
        "results": results,
    }
    return json.dumps(document, ensure_ascii=False, indent=2).encode()


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)  # the shortest exact representation, identical to the JSON export
    return str(value)


def csv_row(result: dict[str, Any]) -> dict[str, str]:
    judge = result.get("judge") or {}
    judge_metrics = judge.get("metrics") or {}
    row: dict[str, Any] = {
        "position": result["position"],
        "item_id": result["item_id"],
        "question": result["question"],
        "strategy": result["strategy"],
        "status": result["status"],
        "answer_status": result["answer_status"],
        **{key: result["metrics"].get(key) for key in DETERMINISTIC_METRICS},
        **{f"judge_{key}": judge_metrics.get(key) for key in JUDGE_METRICS},
        "judge_model": judge.get("model") or judge.get("requested_model"),
        "judge_simulated": judge.get("simulated") if judge else None,
        "latency_ms": result["latency_ms"],
        "retrieval_latency_ms": result["retrieval_latency_ms"],
        "model_calls": result["model_calls"],
        "prompt_tokens": result["prompt_tokens"],
        "completion_tokens": result["completion_tokens"],
        "cost_usd": result["cost_usd"],
        "usage_simulated": result["usage_simulated"],
        "ranked_documents": ";".join(passage["filename"] for passage in result["ranked"]),
        "cited_documents": ";".join(citation["filename"] for citation in result["citations"]),
        "answer": result["answer"],
        "error_code": (result.get("error") or {}).get("code"),
        "error_message": (result.get("error") or {}).get("detail"),
    }
    return {key: _cell(row[key]) for key in CSV_COLUMNS}


def csv_export(results: list[dict[str, Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for result in results:
        writer.writerow(csv_row(result))
    return buffer.getvalue().encode()
