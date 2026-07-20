def create_project(client) -> str:
    response = client.post(
        "/projects",
        json={
            "name": "桌面收纳试点",
            "categories": ["桌面收纳"],
            "regions": ["CN-SH"],
            "price_band_cny": [19, 39],
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_project_run_review_lifecycle(client) -> None:
    project_id = create_project(client)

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


def test_empty_category_returns_validation_error(client) -> None:
    response = client.post(
        "/projects",
        json={
            "name": "无品类",
            "categories": [],
            "regions": ["CN-SH"],
            "price_band_cny": [19, 39],
        },
    )

    assert response.status_code == 422


def test_unknown_project_returns_not_found(client) -> None:
    response = client.post(
        "/projects/00000000-0000-0000-0000-000000000000/runs"
    )

    assert response.status_code == 404


def test_reviewing_run_twice_returns_conflict(client) -> None:
    project_id = create_project(client)
    run_id = client.post(f"/projects/{project_id}/runs").json()["id"]
    payload = {"decision": "APPROVE", "comment": "通过"}

    first = client.post(f"/runs/{run_id}/reviews/TREND_REVIEW", json=payload)
    second = client.post(f"/runs/{run_id}/reviews/TREND_REVIEW", json=payload)

    assert first.status_code == 200
    assert second.status_code == 409


def test_unsupported_gate_returns_conflict(client) -> None:
    project_id = create_project(client)
    run_id = client.post(f"/projects/{project_id}/runs").json()["id"]

    response = client.post(
        f"/runs/{run_id}/reviews/CONCEPT_REVIEW",
        json={"decision": "APPROVE"},
    )

    assert response.status_code == 409


def test_unknown_run_returns_not_found(client) -> None:
    response = client.get("/runs/00000000-0000-0000-0000-000000000000")

    assert response.status_code == 404
