# MINISO ProductPilot

Sprint 0 establishes the executable foundation for the bounded multi-agent product decision engine. It contains no LLM calls and needs no external data source: the goal is to prove that domain contracts, workflow state, human review, persistence, restart recovery, and HTTP contracts work before adding trend intelligence.

## Implemented lifecycle

```text
CREATED -> EVIDENCE_READY -> TREND_REVIEW
                              | APPROVE -> COMPLETED
                              | REJECT  -> FAILED
```

Each run is stored in SQLite with a workflow version, input state, event list, pending-review flag, timestamps, and a stable LangGraph `thread_id`. If the API process restarts while a run is waiting for review, the service reconstructs the deterministic pending interrupt from the persisted checkpoint before applying the review.

## Local setup

From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e ".\productpilot[test]"
$env:PRODUCTPILOT_DB = ".\productpilot.db"
.\.venv\Scripts\python -m pytest productpilot\tests -v
.\.venv\Scripts\python -m uvicorn productpilot.api:app --reload
```

Open `http://127.0.0.1:8000/docs` for the generated OpenAPI interface.

## API lifecycle

1. `POST /projects` creates a product-development project.
2. `POST /projects/{project_id}/runs` starts the bounded graph and pauses at `TREND_REVIEW`.
3. `GET /runs/{run_id}` reads durable business state.
4. `POST /runs/{run_id}/reviews/TREND_REVIEW` resumes with `APPROVE` or `REJECT`.

Example project payload:

```json
{
  "name": "桌面收纳试点",
  "categories": ["桌面收纳"],
  "regions": ["CN-SH"],
  "price_band_cny": [19, 39]
}
```

The same payload is committed at `data/fixtures/sprint0_project.json` for offline smoke tests.

## Test commands

```powershell
$env:PYTHONPATH = "productpilot\src"
python -m pytest productpilot\tests -v --cov=productpilot --cov-report=term-missing
python -m compileall -q productpilot\src
```

The Sprint 0 quality gate is all tests passing with at least 85% line coverage.

## Infrastructure contract

`compose.yaml` defines PostgreSQL and MinIO services for later production adapters. Sprint 0 intentionally runs with standard-library SQLite and local fixture files, so it remains executable without Docker or network access.

Once Docker Desktop is installed, validate and start the services with:

```powershell
docker compose -f productpilot\compose.yaml config
docker compose -f productpilot\compose.yaml up -d
```

Docker is not installed in the current development environment, so container startup is not part of the verified Sprint 0 result.

## Sprint 0 boundaries

- No real trend collection or internal MINISO data integration.
- No LLM call, embedding model, or vector search.
- The LangGraph checkpointer is process-local; durable business checkpoints live in SQLite, and deterministic replay restores a pending Sprint 0 review after restart.
- PostgreSQL and MinIO adapters are planned after the local contract is stable.
- Project and run APIs are unauthenticated for local development only.
