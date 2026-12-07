"""Job processing, approval correlation, and saga compensation (BPM-004, DIST-001, DIST-007, ADR-0036, ADR-0038).

Processing one external job:

1. A stored successful outcome for the job ID (a crash happened between recording and completing) is completed in
   Flowable again — the node does not run twice.
2. Otherwise the run's context and a fresh delegation are fetched from the control plane; a run that is no longer
   active is left alone (Flowable removes its jobs when the instance ends).
3. The handler runs within the node's timeout. Its result is recorded together with its saga steps in one
   transaction, then the job is completed with the result variables.
4. `Wait` re-offers the job later without spending a retry. A retryable `NodeError` is retried up to the node's
   retry policy with exponential backoff and jitter (external writes never retry). A final error takes the node's
   error edge (BPMN error `nexus_error` with `nexus_error_code`/`nexus_error_message`) when it has one; otherwise
   the run's compensations run in reverse order and the run is reported failed with an honest list of what was
   undone and what could not be.

Human Approval nodes create a NexusAI approval and complete; the approval sweep (or a Kafka event) later delivers
the decision to the waiting message event exactly once.
"""

from __future__ import annotations

import asyncio
import random
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nexus_workflows.clients import ControlPlane, ExternalJob, Flowable, ServiceError, Services
from nexus_workflows.config import Settings
from nexus_workflows.handlers import HANDLERS, TOPICS, NodeContext, NodeError, Wait
from nexus_workflows.metrics import JOB_DURATION, JOBS
from nexus_workflows.models import JobRecord, PendingApproval, SagaStep

logger = structlog.get_logger(__name__)
_LONG_TOPICS = {
    "nexus.agent",
    "nexus.supervisor",
    "nexus.evaluation",
    "nexus.sandbox_execution",
    "nexus.mcp_tool",
}
_DECIDED = {"approved", "rejected", "changes_requested", "expired", "cancelled"}
EXTERNAL_WRITES = {"mcp_tool", "http_request"}
_RUN_CACHE_SECONDS = 5.0


@dataclass
class Engine:
    settings: Settings
    sessions: async_sessionmaker[AsyncSession]
    flowable: Flowable
    control_plane: ControlPlane
    services: Services
    _runs: dict[uuid.UUID, tuple[float, dict[str, Any]]] = field(default_factory=dict)

    # --- Polling ---------------------------------------------------------------------------------------------

    async def poll_once(self) -> int:
        """Acquire and process available jobs of every topic; returns how many were processed."""
        processed = 0
        semaphore = asyncio.Semaphore(self.settings.concurrency)

        async def guarded(job: ExternalJob) -> None:
            async with semaphore:
                started = time.perf_counter()
                outcome = "error"
                try:
                    outcome = await self.process(job)
                finally:
                    JOBS.labels(job.topic, outcome).inc()
                    JOB_DURATION.labels(job.topic).observe(time.perf_counter() - started)

        for topic in TOPICS:
            lock = 3700 if topic in _LONG_TOPICS else 330
            try:
                jobs = await self.flowable.acquire(
                    topic, count=self.settings.jobs_per_poll, lock_seconds=lock
                )
            except ServiceError as exc:
                logger.warning("job_acquire_failed", topic=topic, error=exc.code)
                continue
            if jobs:
                await asyncio.gather(*(guarded(job) for job in jobs))
                processed += len(jobs)
        return processed

    async def _run_context(self, run_id: uuid.UUID) -> dict[str, Any]:
        cached = self._runs.get(run_id)
        if cached and time.monotonic() - cached[0] < _RUN_CACHE_SECONDS:
            return cached[1]
        context = await self.control_plane.run(run_id)
        self._runs[run_id] = (time.monotonic(), context)
        return context

    # --- One job ---------------------------------------------------------------------------------------------

    async def process(self, job: ExternalJob) -> str:
        try:
            run_id = uuid.UUID(str(job.variables.get("nexus_run_id")))
        except ValueError:
            await self.flowable.fail(
                job.id, message="Not a NexusAI workflow run.", retries=0, retry_seconds=60
            )
            return "rejected"
        async with self.sessions() as session:
            record = await session.get(JobRecord, job.id)
        if record is not None and record.status == "succeeded":
            await self.flowable.complete(job.id, record.variables)
            logger.info("job_replayed", job_id=job.id, run_id=str(run_id), element=job.element_id)
            return "replayed"
        try:
            run = await self._run_context(run_id)
        except ServiceError as exc:
            if exc.retryable:
                await self.flowable.fail(
                    job.id, message=exc.detail, retries=max(job.retries, 1), retry_seconds=10
                )
                return "deferred"
            raise
        if not run.get("active"):
            return "inactive"
        node = next(
            (n for n in run["graph"].get("nodes", []) if n.get("id") == job.element_id), None
        )
        if node is None or node.get("type") not in HANDLERS:
            await self._fail_run(
                run_id, job, run, NodeError("unknown_node", f"No handler for {job.element_id}.")
            )
            return "failed"
        try:
            token = await self.control_plane.delegation(run_id)
        except ServiceError as exc:
            if exc.code == "run_not_active":
                return "inactive"
            if exc.retryable:
                await self.flowable.fail(
                    job.id, message=exc.detail, retries=max(job.retries, 1), retry_seconds=10
                )
                return "deferred"
            await self._fail_run(run_id, job, run, NodeError("delegation_refused", exc.detail))
            return "failed"

        attempts = (record.attempts if record else 0) + 1
        state = dict((record.variables or {}).get("__state", {})) if record else {}
        await self._save(job, run_id, "running", {"__state": state}, None, attempts)

        async def save_state(values: dict[str, Any]) -> None:
            await self._save(job, run_id, "running", {"__state": values}, None, attempts)

        async def record_approval(approval_id: uuid.UUID) -> None:
            async with self.sessions() as session, session.begin():
                await session.execute(
                    insert(PendingApproval)
                    .values(
                        approval_id=approval_id,
                        run_id=run_id,
                        workspace_id=uuid.UUID(str(run["workspace_id"])),
                        process_instance_id=job.process_instance_id,
                        element_id=job.element_id,
                    )
                    .on_conflict_do_nothing()
                )

        ctx = NodeContext(
            run_id=run_id,
            organization_id=uuid.UUID(str(run["organization_id"])),
            workspace_id=uuid.UUID(str(run["workspace_id"])),
            node=node,
            variables={**dict(run.get("inputs") or {}), **job.variables},
            token=token,
            services=self.services,
            control_plane=self.control_plane,
            settings=self.settings,
            run=run,
            state=state,
            save_state=save_state,
            record_approval=record_approval,
        )
        timeout = float(node.get("timeout_seconds") or 0) or 3600.0
        try:
            outputs = await asyncio.wait_for(HANDLERS[node["type"]](ctx), timeout=timeout)
        except Wait as wait:
            await self._record_saga(run_id, job.element_id, ctx.saga)
            await self._save(job, run_id, "waiting", {"__state": ctx.state}, None, attempts - 1)
            await self.flowable.fail(
                job.id, message=wait.reason, retries=max(job.retries, 1), retry_seconds=wait.seconds
            )
            return "waiting"
        except TimeoutError:
            return await self._handle_error(
                job,
                run_id,
                run,
                node,
                ctx,
                attempts,
                NodeError(
                    "timeout", f"The node exceeded its {int(timeout)} s timeout.", retryable=True
                ),
            )
        except NodeError as error:
            return await self._handle_error(job, run_id, run, node, ctx, attempts, error)
        except Exception:
            logger.exception("node_crashed", run_id=str(run_id), element=job.element_id)
            crash = NodeError("internal_error", "The node failed unexpectedly.", retryable=True)
            return await self._handle_error(job, run_id, run, node, ctx, attempts, crash)
        await self._record_saga(run_id, job.element_id, ctx.saga)
        await self._save(job, run_id, "succeeded", outputs, None, attempts)
        await self.flowable.complete(job.id, outputs)
        if outputs.get("nexus_compensate"):
            await self.compensate(run_id, token)
        return "completed"

    async def _handle_error(
        self,
        job: ExternalJob,
        run_id: uuid.UUID,
        run: dict[str, Any],
        node: dict[str, Any],
        ctx: NodeContext,
        attempts: int,
        error: NodeError,
    ) -> str:
        await self._record_saga(run_id, job.element_id, ctx.saga)
        configured = node.get("retry")
        retry: dict[str, Any] = configured if isinstance(configured, dict) else {}
        allowed = 0 if node.get("type") in EXTERNAL_WRITES else int(retry.get("max_attempts") or 0)
        if error.retryable and attempts <= allowed:
            base = int(retry.get("backoff_seconds") or 5)
            delay = min(3600, base * 2 ** (attempts - 1)) * random.uniform(0.8, 1.2)  # noqa: S311  # nosec B311
            await self._save(
                job,
                run_id,
                "retrying",
                {"__state": ctx.state},
                {"code": error.code, "message": error.message},
                attempts,
            )
            await self.flowable.fail(
                job.id, message=error.message, retries=max(job.retries, 1), retry_seconds=int(delay)
            )
            return "retrying"
        details = {"code": error.code, "message": error.message}
        await self._save(job, run_id, "failed", {"__state": ctx.state}, details, attempts)
        has_error_edge = any(
            edge.get("source") == node["id"] and edge.get("kind") == "error"
            for edge in run["graph"].get("edges", [])
        )
        if has_error_edge:
            await self.flowable.bpmn_error(
                job.id,
                code="nexus_error",
                variables={
                    "nexus_error_code": error.code,
                    "nexus_error_message": error.message,
                    "nexus_error_node": node["id"],
                },
            )
            return "error_routed"
        await self._fail_run(run_id, job, run, error, token=ctx.token)
        return "failed"

    async def _fail_run(
        self,
        run_id: uuid.UUID,
        job: ExternalJob,
        run: dict[str, Any],
        error: NodeError,
        token: str | None = None,
    ) -> None:
        compensations = await self.compensate(run_id, token)
        try:
            await self.control_plane.report(
                run_id,
                "failed",
                {
                    "node": job.element_id,
                    "code": error.code,
                    "message": error.message,
                    "compensations": compensations,
                },
            )
        except ServiceError as exc:
            logger.error("run_failure_not_reported", run_id=str(run_id), error=exc.code)
            await self.flowable.fail(job.id, message=error.message, retries=0, retry_seconds=60)
        self._runs.pop(run_id, None)

    async def _save(
        self,
        job: ExternalJob,
        run_id: uuid.UUID,
        status: str,
        variables: dict[str, Any],
        error: dict[str, Any] | None,
        attempts: int,
    ) -> None:
        values = {
            "job_id": job.id,
            "run_id": run_id,
            "process_instance_id": job.process_instance_id,
            "element_id": job.element_id,
            "topic": job.topic,
            "status": status,
            "variables": variables,
            "error": error,
            "attempts": attempts,
        }
        async with self.sessions() as session, session.begin():
            await session.execute(
                insert(JobRecord)
                .values(**values)
                .on_conflict_do_update(
                    index_elements=["job_id"],
                    set_={key: value for key, value in values.items() if key != "job_id"},
                )
            )

    async def _record_saga(
        self, run_id: uuid.UUID, element_id: str, steps: Iterable[dict[str, str]]
    ) -> None:
        rows = list(steps)
        if not rows:
            return
        async with self.sessions() as session, session.begin():
            for step in rows:
                exists = await session.scalar(
                    select(SagaStep.id).where(
                        SagaStep.run_id == run_id,
                        SagaStep.kind == step["kind"],
                        SagaStep.reference == step["reference"],
                    )
                )
                if exists is None:
                    session.add(SagaStep(run_id=run_id, element_id=element_id, **step))

    # --- Saga ------------------------------------------------------------------------------------------------

    async def compensate(self, run_id: uuid.UUID, token: str | None) -> list[dict[str, str]]:
        """Undo the run's recorded effects in reverse order; report what cannot be undone (DIST-007)."""
        async with self.sessions() as session:
            steps = list(
                (
                    await session.scalars(
                        select(SagaStep)
                        .where(SagaStep.run_id == run_id, SagaStep.status == "recorded")
                        .order_by(SagaStep.id.desc())
                    )
                ).all()
            )
        report: list[dict[str, str]] = []
        for step in steps:
            status, detail = "compensated", ""
            try:
                if step.kind == "irreversible":
                    status, detail = "irreversible_reported", step.description
                elif step.kind == "cancel_approval":
                    await self.control_plane.cancel_approval(
                        uuid.UUID(step.reference),
                        "The workflow run failed before a decision was needed.",
                    )
                elif token is None:
                    status, detail = (
                        "compensation_failed",
                        "No credential was available to undo this step.",
                    )
                elif step.kind == "cancel_execution":
                    await self.services.call(
                        "agents",
                        "POST",
                        f"/api/v1/agents/executions/{step.reference}/cancel",
                        token,
                        json={},
                    )
                elif step.kind == "destroy_sandbox":
                    await self.services.call(
                        "sandbox", "DELETE", f"/api/v1/sandboxes/{step.reference}", token
                    )
                elif step.kind == "cancel_evaluation":
                    await self.services.call(
                        "knowledge",
                        "POST",
                        f"/api/v1/knowledge/evaluations/runs/{step.reference}/cancel",
                        token,
                    )
            except ServiceError as exc:
                # Already finished or gone counts as undone; anything else is reported honestly.
                if exc.code in {
                    "run_finished",
                    "invalid_transition",
                    "not_found",
                } or exc.status in {404, 409}:
                    status, detail = "compensated", f"Nothing to undo ({exc.code})."
                else:
                    status, detail = "compensation_failed", f"{exc.code}: {exc.detail}"[:500]
            async with self.sessions() as session, session.begin():
                await session.execute(
                    update(SagaStep)
                    .where(SagaStep.id == step.id)
                    .values(status=status, detail=detail or None)
                )
            report.append(
                {
                    "kind": step.kind,
                    "reference": step.reference,
                    "description": step.description,
                    "status": status,
                    "detail": detail,
                }
            )
        return report

    # --- Approvals -------------------------------------------------------------------------------------------

    async def deliver_decision(
        self, approval_id: uuid.UUID, status: str, comment: str | None
    ) -> str:
        """Correlate a decided approval into its waiting process exactly once.

        Returns "delivered", "already_delivered", "ignored" (not a workflow approval, or not decided yet),
        "abandoned" (the process has ended), or "not_waiting" (the process is active but not at its message event).
        """
        async with self.sessions() as session:
            pending = await session.get(PendingApproval, approval_id)
        if pending is None or status not in _DECIDED:
            return "ignored"
        if pending.status == "correlated":
            return "already_delivered"
        if pending.status != "pending":
            return pending.status
        decision = "approved" if status == "approved" else "rejected"
        delivered = await self.flowable.correlate(
            pending.process_instance_id,
            f"approval_{pending.element_id}",
            {
                f"{pending.element_id}_decision": decision,
                f"{pending.element_id}_comment": comment or "",
            },
        )
        if not delivered:
            if not await self.flowable.instance_active(pending.process_instance_id):
                await self._set_pending(approval_id, "abandoned", decision, comment)
                return "abandoned"
            return "not_waiting"
        await self._set_pending(approval_id, "correlated", decision, comment)
        logger.info("approval_correlated", approval_id=str(approval_id), decision=decision)
        return "delivered"

    async def _set_pending(
        self, approval_id: uuid.UUID, status: str, decision: str, comment: str | None
    ) -> None:
        async with self.sessions() as session, session.begin():
            await session.execute(
                update(PendingApproval)
                .where(
                    PendingApproval.approval_id == approval_id, PendingApproval.status == "pending"
                )
                .values(
                    status=status,
                    decision=decision,
                    comment=comment,
                    correlated_at=datetime.now(UTC),
                )
            )

    async def sweep_approvals(self) -> int:
        """Poll pending approvals (the path without Kafka, and reconciliation for missed events)."""
        async with self.sessions() as session:
            pending = list(
                (
                    await session.scalars(
                        select(PendingApproval).where(PendingApproval.status == "pending")
                    )
                ).all()
            )
        delivered = 0
        for row in pending:
            try:
                approval = await self.control_plane.approval(row.approval_id)
            except ServiceError as exc:
                logger.warning(
                    "approval_poll_failed", approval_id=str(row.approval_id), error=exc.code
                )
                continue
            outcome = await self.deliver_decision(
                row.approval_id, str(approval.get("status")), _comment(approval)
            )
            if outcome == "delivered":
                delivered += 1
        return delivered


def _comment(approval: dict[str, Any]) -> str | None:
    decisions = approval.get("decisions") or []
    for decision in reversed(decisions):
        if isinstance(decision, dict) and decision.get("comment"):
            return str(decision["comment"])[:2000]
    return None
