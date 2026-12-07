"""Validation of workflow graphs before saving and publishing (WF-001, WF-002, WF-003, ADR-0036).

A graph is `{nodes, edges, inputs, outputs}`. Validation returns every problem with the node or edge it concerns,
so the editor can mark them; a workflow can be saved as a draft with problems but published only without them.
Rules: known node types; unique, identifier-like IDs; exactly one Start; at least one End; edges between existing
nodes; no cycles (loops are not supported); every node reachable from Start and able to reach an End; required
configuration present; conditions and transforms compile in the constrained expression language; switch cases with
valid IDs and exactly one outgoing edge each; parallel branches meet at a Join; ISO-8601 delays; timeouts and
retries within the node type's limits (external writes never retry).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from nexus_common.expressions import ExpressionError, compile_expression
from nexus_control.workflows.nodes import NODE_TYPES

MAX_NODES = 200
MAX_EDGES = 400
MAX_RETRIES = 5
_ID = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_DURATION = re.compile(r"^P(?!$)(\d+Y)?(\d+M)?(\d+W)?(\d+D)?(T(?=\d)(\d+H)?(\d+M)?(\d+S)?)?$")
_VARIABLE = re.compile(r"^[a-z][a-zA-Z0-9_]{0,62}$")


@dataclass(frozen=True, slots=True)
class Problem:
    code: str
    message: str
    node: str | None = None
    edge: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {"code": self.code, "message": self.message, "node": self.node, "edge": self.edge}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _expression_problems(source: Any, node: str, what: str) -> Iterable[Problem]:
    if not isinstance(source, str) or not source.strip():
        yield Problem("missing_expression", f"{what} is required.", node=node)
        return
    try:
        compile_expression(source)
    except ExpressionError as exc:
        yield Problem("invalid_expression", f"{what}: {exc}", node=node)


def validate_graph(graph: Any) -> list[Problem]:
    """Every problem of a graph (an empty list means it can be published)."""
    if not isinstance(graph, dict):
        return [Problem("invalid_graph", "The workflow must be an object with nodes and edges.")]
    nodes = _list(graph.get("nodes"))
    edges = _list(graph.get("edges"))
    problems: list[Problem] = []
    if len(nodes) > MAX_NODES or len(edges) > MAX_EDGES:
        return [
            Problem(
                "too_large", f"Workflows are limited to {MAX_NODES} nodes and {MAX_EDGES} edges."
            )
        ]
    for name in ("inputs", "outputs"):
        for variable in _list(graph.get(name)):
            key = variable.get("name") if isinstance(variable, dict) else None
            if not isinstance(key, str) or not _VARIABLE.match(key):
                problems.append(
                    Problem(
                        "invalid_variable", f"{name[:-1].capitalize()} names must be identifiers."
                    )
                )

    by_id: dict[str, dict[str, Any]] = {}
    for node in nodes:
        node_id = node.get("id") if isinstance(node, dict) else None
        if not isinstance(node_id, str) or not _ID.match(node_id):
            problems.append(
                Problem("invalid_id", "Node IDs are lowercase identifiers (a-z, 0-9, _).")
            )
            continue
        if node_id in by_id:
            problems.append(
                Problem("duplicate_id", f"Node ID {node_id!r} is used twice.", node=node_id)
            )
            continue
        by_id[node_id] = node
        node_type = NODE_TYPES.get(str(node.get("type")))
        if node_type is None:
            problems.append(
                Problem("unknown_type", f"Unknown node type {node.get('type')!r}.", node=node_id)
            )
            continue
        config = node.get("config") if isinstance(node.get("config"), dict) else {}
        for field in node_type.config:
            value = config.get(field.name)
            if field.required and (value is None or value == "" or value == [] or value == {}):
                problems.append(
                    Problem(
                        "missing_config",
                        f"{node_type.label}: {field.label} is required.",
                        node=node_id,
                    )
                )
            if (
                value not in (None, "")
                and field.kind == "id"
                and not (isinstance(value, str) and _VARIABLE.match(value))
            ):
                problems.append(
                    Problem("invalid_config", f"{field.label} must be an identifier.", node=node_id)
                )
            if value not in (None, "") and field.options and value not in field.options:
                problems.append(
                    Problem("invalid_config", f"{field.label} must be one of {', '.join(field.options)}.",
                            node=node_id)
                )  # fmt: skip
        timeout = node.get("timeout_seconds", node_type.default_timeout_seconds)
        if not isinstance(timeout, int) or not 0 <= timeout <= node_type.max_timeout_seconds:
            problems.append(
                Problem("invalid_timeout", f"Timeout must be 0 to {node_type.max_timeout_seconds} seconds.",
                        node=node_id)
            )  # fmt: skip
        retry = node.get("retry") if isinstance(node.get("retry"), dict) else {}
        attempts = retry.get("max_attempts", 0)
        if not isinstance(attempts, int) or not 0 <= attempts <= MAX_RETRIES:
            problems.append(
                Problem("invalid_retry", f"Retries must be 0 to {MAX_RETRIES}.", node=node_id)
            )
        elif node_type.external_write and attempts > 0:
            problems.append(
                Problem(
                    "unsafe_retry", "External writes are never retried automatically.", node=node_id
                )
            )
        if node_type.type == "condition":
            problems.extend(
                _expression_problems(config.get("expression"), node_id, "The condition")
            )
        if node_type.type == "transform":
            assignments = config.get("assignments")
            if isinstance(assignments, dict) and assignments:
                for variable, source in assignments.items():
                    if not isinstance(variable, str) or not _VARIABLE.match(variable):
                        problems.append(Problem("invalid_config", "Assigned names must be identifiers.",
                                                node=node_id))  # fmt: skip
                    problems.extend(
                        _expression_problems(source, node_id, f"Assignment {variable!r}")
                    )
        if node_type.type == "delay" and not (
            isinstance(config.get("duration"), str) and _DURATION.match(config["duration"])
        ):
            problems.append(
                Problem("invalid_duration", "Use an ISO-8601 duration such as PT10M.", node=node_id)
            )
        if node_type.type == "switch":
            cases = config.get("cases")
            if not isinstance(cases, list) or not cases:
                problems.append(
                    Problem("missing_config", "A switch needs at least one case.", node=node_id)
                )
            else:
                seen: set[str] = set()
                for case in cases:
                    case_id = case.get("id") if isinstance(case, dict) else None
                    if not isinstance(case_id, str) or not _ID.match(case_id) or case_id in seen:
                        problems.append(
                            Problem(
                                "invalid_case", "Case IDs are unique identifiers.", node=node_id
                            )
                        )
                        continue
                    seen.add(case_id)
                    problems.extend(
                        _expression_problems(case.get("expression"), node_id, f"Case {case_id!r}")
                    )

    starts = [node_id for node_id, node in by_id.items() if node.get("type") == "start"]
    ends = [node_id for node_id, node in by_id.items() if node.get("type") == "end"]
    if len(starts) != 1:
        problems.append(Problem("start_count", "A workflow has exactly one Start node."))
    if not ends:
        problems.append(Problem("no_end", "A workflow needs at least one End node."))

    outgoing: dict[str, list[dict[str, Any]]] = {node_id: [] for node_id in by_id}
    incoming: dict[str, list[dict[str, Any]]] = {node_id: [] for node_id in by_id}
    edge_ids: set[str] = set()
    for edge in edges:
        if not isinstance(edge, dict):
            problems.append(Problem("invalid_edge", "Edges must be objects."))
            continue
        edge_id = str(edge.get("id") or "")
        if not _ID.match(edge_id) or edge_id in edge_ids:
            problems.append(
                Problem("invalid_edge", "Edge IDs are unique identifiers.", edge=edge_id or None)
            )
            continue
        edge_ids.add(edge_id)
        source, target = edge.get("source"), edge.get("target")
        if source not in by_id or target not in by_id:
            problems.append(
                Problem("dangling_edge", "The edge connects a missing node.", edge=edge_id)
            )
            continue
        kind = edge.get("kind", "next")
        if kind not in {"next", "true", "false", "case", "error", "approved", "rejected"}:
            problems.append(Problem("invalid_edge", f"Unknown edge kind {kind!r}.", edge=edge_id))
            continue
        outgoing[str(source)].append(edge)
        incoming[str(target)].append(edge)

    for node_id, node in by_id.items():
        node_type = NODE_TYPES.get(str(node.get("type")))
        if node_type is None:
            continue
        flow_out = [edge for edge in outgoing[node_id] if edge.get("kind", "next") != "error"]
        kinds = sorted(str(edge.get("kind", "next")) for edge in flow_out)
        if node_type.kind == "start" and incoming[node_id]:
            problems.append(Problem("start_incoming", "Nothing can lead into Start.", node=node_id))
        if node_type.kind == "end" and outgoing[node_id]:
            problems.append(Problem("end_outgoing", "End has no outgoing edges.", node=node_id))
        if node_type.kind not in {"end"} and not flow_out:
            problems.append(
                Problem("dead_end", f"{node_type.label} needs an outgoing edge.", node=node_id)
            )
        if node_type.kind == "condition" and kinds != ["false", "true"]:
            problems.append(
                Problem(
                    "condition_edges",
                    "A condition needs one 'true' and one 'false' edge.",
                    node=node_id,
                )
            )
        if node_type.kind == "approval" and kinds != ["approved", "rejected"]:
            problems.append(
                Problem("approval_edges", "An approval needs one 'approved' and one 'rejected' edge.",
                        node=node_id)
            )  # fmt: skip
        if node_type.kind == "switch":
            raw_config = node.get("config")
            switch_config: dict[str, Any] = raw_config if isinstance(raw_config, dict) else {}
            expected = sorted(
                {
                    str(case.get("id"))
                    for case in _list(switch_config.get("cases"))
                    if isinstance(case, dict)
                }
                | (
                    {str(switch_config["default_case"])}
                    if switch_config.get("default_case")
                    else set()
                )
            )
            found = sorted(str(edge.get("case")) for edge in flow_out if edge.get("kind") == "case")
            if found != expected or len(flow_out) != len(found):
                problems.append(
                    Problem("switch_edges", "A switch needs exactly one 'case' edge per case (and default).",
                            node=node_id)
                )  # fmt: skip
        if (
            node_type.kind in {"task", "delay", "subworkflow", "join", "start"}
            and len(flow_out) > 1
        ):
            problems.append(
                Problem("multiple_edges", f"{node_type.label} has one outgoing edge; use Parallel to fork.",
                        node=node_id)
            )  # fmt: skip
        if node_type.kind == "parallel" and len(flow_out) < 2:
            problems.append(
                Problem("parallel_edges", "Parallel needs at least two branches.", node=node_id)
            )
        if node_type.kind == "join" and len(incoming[node_id]) < 2:
            problems.append(
                Problem("join_edges", "Join needs at least two incoming branches.", node=node_id)
            )
        if node_type.kind != "join" and node_type.kind != "end":
            merging = [e for e in incoming[node_id] if e.get("kind", "next") != "error"]
            if len(merging) > 1 and node_type.kind not in {"task", "error_handler"}:
                problems.append(
                    Problem(
                        "merge_without_join",
                        "Use a Join (parallel) to merge branches here.",
                        node=node_id,
                    )
                )
        if node_type.type == "error_handler" and any(
            by_id.get(str(edge.get("target")), {}).get("type") == "join"
            for edge in outgoing[node_id]
        ):
            problems.append(
                Problem("handler_into_join", "An Error Handler cannot lead into a Join: the failed branch "
                        "would never arrive there.", node=node_id)
            )  # fmt: skip
        for edge in outgoing[node_id]:
            if edge.get("kind") == "error":
                target = by_id.get(str(edge.get("target")), {})
                if node_type.kind != "task" or target.get("type") != "error_handler":
                    problems.append(
                        Problem("error_edge", "Error edges go from a task to an Error Handler.",
                                edge=str(edge.get("id")))
                    )  # fmt: skip

    # Cycles and reachability.
    if len(starts) == 1:
        order: list[str] = []
        state: dict[str, int] = {}

        def visit(node_id: str) -> bool:
            state[node_id] = 1
            for edge in outgoing.get(node_id, []):
                target = str(edge["target"])
                if state.get(target) == 1:
                    return False
                if target not in state and not visit(target):
                    return False
            state[node_id] = 2
            order.append(node_id)
            return True

        if not visit(starts[0]):
            problems.append(Problem("cycle", "Workflows cannot contain loops."))
        else:
            unreachable = sorted(set(by_id) - set(state))
            for node_id in unreachable:
                problems.append(
                    Problem("unreachable", "The node cannot be reached from Start.", node=node_id)
                )
            reaches_end: set[str] = set(ends)
            for node_id in order:  # post-order: successors first
                if any(str(edge["target"]) in reaches_end for edge in outgoing[node_id]):
                    reaches_end.add(node_id)
            for node_id in sorted(set(state) - reaches_end):
                problems.append(
                    Problem(
                        "no_path_to_end", "No path from this node reaches an End.", node=node_id
                    )
                )
    return problems


def required_permissions(graph: dict[str, Any]) -> list[str]:
    """Permissions the starter needs: the union of the node types' requirements."""
    found: set[str] = {"workflow:execute"}
    for node in _list(graph.get("nodes")):
        node_type = NODE_TYPES.get(str(node.get("type"))) if isinstance(node, dict) else None
        if node_type is not None:
            found.update(node_type.permissions)
    return sorted(found)
