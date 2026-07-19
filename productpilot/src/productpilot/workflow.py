import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt


class Sprint0State(TypedDict):
    state: str
    events: Annotated[list[str], operator.add]


def prepare_evidence(state: Sprint0State) -> dict[str, object]:
    return {"state": "EVIDENCE_READY", "events": ["evidence_prepared"]}


def enter_trend_review(state: Sprint0State) -> dict[str, object]:
    return {"state": "TREND_REVIEW", "events": ["trend_review_requested"]}


def trend_review(state: Sprint0State) -> dict[str, object]:
    response = interrupt(
        {"gate": "TREND_REVIEW", "allowed": ["APPROVE", "REJECT"]}
    )
    decision = response.get("decision")
    if decision == "APPROVE":
        return {"state": "COMPLETED", "events": ["trend_approved"]}
    if decision == "REJECT":
        return {"state": "FAILED", "events": ["trend_rejected"]}
    raise ValueError(f"unsupported review decision: {decision}")


def build_sprint0_graph(checkpointer):
    builder = StateGraph(Sprint0State)
    builder.add_node("prepare_evidence", prepare_evidence)
    builder.add_node("enter_trend_review", enter_trend_review)
    builder.add_node("trend_review", trend_review)
    builder.add_edge(START, "prepare_evidence")
    builder.add_edge("prepare_evidence", "enter_trend_review")
    builder.add_edge("enter_trend_review", "trend_review")
    builder.add_edge("trend_review", END)
    return builder.compile(checkpointer=checkpointer)
