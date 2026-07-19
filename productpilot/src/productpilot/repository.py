import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Protocol
from uuid import UUID, uuid4

from productpilot.domain import (
    ProjectCreate,
    ProjectRecord,
    ReviewCreate,
    ReviewRecord,
    RunRecord,
    RunState,
)


class ProjectRepository(Protocol):
    def create_project(self, command: ProjectCreate) -> ProjectRecord: ...

    def get_project(self, project_id: UUID) -> ProjectRecord: ...

    def create_run(self, project_id: UUID) -> RunRecord: ...

    def get_run(self, run_id: UUID) -> RunRecord: ...

    def update_run(
        self,
        run_id: UUID,
        state: RunState,
        checkpoint: dict[str, object],
        error: str | None = None,
    ) -> RunRecord: ...

    def add_review(
        self,
        run_id: UUID,
        gate: str,
        command: ReviewCreate,
    ) -> ReviewRecord: ...

    def list_reviews(self, run_id: UUID) -> list[ReviewRecord]: ...


class SqliteRepository:
    def __init__(self, database: str | Path) -> None:
        database_name = str(database)
        if database_name != ":memory:":
            Path(database_name).parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(database_name, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._lock = RLock()

    def initialize(self) -> None:
        schema = """
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            thread_id TEXT NOT NULL UNIQUE,
            state TEXT NOT NULL,
            checkpoint TEXT NOT NULL,
            error TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reviews (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES runs(id),
            gate TEXT NOT NULL,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
        with self._lock:
            self._connection.executescript(schema)
            self._connection.commit()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def create_project(self, command: ProjectCreate) -> ProjectRecord:
        project = ProjectRecord(**command.model_dump())
        payload = json.dumps(project.model_dump(mode="json"), ensure_ascii=False)
        with self._lock:
            self._connection.execute(
                "INSERT INTO projects (id, payload, created_at) VALUES (?, ?, ?)",
                (str(project.id), payload, project.created_at.isoformat()),
            )
            self._connection.commit()
        return project

    def get_project(self, project_id: UUID) -> ProjectRecord:
        with self._lock:
            row = self._connection.execute(
                "SELECT payload FROM projects WHERE id = ?",
                (str(project_id),),
            ).fetchone()
        if row is None:
            raise KeyError(f"project not found: {project_id}")
        return ProjectRecord.model_validate(json.loads(row["payload"]))

    def create_run(self, project_id: UUID) -> RunRecord:
        self.get_project(project_id)
        run_id = uuid4()
        run = RunRecord(
            id=run_id,
            project_id=project_id,
            thread_id=f"run-{run_id}",
        )
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO runs (
                    id, project_id, thread_id, state, checkpoint, error,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(run.id),
                    str(run.project_id),
                    run.thread_id,
                    run.state.value,
                    json.dumps(run.checkpoint, ensure_ascii=False),
                    run.error,
                    run.created_at.isoformat(),
                    run.updated_at.isoformat(),
                ),
            )
            self._connection.commit()
        return run

    def get_run(self, run_id: UUID) -> RunRecord:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM runs WHERE id = ?",
                (str(run_id),),
            ).fetchone()
        if row is None:
            raise KeyError(f"run not found: {run_id}")
        return self._run_from_row(row)

    def update_run(
        self,
        run_id: UUID,
        state: RunState,
        checkpoint: dict[str, object],
        error: str | None = None,
    ) -> RunRecord:
        updated_at = datetime.now(UTC)
        with self._lock:
            cursor = self._connection.execute(
                """
                UPDATE runs
                SET state = ?, checkpoint = ?, error = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    state.value,
                    json.dumps(checkpoint, ensure_ascii=False),
                    error,
                    updated_at.isoformat(),
                    str(run_id),
                ),
            )
            if cursor.rowcount != 1:
                self._connection.rollback()
                raise KeyError(f"run not found: {run_id}")
            self._connection.commit()
        return self.get_run(run_id)

    def add_review(
        self,
        run_id: UUID,
        gate: str,
        command: ReviewCreate,
    ) -> ReviewRecord:
        self.get_run(run_id)
        review = ReviewRecord(run_id=run_id, gate=gate, **command.model_dump())
        payload = json.dumps(review.model_dump(mode="json"), ensure_ascii=False)
        with self._lock:
            self._connection.execute(
                """
                INSERT INTO reviews (id, run_id, gate, payload, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    str(review.id),
                    str(review.run_id),
                    review.gate,
                    payload,
                    review.created_at.isoformat(),
                ),
            )
            self._connection.commit()
        return review

    def list_reviews(self, run_id: UUID) -> list[ReviewRecord]:
        self.get_run(run_id)
        with self._lock:
            rows = self._connection.execute(
                "SELECT payload FROM reviews WHERE run_id = ? ORDER BY created_at, id",
                (str(run_id),),
            ).fetchall()
        return [ReviewRecord.model_validate(json.loads(row["payload"])) for row in rows]

    @staticmethod
    def _run_from_row(row: sqlite3.Row) -> RunRecord:
        return RunRecord.model_validate(
            {
                "id": row["id"],
                "project_id": row["project_id"],
                "thread_id": row["thread_id"],
                "state": row["state"],
                "checkpoint": json.loads(row["checkpoint"]),
                "error": row["error"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )
