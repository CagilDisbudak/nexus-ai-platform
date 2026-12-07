"""Compilation of validated workflow graphs to BPMN 2.0 for Flowable (WF-004, ADR-0036).

The compiler only emits fixed templates: node IDs are validated identifiers, labels are XML-escaped, and gateway
conditions compare variables that the worker sets (`<node>_result`, `<node>_branch`, `<node>_decision`) with
constants. User-written expressions never reach Flowable's expression engine; the worker evaluates them with the
constrained expression language.

| Node kind | BPMN |
|---|---|
| start / end | start event / end event |
| task (LLM, Agent, RAG, MCP, HTTP, Transform, ...) | external-worker service task on topic `nexus.<type>` |
| condition | worker task + exclusive gateway on `<node>_result` |
| switch | worker task + exclusive gateway on `<node>_branch` |
| parallel / join | parallel gateway (fork / join) |
| delay | intermediate timer catch event |
| approval | worker task (creates the approval) + message catch `approval_<node>` + gateway on `<node>_decision` |
| subworkflow | call activity on the published workflow's process key, all variables in and out |
| error edge | interrupting boundary error event on the source task |

Node configuration is not embedded: the worker reads it from the published version (by run and element ID).
A diagram interchange (DI) section is generated from the editor's node positions, so BPMN tools (and the dashboard's
bpmn-js viewer) draw the process as laid out in the editor.
"""

from __future__ import annotations

import uuid
from typing import Any
from xml.sax.saxutils import escape, quoteattr  # nosec B406 - escapes generated XML; nothing is parsed

from nexus_control.workflows.nodes import NODE_TYPES

BPMN = "http://www.omg.org/spec/BPMN/20100524/MODEL"
FLOWABLE = "http://flowable.org/bpmn"
XSI = "http://www.w3.org/2001/XMLSchema-instance"
BPMNDI = "http://www.omg.org/spec/BPMN/20100524/DI"
DC = "http://www.omg.org/spec/DD/20100524/DC"
DI = "http://www.omg.org/spec/DD/20100524/DI"
# Editor coordinates are scaled so the generated helper elements (gateways, message catches) fit between nodes.
_SCALE_X, _SCALE_Y = 1.6, 1.3
_SIZE = {"event": (36, 36), "task": (120, 64), "gateway": (50, 50)}
ERROR_CODE = "nexus_error"


def process_key(definition_id: uuid.UUID) -> str:
    return f"wf_{definition_id.hex}"


def _condition(expression: str) -> str:
    return f'<conditionExpression xsi:type="tFormalExpression"><![CDATA[{expression}]]></conditionExpression>'


def compile_bpmn(
    graph: dict[str, Any],
    *,
    key: str,
    name: str,
    subprocess_keys: dict[str, str] | None = None,
) -> str:
    """BPMN XML for a graph that passed `validate_graph`."""
    nodes = {node["id"]: node for node in graph["nodes"]}
    elements: list[str] = []
    flows: list[str] = []
    messages: list[str] = []
    # The element a node's outgoing edges leave from (gateways for condition, switch, approval).
    exit_of: dict[str, str] = {}
    # Diagram layout: element ID -> (x, y, width, height); flow ID -> (source, target).
    shapes: dict[str, tuple[float, float, int, int]] = {}
    links: dict[str, tuple[str, str]] = {}

    def flow(flow_id: str, source: str, target: str, condition: str | None = None) -> None:
        body = _condition(condition) if condition else ""
        links[flow_id] = (source, target)
        flows.append(
            f'<sequenceFlow id="{flow_id}" sourceRef="{source}" targetRef="{target}">{body}</sequenceFlow>'
        )

    def shape(element_id: str, x: float, y: float, size: str) -> None:
        width, height = _SIZE[size]
        shapes[element_id] = (x - width / 2, y - height / 2, width, height)

    for index, (node_id, node) in enumerate(nodes.items()):
        position = node.get("position") if isinstance(node.get("position"), dict) else {}
        cx = float(position.get("x", index * 220)) * _SCALE_X + 100
        cy = float(position.get("y", 0)) * _SCALE_Y + 100
        node_type = NODE_TYPES[node["type"]]
        label = quoteattr(str(node.get("label") or node_type.label)[:200])
        config = node.get("config") or {}
        external = (
            f'<serviceTask id="{node_id}" name={label} flowable:type="external-worker" '
            f'flowable:topic="{node_type.topic}"/>'
        )
        if node_type.kind in {"start", "end", "delay"}:
            shape(node_id, cx, cy, "event")
        elif node_type.kind in {"parallel", "join"}:
            shape(node_id, cx, cy, "gateway")
        else:
            shape(node_id, cx, cy, "task")
        if node_type.kind == "start":
            elements.append(f'<startEvent id="{node_id}" name={label}/>')
        elif node_type.kind == "end":
            elements.append(f'<endEvent id="{node_id}" name={label}/>')
        elif node_type.kind == "task":
            elements.append(external)
        elif node_type.kind in {"condition", "switch"}:
            elements.append(external)
            elements.append(f'<exclusiveGateway id="{node_id}__gw"/>')
            shape(f"{node_id}__gw", cx + 105, cy, "gateway")
            flow(f"{node_id}__to_gw", node_id, f"{node_id}__gw")
            exit_of[node_id] = f"{node_id}__gw"
        elif node_type.kind == "approval":
            message_id = f"approval_{node_id}"
            messages.append(f'<message id="{message_id}" name="{message_id}"/>')
            elements.append(external)
            elements.append(
                f'<intermediateCatchEvent id="{node_id}__wait" name="Waiting for the decision">'
                f'<messageEventDefinition messageRef="{message_id}"/></intermediateCatchEvent>'
            )
            elements.append(f'<exclusiveGateway id="{node_id}__gw"/>')
            shape(f"{node_id}__wait", cx + 95, cy, "event")
            shape(f"{node_id}__gw", cx + 160, cy, "gateway")
            flow(f"{node_id}__to_wait", node_id, f"{node_id}__wait")
            flow(f"{node_id}__to_gw", f"{node_id}__wait", f"{node_id}__gw")
            exit_of[node_id] = f"{node_id}__gw"
        elif node_type.kind in {"parallel", "join"}:
            elements.append(f'<parallelGateway id="{node_id}" name={label}/>')
        elif node_type.kind == "delay":
            elements.append(
                f'<intermediateCatchEvent id="{node_id}" name={label}><timerEventDefinition>'
                f"<timeDuration>{escape(str(config['duration']))}</timeDuration>"
                "</timerEventDefinition></intermediateCatchEvent>"
            )
        elif node_type.kind == "subworkflow":
            called = (subprocess_keys or {}).get(str(config.get("workflow")), "")
            elements.append(
                f'<callActivity id="{node_id}" name={label} calledElement={quoteattr(called)}>'
                '<extensionElements><flowable:in variables="all"/><flowable:out variables="all"/>'
                "</extensionElements></callActivity>"
            )

    for edge in graph["edges"]:
        source, target, kind = edge["source"], edge["target"], edge.get("kind", "next")
        edge_id = f"e_{edge['id']}"
        if kind == "error":
            boundary = f"{source}__error_{edge['id']}"
            elements.append(
                f'<boundaryEvent id="{boundary}" attachedToRef="{source}" cancelActivity="true">'
                f'<errorEventDefinition errorRef="{ERROR_CODE}"/></boundaryEvent>'
            )
            x, y, width, height = shapes[source]
            shapes[boundary] = (x + width / 2 - 18, y + height - 18, 36, 36)
            flow(edge_id, boundary, target)
            continue
        origin = exit_of.get(source, source)
        condition = None
        if kind in {"true", "false"}:
            condition = f"${{{source}_result == {kind}}}"
        elif kind in {"approved", "rejected"}:
            condition = f"${{{source}_decision == '{kind}'}}"
        elif kind == "case":
            condition = f"${{{source}_branch == '{edge['case']}'}}"
        flow(edge_id, origin, target, condition)

    body = "\n    ".join([*elements, *flows])
    diagram = _diagram(key, shapes, links)
    message_block = "\n  ".join(messages)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<definitions xmlns="{BPMN}" xmlns:flowable="{FLOWABLE}" xmlns:xsi="{XSI}" '
        f'xmlns:bpmndi="{BPMNDI}" xmlns:dc="{DC}" xmlns:di="{DI}" '
        'targetNamespace="https://nexusai.local/workflows">\n'
        f'  <error id="{ERROR_CODE}" errorCode="{ERROR_CODE}"/>\n'
        + (f"  {message_block}\n" if messages else "")
        + f'  <process id={quoteattr(key)} name={quoteattr(name[:200])} isExecutable="true">\n'
        f"    {body}\n"
        "  </process>\n"
        f"  {diagram}\n"
        "</definitions>\n"
    )


def _diagram(
    key: str, shapes: dict[str, tuple[float, float, int, int]], links: dict[str, tuple[str, str]]
) -> str:
    """BPMN DI: a shape per element and a straight edge (right side to left side) per sequence flow."""
    parts = [
        f'<bpmndi:BPMNDiagram id="{key}_diagram"><bpmndi:BPMNPlane bpmnElement={quoteattr(key)}>'
    ]
    for element_id, (x, y, width, height) in shapes.items():
        parts.append(
            f'<bpmndi:BPMNShape id="{element_id}_di" bpmnElement="{element_id}">'
            f'<dc:Bounds x="{x:.0f}" y="{y:.0f}" width="{width}" height="{height}"/></bpmndi:BPMNShape>'
        )
    for flow_id, (source, target) in links.items():
        sx, sy, sw, sh = shapes[source]
        tx, ty, _tw, th = shapes[target]
        parts.append(
            f'<bpmndi:BPMNEdge id="{flow_id}_di" bpmnElement="{flow_id}">'
            f'<di:waypoint x="{sx + sw:.0f}" y="{sy + sh / 2:.0f}"/>'
            f'<di:waypoint x="{tx:.0f}" y="{ty + th / 2:.0f}"/></bpmndi:BPMNEdge>'
        )
    parts.append("</bpmndi:BPMNPlane></bpmndi:BPMNDiagram>")
    return "".join(parts)
