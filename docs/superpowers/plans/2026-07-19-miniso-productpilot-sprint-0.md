# MINISO ProductPilot Sprint 0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reproducible ProductPilot foundation that can create a project, start a bounded workflow run, persist its business state, pause at a human review gate, resume it, and expose the lifecycle through tested APIs.

**Architecture:** Create an isolated Python package under `productpilot/`. Pydantic models define immutable cross-layer contracts, a SQLite repository persists project/run/review records, LangGraph owns deterministic workflow routing with an official in-memory checkpointer for the first process-local graph, and FastAPI exposes thin validated endpoints. Repository and checkpointer construction remain injectable so PostgreSQL and durable LangGraph checkpoints can replace local adapters without changing domain models or routes.

**Tech Stack:** Python 3.12, FastAPI 0.128+, Pydantic 2.x, LangGraph 1.x, pytest 8-9, standard-library SQLite, Uvicorn, Docker Compose specification

---

## File Map

```text
productpilot/
├── pyproject.toml                     # package metadata, runtime/test dependencies
├── README.md                          # local startup and Sprint 0 acceptance commands
├── compose.yaml                       # PostgreSQL and MinIO future-compatible services
├── data/fixtures/sprint0_project.json # deterministic smoke-test input
├── src/productpilot/
│   ├── __init__.py
│   ├── api.py                         # FastAPI composition and lifespan
│   ├── domain.py                      # enums and Pydantic domain contracts
│   ├── repository.py                  # repository protocol and SQLite adapter
│   ├── workflow.py                    # LangGraph state and bounded graph
│   └── service.py                     # application orchestration
└── tests/
    ├── conftest.py                    # temporary database and API fixtures
    ├── test_domain.py                 # schema validation and JSON schema tests
    ├── test_repository.py             # SQLite persistence tests
    ├── test_workflow.py               # pause/resume and state-transition tests
    ├── test_api.py                    # API contract tests
    └── test_smoke.py                  # end-to-end Sprint 0 acceptance
```

## Task 1: Isolated Package Scaffold

**Files:**
- Create: `productpilot/pyproject.toml`
- Create: `productpilot/src/productpilot/__init__.py`
- Create: `productpilot/tests/test_package.py`

- [ ] **Step 1: Write the failing package import test**

```python
def test_package_exposes_version() -> None:
    import productpilot

    assert productpilot.__version__ == "0.1.0"
```

- [ ] **Step 2: Run the test and verify import failure**

Run: `python -m pytest productpilot/tests/test_package.py -v`

Expected: FAIL with `ModuleNotFoundError: No module named 'productpilot'`.

- [ ] **Step 3: Add package metadata and dependencies**

```toml
[build-system]
requires = ["setuptools>=69,<80"]
build-backend = "setuptools.build_meta"

[project]
name = "miniso-productpilot"
version = "0.1.0"
requires-python = ">=3.12,<3.13"
dependencies = [
  "fastapi>=0.128,<1",
  "langgraph>=1.0,<2",
  "pydantic>=2.10,<3",
  "uvicorn[standard]>=0.34,<1",
]

[project.optional-dependencies]
test = [
  "httpx>=0.28,<1",
  "pytest>=8.3,<10",
  "pytest-cov>=6,<8",
]

[tool.pytest.ini_options]
addopts = "-q --strict-markers"
testpaths = ["tests"]

[tool.setuptools]
package-dir = {"" = "src"}

[tool.setuptools.packages.find]
where = ["src"]
```

```python
__version__ = "0.1.0"
```

- [ ] **Step 4: Install the package and rerun the test**

Run: `python -m pip install -e "./productpilot[test]"`

Expected: installation succeeds without modifying packages outside the ProductPilot environment.

Run: `python -m pytest productpilot/tests/test_package.py -v`

Expected: PASS.

- [ ] **Step 5: Commit the scaffold**

```bash
git add productpilot/pyproject.toml productpilot/src/productpilot/__init__.py productpilot/tests/test_package.py
git commit -m "build: scaffold ProductPilot package"
```

## Task 2: Strict Domain Contracts

**Files:**
- Create: `productpilot/src/productpilot/domain.py`
- Create: `productpilot/tests/test_domain.py`

- [ ] **Step 1: Write failing validation tests**

```python
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from productpilot.domain import ProjectCreate, RunRecord, RunState


def test_project_rejects_empty_categories() -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(
            name="桌面收纳试点",
            categories=[],
            regions=["CN-SH"],
            price_band_cny=(19, 39),
        )


def test_project_rejects_reversed_price_band() -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(
            name="桌面收纳试点",
            categories=["桌面收纳"],
            regions=["CN-SH"],
            price_band_cny=(39, 19),
        )


def test_run_json_schema_contains_state_enum() -> None:
    schema = RunRecord.model_json_schema()
    assert "RunState" in schema["$defs"]
    assert RunState.TREND_REVIEW.value in schema["$defs"]["RunState"]["enum"]
```

- [ ] **Step 2: Run tests and verify missing models**

Run: `python -m pytest productpilot/tests/test_domain.py -v`

Expected: FAIL because `productpilot.domain` does not exist.

- [ ] **Step 3: Implement enums and models**

```python
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


NonEmptyText = Annotated[str, Field(min_length=1, max_length=200)]


class RunState(StrEnum):
    CREATED = "CREATED"
    EVIDENCE_READY = "EVIDENCE_READY"
    TREND_REVIEW = "TREND_REVIEW"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class ReviewDecision(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: NonEmptyText
    categories: Annotated[list[NonEmptyText], Field(min_length=1)]
    regions: Annotated[list[NonEmptyText], Field(min_length=1)]
    price_band_cny: tuple[Annotated[int, Field(ge=0)], Annotated[int, Field(gt=0)]]

    @model_validator(mode="after")
    def validate_price_band(self) -> "ProjectCreate":
        if self.price_band_cny[0] >= self.price_band_cny[1]:
            raise ValueError("price_band_cny minimum must be lower than maximum")
        return self


class ProjectRecord(ProjectCreate):
    id: UUID = Field(default_factory=uuid4)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RunRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    thread_id: str
    state: RunState = RunState.CREATED
    checkpoint: dict[str, object] = Field(default_factory=dict)
    error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: ReviewDecision
    comment: Annotated[str, Field(max_length=1000)] = ""


class ReviewRecord(ReviewCreate):
    id: UUID = Field(default_factory=uuid4)
    run_id: UUID
    gate: NonEmptyText
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
```

- [ ] **Step 4: Run domain tests**

Run: `python -m pytest productpilot/tests/test_domain.py -v`

Expected: all tests PASS.

- [ ] **Step 5: Commit domain contracts**

```bash
git add productpilot/src/productpilot/domain.py productpilot/tests/test_domain.py
git commit -m "feat: define ProductPilot domain contracts"
```

## Task 3: SQLite Persistence Adapter

**Files:**
- Create: `productpilot/src/productpilot/repository.py`
- Create: `productpilot/tests/test_repository.py`

- [ ] **Step 1: Write failing persistence test**

```python
from productpilot.domain import ProjectCreate, RunRecord, RunState
from productpilot.repository import SqliteRepository


def test_run_survives_repository_reopen(tmp_path) -> None:
    database = tmp_path / "productpilot.db"
    first = SqliteRepository(database)
    first.initialize()
    project = first.create_project(
        ProjectCreate(
            name="桌面收纳试点",
            categories=["桌面收纳"],
            regions=["CN-SH"],
            price_band_cny=(19, 39),
        )
    )
    run = first.create_run(project.id)
    first.update_run(run.id, RunState.TREND_REVIEW, {"evidence_count": 0})
    first.close()

    second = SqliteRepository(database)
    restored = second.get_run(run.id)

    assert restored.state is RunState.TREND_REVIEW
    assert restored.checkpoint == {"evidence_count": 0}
```

- [ ] **Step 2: Run test and verify repository is missing**

Run: `python -m pytest productpilot/tests/test_repository.py -v`

Expected: FAIL because `SqliteRepository` is not defined.

- [ ] **Step 3: Implement repository protocol and adapter**

Implement `ProjectRepository` as a `Protocol` with `create_project`, `get_project`, `create_run`, `get_run`, `update_run`, and `add_review`. Implement `SqliteRepository` using one `sqlite3.Connection`, `row_factory=sqlite3.Row`, foreign keys enabled, JSON encoded with `json.dumps`, UUIDs stored as text, and datetimes stored as ISO 8601 UTC strings.

Use this schema exactly:

```sql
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
```

`update_run` must execute a single parameterized `UPDATE`, commit once, and raise `KeyError` when `cursor.rowcount != 1`. All deserialization must pass through `ProjectRecord.model_validate` or `RunRecord.model_validate`; never return raw dictionaries.

- [ ] **Step 4: Add negative tests**

```python
import pytest
from uuid import uuid4


def test_get_unknown_run_raises_key_error(repository) -> None:
    with pytest.raises(KeyError):
        repository.get_run(uuid4())


def test_update_unknown_run_raises_key_error(repository) -> None:
    with pytest.raises(KeyError):
        repository.update_run(uuid4(), RunState.FAILED, {}, "missing")
```

- [ ] **Step 5: Run repository tests**

Run: `python -m pytest productpilot/tests/test_repository.py -v`

Expected: all tests PASS, including reopen persistence.

- [ ] **Step 6: Commit persistence adapter**

```bash
git add productpilot/src/productpilot/repository.py productpilot/tests/test_repository.py
git commit -m "feat: persist ProductPilot runs in SQLite"
```

## Task 4: Bounded LangGraph Workflow

**Files:**
- Create: `productpilot/src/productpilot/workflow.py`
- Create: `productpilot/tests/test_workflow.py`

- [ ] **Step 1: Write failing transition tests**

```python
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from productpilot.workflow import build_sprint0_graph


def test_graph_pauses_for_trend_review() -> None:
    graph = build_sprint0_graph(InMemorySaver())
    config = {"configurable": {"thread_id": "run-1"}}

    result = graph.invoke({"state": "CREATED", "events": []}, config)

    assert result["state"] == "TREND_REVIEW"


def test_approved_graph_resumes_to_completed() -> None:
    graph = build_sprint0_graph(InMemorySaver())
    config = {"configurable": {"thread_id": "run-2"}}
    graph.invoke({"state": "CREATED", "events": []}, config)

    result = graph.invoke(Command(resume={"decision": "APPROVE"}), config)

    assert result["state"] == "COMPLETED"
    assert result["events"][-1] == "trend_approved"
```

- [ ] **Step 2: Run tests and verify graph builder is missing**

Run: `python -m pytest productpilot/tests/test_workflow.py -v`

Expected: FAIL because `build_sprint0_graph` is not defined.

- [ ] **Step 3: Implement the minimal bounded graph**

```python
from typing import Annotated, TypedDict
import operator

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class Sprint0State(TypedDict):
    state: str
    events: Annotated[list[str], operator.add]


def prepare_evidence(state: Sprint0State) -> dict[str, object]:
    return {"state": "EVIDENCE_READY", "events": ["evidence_prepared"]}


def enter_trend_review(state: Sprint0State) -> dict[str, object]:
    return {"state": "TREND_REVIEW", "events": ["trend_review_requested"]}


def trend_review(state: Sprint0State) -> dict[str, object]:
    response = interrupt({"gate": "TREND_REVIEW", "allowed": ["APPROVE", "REJECT"]})
    approved = response["decision"] == "APPROVE"
    return {
        "state": "COMPLETED" if approved else "FAILED",
        "events": ["trend_approved" if approved else "trend_rejected"],
    }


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
```

- [ ] **Step 4: Add rejection and thread-isolation tests**

Test that `REJECT` finishes in `FAILED`, and that `run-3` cannot resume the interrupt created for `run-2`. Use a fresh `thread_id` for each test.

- [ ] **Step 5: Run workflow tests**

Run: `python -m pytest productpilot/tests/test_workflow.py -v`

Expected: all tests PASS; no network or LLM credential is required.

- [ ] **Step 6: Commit workflow**

```bash
git add productpilot/src/productpilot/workflow.py productpilot/tests/test_workflow.py
git commit -m "feat: add bounded Sprint 0 workflow"
```

## Task 5: Application Service and FastAPI Contract

**Files:**
- Create: `productpilot/src/productpilot/service.py`
- Create: `productpilot/src/productpilot/api.py`
- Create: `productpilot/tests/conftest.py`
- Create: `productpilot/tests/test_api.py`

- [ ] **Step 1: Write failing API lifecycle test**

```python
def test_project_run_review_lifecycle(client) -> None:
    project_response = client.post(
        "/projects",
        json={
            "name": "桌面收纳试点",
            "categories": ["桌面收纳"],
            "regions": ["CN-SH"],
            "price_band_cny": [19, 39],
        },
    )
    assert project_response.status_code == 201
    project_id = project_response.json()["id"]

    run_response = client.post(f"/projects/{project_id}/runs")
    assert run_response.status_code == 202
    run_id = run_response.json()["id"]
    assert run_response.json()["state"] == "TREND_REVIEW"

    review_response = client.post(
        f"/runs/{run_id}/reviews/TREND_REVIEW",
        json={"decision": "APPROVE", "comment": "证据可进入下一阶段"},
    )
    assert review_response.status_code == 200
    assert review_response.json()["state"] == "COMPLETED"

    restored = client.get(f"/runs/{run_id}")
    assert restored.status_code == 200
    assert restored.json()["state"] == "COMPLETED"
```

- [ ] **Step 2: Run test and verify API is missing**

Run: `python -m pytest productpilot/tests/test_api.py -v`

Expected: FAIL because `productpilot.api` does not exist.

- [ ] **Step 3: Implement application service**

`ProductPilotService` owns a repository, one compiled graph, and a lock protecting the process-local checkpointer. Its public contract is `create_project(command: ProjectCreate) -> ProjectRecord`, `start_run(project_id: UUID) -> RunRecord`, `get_run(run_id: UUID) -> RunRecord`, and `review(run_id: UUID, gate: str, command: ReviewCreate) -> RunRecord`.

`start_run` must create the repository record first, invoke the graph with `thread_id=run.thread_id`, then persist the returned business state and event list. `review` must reject gates other than `TREND_REVIEW`, store the review record, resume with `Command(resume={"decision": command.decision.value})`, and persist the terminal state. Convert missing IDs to a domain `NotFoundError` and invalid state transitions to `ConflictError`.

- [ ] **Step 4: Implement FastAPI routers**

Create `projects_router` and `runs_router`. Bind these exact contracts: `POST /projects` receives `ProjectCreate`, returns `ProjectRecord`, and uses status 201; `POST /projects/{project_id}/runs` returns `RunRecord` with status 202; `GET /runs/{run_id}` returns `RunRecord`; `POST /runs/{run_id}/reviews/{gate}` receives `ReviewCreate` and returns the updated `RunRecord`.

Register exception handlers returning `404` for `NotFoundError` and `409` for `ConflictError`. Build the application through `create_app(database_path: Path) -> FastAPI`; tests inject a temporary path. Export `app = create_app(Path(os.getenv("PRODUCTPILOT_DB", "productpilot.db")))` so the documented Uvicorn command has a real import target.

- [ ] **Step 5: Add API failure tests**

Test these exact cases: empty category returns `422`; unknown project returns `404`; reviewing a run twice returns `409`; unsupported gate returns `409`; unknown run returns `404`.

- [ ] **Step 6: Run API tests**

Run: `python -m pytest productpilot/tests/test_api.py -v`

Expected: all lifecycle and failure tests PASS.

- [ ] **Step 7: Commit service and API**

```bash
git add productpilot/src/productpilot/service.py productpilot/src/productpilot/api.py productpilot/tests/conftest.py productpilot/tests/test_api.py
git commit -m "feat: expose ProductPilot Sprint 0 lifecycle API"
```

## Task 6: Reproducible Smoke Test and Infrastructure Contract

**Files:**
- Create: `productpilot/data/fixtures/sprint0_project.json`
- Create: `productpilot/compose.yaml`
- Create: `productpilot/README.md`
- Create: `productpilot/tests/test_smoke.py`

- [ ] **Step 1: Add deterministic input fixture**

```json
{
  "name": "桌面收纳试点",
  "categories": ["桌面收纳"],
  "regions": ["CN-SH"],
  "price_band_cny": [19, 39]
}
```

- [ ] **Step 2: Write end-to-end smoke test**

Load the JSON fixture, create a project, start a run, assert `TREND_REVIEW`, close the first app/repository, create a second app pointing at the same SQLite file, assert the run still exists, then approve it and assert `COMPLETED`. Because the official Sprint 0 graph checkpointer is process-local, construct the second service with a workflow recovery helper that reconstructs the pending graph from the persisted `RunRecord.checkpoint` before applying the review.

Run: `python -m pytest productpilot/tests/test_smoke.py -v`

Expected before recovery helper: FAIL because the second graph has no pending interrupt.

- [ ] **Step 3: Implement process-restart recovery**

Add `restore_pending_run(run: RunRecord)` to `ProductPilotService`. For `TREND_REVIEW`, invoke the deterministic graph from its initial input with the same `thread_id` to recreate the interrupt, verify the new state is `TREND_REVIEW`, and only then accept `Command(resume=review_payload)`. This is a Sprint 0 compatibility bridge; tag the checkpoint payload with `{"workflow_version": "sprint0-v1"}` so a later durable LangGraph checkpointer can replace it safely.

- [ ] **Step 4: Add future-compatible compose services**

```yaml
services:
  postgres:
    image: postgres:17-alpine
    environment:
      POSTGRES_DB: productpilot
      POSTGRES_USER: productpilot
      POSTGRES_PASSWORD: productpilot-local
    ports:
      - "5432:5432"
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U productpilot"]
      interval: 5s
      timeout: 3s
      retries: 10
    volumes:
      - productpilot_postgres:/var/lib/postgresql/data

  minio:
    image: minio/minio:latest
    command: server /data --console-address ":9001"
    environment:
      MINIO_ROOT_USER: productpilot
      MINIO_ROOT_PASSWORD: productpilot-local-secret
    ports:
      - "9000:9000"
      - "9001:9001"
    volumes:
      - productpilot_minio:/data

volumes:
  productpilot_postgres:
  productpilot_minio:
```

The application must not depend on these services in Sprint 0. Document that this machine currently lacks Docker, so `docker compose config` and container health checks must run once Docker Desktop is installed.

- [ ] **Step 5: Document exact local commands**

`README.md` must include:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".[test]"
.\.venv\Scripts\python -m pytest -v
.\.venv\Scripts\python -m uvicorn productpilot.api:app --reload
```

Document endpoints, SQLite location, fixture path, Sprint 0 limitations, and the production adapter boundary.

- [ ] **Step 6: Run complete quality gate**

Run: `python -m pytest productpilot/tests -v --cov=productpilot --cov-report=term-missing`

Expected: all tests PASS and coverage is at least 85%.

Run: `python -m compileall -q productpilot/src`

Expected: exit code 0 with no output.

Run when Docker becomes available: `docker compose -f productpilot/compose.yaml config`

Expected: normalized Compose configuration and exit code 0.

- [ ] **Step 7: Commit Sprint 0 acceptance assets**

```bash
git add productpilot/data/fixtures/sprint0_project.json productpilot/compose.yaml productpilot/README.md productpilot/tests/test_smoke.py productpilot/src/productpilot/service.py
git commit -m "test: verify ProductPilot Sprint 0 recovery"
```

## Sprint 0 Definition of Done

- A clean Python 3.12 environment installs from `productpilot/pyproject.toml`.
- Invalid project inputs fail before reaching the repository.
- Project, run, checkpoint payload, and review survive repository reopen.
- The workflow pauses at `TREND_REVIEW`, accepts only a valid review, and resumes deterministically.
- HTTP responses are Pydantic-validated and expose no raw database rows.
- Missing resources return 404 and invalid transitions return 409.
- The end-to-end fixture passes after application restart without an LLM or network connection.
- Full tests pass with at least 85% coverage.
- Compose syntax is committed; runtime validation is explicitly pending Docker installation.
- No existing root Agent or prompt-library files are modified.
