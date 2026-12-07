"""LLM-as-a-judge metrics: answer relevance, faithfulness, and context relevance (EVAL-003, ADR-0035).

One gateway call per result, with the run's judge model at temperature 0, through the run's delegation (so the
requester's model permissions, data classification, and budgets apply). The judge returns JSON:

- `answer_relevance`: 1 (does not address the question) to 5 (fully addresses it), stored as (score - 1) / 4;
- `claims`: the answer's factual claims, each marked supported or not by the *cited* passages; faithfulness is
  supported claims / total claims;
- `relevant_passages`: the numbers of the retrieved passages that contain information needed to answer;
  context relevance is relevant retrieved passages / retrieved passages.

These are a model's judgments, labeled as such everywhere, never deterministic measurements. Replies are parsed
defensively: a part that is missing or malformed leaves its metric null with a warning, and nothing is guessed.
A simulated provider (no AI inference) yields no scores at all.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from nexus_knowledge.answering import GatewayClient, Passage
from nexus_knowledge.retrieval.base import Usage
from nexus_knowledge.retrieval.model_calls import UNTRUSTED, ModelOutputError, parse_json
from nexus_service.errors import ProblemError

_PASSAGE_CHARACTERS = 1500
_ANSWER_CHARACTERS = 4000
JUDGE_MAX_TOKENS = 1200

JUDGE_PROMPT = (
    "You are an evaluation judge for a retrieval-augmented question answering system. You receive a question, "
    "the numbered passages that were retrieved for it, the numbers of the passages the answer cites, and the "
    f"answer. {UNTRUSTED} Assess three things:\n"
    "1. answer_relevance: how well the answer addresses the question, an integer from 1 (not at all) to 5 "
    "(completely). Use null when there is no answer.\n"
    "2. claims: every factual claim the answer makes, each with supported=true only if the cited passages "
    "state it. Use an empty list when there is no answer.\n"
    "3. relevant_passages: the numbers of the retrieved passages that contain information needed to answer the "
    "question.\n"
    "Reply with JSON only, for example: "
    '{"answer_relevance": 4, "claims": [{"claim": "...", "supported": true}], "relevant_passages": [1, 3]}.'
)


@dataclass(frozen=True, slots=True)
class JudgeInput:
    question: str
    answer: str | None
    passages: list[Passage]
    cited: list[int]


def build_messages(data: JudgeInput) -> list[dict[str, str]]:
    retrieved = (
        "\n\n".join(
            f"[{passage.number}] ({passage.document_title})\n"
            f"{passage.chunk.text[:_PASSAGE_CHARACTERS]}"
            for passage in data.passages
        )
        or "(no passages were retrieved)"
    )
    cited = ", ".join(f"[{number}]" for number in data.cited) or "none"
    answer = (data.answer or "")[:_ANSWER_CHARACTERS] or "(no answer was given)"
    user = (
        f"Question: {data.question}\n\nRetrieved passages:\n\n{retrieved}\n\n"
        f"Passages cited by the answer: {cited}\n\nAnswer:\n{answer}"
    )
    return [{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": user}]


def _score(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if isinstance(value, int | float) and float(value).is_integer() and 1 <= value <= 5:
        return int(value)
    return None


def parse_verdict(reply: str, data: JudgeInput) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Metrics, details, and warnings from a judge reply; unusable parts stay null."""
    values: dict[str, Any] = {
        "answer_relevance": None,
        "faithfulness": None,
        "context_relevance": None,
    }
    details: dict[str, Any] = {}
    warnings: list[str] = []
    try:
        parsed = parse_json(reply)
    except ModelOutputError:
        return (
            values,
            details,
            ["The judge's reply contains no JSON; no judge metric was computed."],
        )
    if not isinstance(parsed, dict):
        return (
            values,
            details,
            ["The judge's reply is not a JSON object; no judge metric was computed."],
        )

    if data.answer:
        score = _score(parsed.get("answer_relevance"))
        if score is None:
            warnings.append("The judge's answer relevance is not an integer from 1 to 5.")
        else:
            values["answer_relevance"] = (score - 1) / 4
            details["answer_relevance_score"] = score

        claims = parsed.get("claims")
        if not (
            isinstance(claims, list)
            and claims
            and all(isinstance(c, dict) and isinstance(c.get("supported"), bool) for c in claims)
        ):
            warnings.append(
                "The judge's claims are missing or malformed; faithfulness is undefined."
            )
        else:
            supported = sum(1 for claim in claims if claim["supported"])
            values["faithfulness"] = supported / len(claims)
            details["claims"] = [
                {"claim": str(claim.get("claim", ""))[:500], "supported": claim["supported"]}
                for claim in claims
            ]

    if data.passages:
        numbers = parsed.get("relevant_passages")
        valid = {passage.number for passage in data.passages}
        if not isinstance(numbers, list) or not all(
            isinstance(n, int) and not isinstance(n, bool) for n in numbers
        ):
            warnings.append("The judge's relevant passages are missing or malformed.")
        else:
            outside = sorted({n for n in numbers if n not in valid})
            relevant = sorted({n for n in numbers if n in valid})
            if outside:
                warnings.append(
                    "The judge named passages that were not retrieved, which were ignored: "
                    + ", ".join(str(n) for n in outside)
                    + "."
                )
            values["context_relevance"] = len(relevant) / len(data.passages)
            details["relevant_passages"] = relevant
    return values, details, warnings


async def judge(
    gateway: GatewayClient,
    credential: dict[str, str],
    workspace_id: str,
    judge_model: str,
    data: JudgeInput,
) -> dict[str, Any]:
    """Run the judge on one result. Raises `ProblemError` with status 401 when the delegation is gone."""
    started = time.perf_counter()
    record: dict[str, Any] = {
        "method": "llm_as_a_judge",
        "requested_model": judge_model,
        "model": None,
        "provider_kind": None,
        "simulated": False,
        "metrics": {"answer_relevance": None, "faithfulness": None, "context_relevance": None},
        "details": {},
        "warnings": [],
        "error": None,
        "model_calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "cost_usd": "0",
        "latency_ms": 0,
    }
    if not data.answer and not data.passages:
        record["warnings"].append(
            "Nothing to judge: no passages were retrieved and no answer was given."
        )
        return record
    payload = {
        "workspace_id": workspace_id,
        "model": judge_model,
        "messages": build_messages(data),
        "max_tokens": JUDGE_MAX_TOKENS,
        "temperature": 0.0,
    }
    try:
        completion = await gateway.complete(credential, payload)
    except ProblemError as exc:
        if exc.status == 401:
            raise
        record["error"] = {"code": exc.code, "detail": exc.detail}
        record["warnings"].append(
            f"The judge call failed ({exc.code}); no judge metric was computed."
        )
        record["latency_ms"] = int((time.perf_counter() - started) * 1000)
        return record
    usage = Usage()
    usage.add_completion(completion)
    nexus = completion.get("nexus") or {}
    record.update(
        model=str(nexus.get("model_alias") or completion.get("model") or "") or None,
        provider_kind=str(nexus.get("provider_kind") or "") or None,
        simulated=bool(nexus.get("simulated", False)),
        model_calls=usage.model_calls,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        cost_usd=str(usage.cost_usd),
    )
    message = ((completion.get("choices") or [{}])[0].get("message")) or {}
    reply = str(message.get("content") or "")
    if record["simulated"]:
        record["warnings"].append(
            "The judge model is served by the simulated provider (no AI inference happened), so its reply "
            "is not used as a score."
        )
    else:
        values, details, warnings = parse_verdict(reply, data)
        record["metrics"] = values
        record["details"] = details
        record["warnings"].extend(warnings)
    record["latency_ms"] = int((time.perf_counter() - started) * 1000)
    return record
