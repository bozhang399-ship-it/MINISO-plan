from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from productpilot.workflow import build_sprint0_graph


def config(thread_id: str) -> dict[str, dict[str, str]]:
    return {"configurable": {"thread_id": thread_id}}


def test_graph_pauses_for_trend_review() -> None:
    graph = build_sprint0_graph(InMemorySaver())

    result = graph.invoke(
        {"state": "CREATED", "events": []},
        config("run-1"),
    )

    assert result["state"] == "TREND_REVIEW"
    assert result["events"] == [
        "evidence_prepared",
        "trend_review_requested",
    ]
    assert result["__interrupt__"]


def test_approved_graph_resumes_to_completed() -> None:
    graph = build_sprint0_graph(InMemorySaver())
    run_config = config("run-2")
    graph.invoke({"state": "CREATED", "events": []}, run_config)

    result = graph.invoke(Command(resume={"decision": "APPROVE"}), run_config)

    assert result["state"] == "COMPLETED"
    assert result["events"][-1] == "trend_approved"


def test_rejected_graph_resumes_to_failed() -> None:
    graph = build_sprint0_graph(InMemorySaver())
    run_config = config("run-3")
    graph.invoke({"state": "CREATED", "events": []}, run_config)

    result = graph.invoke(Command(resume={"decision": "REJECT"}), run_config)

    assert result["state"] == "FAILED"
    assert result["events"][-1] == "trend_rejected"


def test_thread_ids_isolate_pending_reviews() -> None:
    graph = build_sprint0_graph(InMemorySaver())
    graph.invoke({"state": "CREATED", "events": []}, config("run-a"))
    graph.invoke({"state": "CREATED", "events": []}, config("run-b"))

    approved = graph.invoke(
        Command(resume={"decision": "APPROVE"}),
        config("run-a"),
    )
    still_pending = graph.get_state(config("run-b"))

    assert approved["state"] == "COMPLETED"
    assert still_pending.values["state"] == "TREND_REVIEW"
    assert still_pending.next == ("trend_review",)
