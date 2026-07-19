from uuid import uuid4

import pytest

from productpilot.domain import ProjectCreate, ReviewCreate, ReviewDecision, RunState
from productpilot.repository import SqliteRepository


def project_command() -> ProjectCreate:
    return ProjectCreate(
        name="桌面收纳试点",
        categories=["桌面收纳"],
        regions=["CN-SH"],
        price_band_cny=(19, 39),
    )


def test_run_survives_repository_reopen(tmp_path) -> None:
    database = tmp_path / "productpilot.db"
    first = SqliteRepository(database)
    first.initialize()
    project = first.create_project(project_command())
    run = first.create_run(project.id)
    first.update_run(
        run.id,
        RunState.TREND_REVIEW,
        {"evidence_count": 0, "events": ["trend_review_requested"]},
    )
    first.close()

    second = SqliteRepository(database)
    restored_project = second.get_project(project.id)
    restored_run = second.get_run(run.id)

    assert restored_project == project
    assert restored_run.state is RunState.TREND_REVIEW
    assert restored_run.checkpoint == {
        "evidence_count": 0,
        "events": ["trend_review_requested"],
    }
    second.close()


def test_review_survives_repository_reopen(tmp_path) -> None:
    database = tmp_path / "productpilot.db"
    first = SqliteRepository(database)
    first.initialize()
    project = first.create_project(project_command())
    run = first.create_run(project.id)
    review = first.add_review(
        run.id,
        "TREND_REVIEW",
        ReviewCreate(decision=ReviewDecision.APPROVE, comment="证据充分"),
    )
    first.close()

    second = SqliteRepository(database)

    assert second.list_reviews(run.id) == [review]
    second.close()


def test_get_unknown_run_raises_key_error(tmp_path) -> None:
    repository = SqliteRepository(tmp_path / "productpilot.db")
    repository.initialize()

    with pytest.raises(KeyError):
        repository.get_run(uuid4())

    repository.close()


def test_update_unknown_run_raises_key_error(tmp_path) -> None:
    repository = SqliteRepository(tmp_path / "productpilot.db")
    repository.initialize()

    with pytest.raises(KeyError):
        repository.update_run(uuid4(), RunState.FAILED, {}, "missing")

    repository.close()
