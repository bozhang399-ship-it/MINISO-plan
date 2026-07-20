from threading import RLock
from uuid import UUID

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from productpilot.domain import (
    ProjectCreate,
    ProjectRecord,
    ReviewCreate,
    RunRecord,
    RunState,
)
from productpilot.repository import ProjectRepository
from productpilot.workflow import build_sprint0_graph


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    pass


class ProductPilotService:
    def __init__(self, repository: ProjectRepository) -> None:
        self.repository = repository
        self._checkpointer = InMemorySaver()
        self._graph = build_sprint0_graph(self._checkpointer)
        self._lock = RLock()

    def create_project(self, command: ProjectCreate) -> ProjectRecord:
        return self.repository.create_project(command)

    def start_run(self, project_id: UUID) -> RunRecord:
        try:
            self.repository.get_project(project_id)
            run = self.repository.create_run(project_id)
        except KeyError as exc:
            raise NotFoundError(str(exc)) from exc

        with self._lock:
            result = self._graph.invoke(
                {"state": RunState.CREATED.value, "events": []},
                self._config(run),
            )
        return self._persist_graph_result(run, result)

    def get_run(self, run_id: UUID) -> RunRecord:
        try:
            return self.repository.get_run(run_id)
        except KeyError as exc:
            raise NotFoundError(str(exc)) from exc

    def review(
        self,
        run_id: UUID,
        gate: str,
        command: ReviewCreate,
    ) -> RunRecord:
        run = self.get_run(run_id)
        if gate != RunState.TREND_REVIEW.value:
            raise ConflictError(f"unsupported review gate: {gate}")
        if run.state is not RunState.TREND_REVIEW:
            raise ConflictError(f"run is not awaiting review: {run.state.value}")
        with self._lock:
            self._restore_pending_run(run)
        try:
            existing_reviews = self.repository.list_reviews(run_id)
        except KeyError as exc:
            raise NotFoundError(str(exc)) from exc
        if existing_reviews:
            raise ConflictError(f"run already reviewed: {run_id}")

        self.repository.add_review(run_id, gate, command)
        with self._lock:
            try:
                result = self._graph.invoke(
                    Command(resume={"decision": command.decision.value}),
                    self._config(run),
                )
            except Exception as exc:
                self.repository.update_run(
                    run_id,
                    RunState.FAILED,
                    {"workflow_version": "sprint0-v1", "pending": False},
                    str(exc),
                )
                raise
        return self._persist_graph_result(run, result)

    @staticmethod
    def _config(run: RunRecord) -> dict[str, dict[str, str]]:
        return {"configurable": {"thread_id": run.thread_id}}

    def _restore_pending_run(self, run: RunRecord) -> None:
        snapshot = self._graph.get_state(self._config(run))
        if snapshot.next == ("trend_review",):
            return
        input_state = run.checkpoint.get("input_state")
        if not isinstance(input_state, dict):
            raise ConflictError(f"run checkpoint cannot be restored: {run.id}")
        restored = self._graph.invoke(input_state, self._config(run))
        if restored.get("state") != RunState.TREND_REVIEW.value:
            raise ConflictError(f"run checkpoint restored to unexpected state: {run.id}")
        if not restored.get("__interrupt__"):
            raise ConflictError(f"run checkpoint has no pending review: {run.id}")

    def _persist_graph_result(self, run: RunRecord, result: dict[str, object]) -> RunRecord:
        state = RunState(str(result["state"]))
        checkpoint = {
            "workflow_version": "sprint0-v1",
            "input_state": {"state": RunState.CREATED.value, "events": []},
            "state": state.value,
            "events": list(result.get("events", [])),
            "pending": bool(result.get("__interrupt__")),
        }
        return self.repository.update_run(run.id, state, checkpoint)
