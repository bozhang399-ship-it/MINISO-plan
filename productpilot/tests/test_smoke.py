import json
from pathlib import Path

from fastapi.testclient import TestClient

from productpilot.api import create_app


FIXTURE = Path(__file__).parents[1] / "data" / "fixtures" / "sprint0_project.json"


def test_run_can_resume_after_application_restart(tmp_path) -> None:
    database = tmp_path / "productpilot.db"
    project_payload = json.loads(FIXTURE.read_text(encoding="utf-8"))

    with TestClient(create_app(database)) as first_client:
        project_response = first_client.post("/projects", json=project_payload)
        assert project_response.status_code == 201
        project_id = project_response.json()["id"]

        run_response = first_client.post(f"/projects/{project_id}/runs")
        assert run_response.status_code == 202
        run_id = run_response.json()["id"]
        assert run_response.json()["state"] == "TREND_REVIEW"
        assert run_response.json()["checkpoint"]["pending"] is True

    with TestClient(create_app(database)) as second_client:
        restored = second_client.get(f"/runs/{run_id}")
        assert restored.status_code == 200
        assert restored.json()["state"] == "TREND_REVIEW"

        review_response = second_client.post(
            f"/runs/{run_id}/reviews/TREND_REVIEW",
            json={"decision": "APPROVE", "comment": "重启后继续"},
        )

        assert review_response.status_code == 200
        assert review_response.json()["state"] == "COMPLETED"
        assert review_response.json()["checkpoint"]["pending"] is False
        assert review_response.json()["checkpoint"]["events"][-1] == "trend_approved"
