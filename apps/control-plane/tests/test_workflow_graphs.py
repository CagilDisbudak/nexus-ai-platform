"""Workflow graph validation and BPMN compilation (WF-001 to WF-003, BPM-002)."""

from __future__ import annotations

import copy
import uuid
import xml.etree.ElementTree as ET
from typing import Any

import pytest

from nexus_control.workflows.bpmn import compile_bpmn, process_key
from nexus_control.workflows.nodes import NODE_TYPES, catalog
from nexus_control.workflows.templates import TEMPLATES
from nexus_control.workflows.validation import required_permissions, validate_graph

NS = {"b": "http://www.omg.org/spec/BPMN/20100524/MODEL"}
FLOWABLE = "{http://flowable.org/bpmn}"


def _codes(graph: dict[str, Any]) -> set[str]:
    return {problem.code for problem in validate_graph(graph)}


def test_the_catalog_covers_every_node_type_of_the_brief() -> None:
    assert {node["label"] for node in catalog()} == {
        "Start", "End", "LLM", "Agent", "Supervisor", "RAG", "MCP Tool", "HTTP Request", "Condition", "Switch",
        "Parallel", "Join", "Human Approval", "Delay", "Transform", "Notification", "Error Handler",
        "Subworkflow", "Code Analysis", "Sandbox Execution", "Evaluation",
    }  # fmt: skip
    external = {node["type"] for node in catalog() if node["external_write"]}
    assert external == {"mcp_tool", "http_request"}
    assert all(node["default_retries"] == 0 for node in catalog() if node["external_write"])


@pytest.mark.parametrize("key", sorted(TEMPLATES))
def test_templates_are_valid_and_compile(key: str) -> None:
    graph = TEMPLATES[key]["graph"]
    assert validate_graph(graph) == []
    xml = compile_bpmn(graph, key="wf_test", name=TEMPLATES[key]["name"])
    root = ET.fromstring(xml)
    process = root.find("b:process", NS)
    assert process is not None
    assert process.get("id") == "wf_test"
    tasks = process.findall("b:serviceTask", NS)
    work = [
        n
        for n in graph["nodes"]
        if NODE_TYPES[n["type"]].kind in {"task", "condition", "switch", "approval"}
    ]
    assert {task.get("id") for task in tasks} == {n["id"] for n in work}
    assert all(task.get(f"{FLOWABLE}type") == "external-worker" for task in tasks)
    flows = process.findall("b:sequenceFlow", NS)
    ids = {element.get("id") for element in process}
    assert all(flow.get("sourceRef") in ids and flow.get("targetRef") in ids for flow in flows)


def test_branching_constructs_compile_to_gateways_on_worker_variables() -> None:
    graph = TEMPLATES["banking_api_change_request"]["graph"]
    root = ET.fromstring(compile_bpmn(graph, key="wf_bank", name="Bank"))
    process = root.find("b:process", NS)
    assert process is not None
    conditions = {
        flow.get("targetRef"): (flow.findtext("b:conditionExpression", namespaces=NS) or "")
        for flow in process.findall("b:sequenceFlow", NS)
    }
    assert conditions["approve"] == "${check_result == true}"
    assert conditions["refused"] in {
        "${check_result == false}",
        "${approve_decision == 'rejected'}",
    }
    assert conditions["cooling"] == "${approve_decision == 'approved'}"
    # The user's expression is never sent to Flowable.
    assert "25000" not in ET.tostring(process, encoding="unicode")
    timer = process.find(
        "b:intermediateCatchEvent[@id='cooling']/b:timerEventDefinition/b:timeDuration", NS
    )
    assert timer is not None
    assert timer.text == "PT1M"
    assert root.find("b:message[@id='approval_approve']", NS) is not None
    wait = process.find(
        "b:intermediateCatchEvent[@id='approve__wait']/b:messageEventDefinition", NS
    )
    assert wait is not None
    assert wait.get("messageRef") == "approval_approve"


def test_parallel_switch_error_and_subworkflow_compile() -> None:
    graph = TEMPLATES["security_incident_review"]["graph"]
    process = ET.fromstring(compile_bpmn(graph, key="wf_sec", name="Sec")).find("b:process", NS)
    assert process is not None
    assert {g.get("id") for g in process.findall("b:parallelGateway", NS)} == {"fork", "join"}
    boundary = process.find("b:boundaryEvent", NS)
    assert boundary is not None
    assert boundary.get("attachedToRef") == "assess"
    switch = TEMPLATES["support_escalation"]["graph"]
    process = ET.fromstring(compile_bpmn(switch, key="wf_sw", name="Sw")).find("b:process", NS)
    assert process is not None
    expressions = sorted(
        (flow.findtext("b:conditionExpression", namespaces=NS) or "")
        for flow in process.findall("b:sequenceFlow", NS)
        if flow.get("sourceRef") == "route__gw"
    )
    assert expressions == ["${route_branch == 'normal'}", "${route_branch == 'urgent'}"]
    sub = {
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "child", "type": "subworkflow", "config": {"workflow": "abc"}},
            {"id": "end", "type": "end"},
        ],
        "edges": [
            {"id": "a", "source": "start", "target": "child"},
            {"id": "b", "source": "child", "target": "end"},
        ],
    }
    assert validate_graph(sub) == []
    xml = compile_bpmn(sub, key="wf_parent", name="P", subprocess_keys={"abc": "wf_child"})
    call = ET.fromstring(xml).find("b:process/b:callActivity", NS)
    assert call is not None
    assert call.get("calledElement") == "wf_child"


def test_labels_are_escaped() -> None:
    graph = copy.deepcopy(TEMPLATES["document_approval"]["graph"])
    graph["nodes"][1]["label"] = '"/><script>alert(1)</script>'
    xml = compile_bpmn(graph, key="wf_x", name='x" onload="y')
    assert "<script>" not in xml
    ET.fromstring(xml)  # still well-formed


def _base() -> dict[str, Any]:
    return copy.deepcopy(TEMPLATES["banking_api_change_request"]["graph"])


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda g: g["nodes"].append({"id": "start2", "type": "start"}), "start_count"),
        (lambda g: g["nodes"].__setitem__(0, {**g["nodes"][0], "type": "nope"}), "unknown_type"),
        (lambda g: g["nodes"][1]["config"].update(expression="__import__('os')"), "invalid_expression"),
        (lambda g: g["nodes"][1]["config"].pop("expression"), "missing_expression"),
        (lambda g: g["nodes"][3]["config"].update(duration="10 minutes"), "invalid_duration"),
        (lambda g: g["nodes"][4].update(retry={"max_attempts": 2}), "unsafe_retry"),
        (lambda g: g["nodes"][4].update(timeout_seconds=99999), "invalid_timeout"),
        (lambda g: g["edges"].append({"id": "loop", "source": "cooling", "target": "approve"}), "cycle"),
        (lambda g: g["edges"].append({"id": "x", "source": "start", "target": "ghost"}), "dangling_edge"),
        (lambda g: g["edges"].pop(1), "condition_edges"),
        (lambda g: g["nodes"].append({"id": "orphan", "type": "notification",
                                      "config": {"message": "m"}}), "unreachable"),
        (lambda g: g["nodes"][0].update(id="Bad Id"), "invalid_id"),
        (lambda g: g["nodes"][4]["config"].pop("server"), "missing_config"),
    ],
)  # fmt: skip
def test_invalid_graphs_report_problems(mutate: Any, code: str) -> None:
    graph = _base()
    mutate(graph)
    assert code in _codes(graph)


def test_structural_problems_without_an_end_or_with_merges() -> None:
    graph = {
        "nodes": [
            {"id": "start", "type": "start"},
            {"id": "fork", "type": "parallel"},
            {"id": "a", "type": "notification", "config": {"message": "a"}},
            {"id": "b", "type": "notification", "config": {"message": "b"}},
            {"id": "wait", "type": "delay", "config": {"duration": "PT1S"}},
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "fork"},
            {"id": "e2", "source": "fork", "target": "a"},
            {"id": "e3", "source": "fork", "target": "b"},
            {"id": "e4", "source": "a", "target": "wait"},
            {"id": "e5", "source": "b", "target": "wait"},
        ],
    }
    codes = _codes(graph)
    assert {"no_end", "merge_without_join", "dead_end"} <= codes


def test_required_permissions_are_the_union_of_node_requirements() -> None:
    assert required_permissions(TEMPLATES["security_incident_review"]["graph"]) == [
        "knowledge:query", "model:invoke", "sandbox:execute", "tool:execute_write", "workflow:execute",
    ]  # fmt: skip


def test_process_keys_are_stable_identifiers() -> None:
    definition = uuid.UUID("0193b7c2-0000-7000-8000-000000000001")
    assert process_key(definition) == "wf_0193b7c2000070008000000000000001"


@pytest.mark.parametrize("key", sorted(TEMPLATES))
def test_every_element_and_flow_has_a_diagram_shape(key: str) -> None:
    root = ET.fromstring(compile_bpmn(TEMPLATES[key]["graph"], key="wf_di", name="DI"))
    di = "{http://www.omg.org/spec/BPMN/20100524/DI}"
    process = root.find("b:process", NS)
    assert process is not None
    elements = {child.get("id") for child in process if not child.tag.endswith("sequenceFlow")}
    flows = {child.get("id") for child in process if child.tag.endswith("sequenceFlow")}
    shapes = {shape.get("bpmnElement") for shape in root.iter(f"{di}BPMNShape")}
    edges = {edge.get("bpmnElement") for edge in root.iter(f"{di}BPMNEdge")}
    assert elements == shapes
    assert flows == edges
