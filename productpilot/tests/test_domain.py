import pytest
from pydantic import ValidationError

from productpilot.domain import ProjectCreate, RunRecord, RunState


def valid_project() -> dict[str, object]:
    return {
        "name": "桌面收纳试点",
        "categories": ["桌面收纳"],
        "regions": ["CN-SH"],
        "price_band_cny": (19, 39),
    }


def test_project_rejects_empty_categories() -> None:
    payload = valid_project()
    payload["categories"] = []

    with pytest.raises(ValidationError):
        ProjectCreate.model_validate(payload)


def test_project_rejects_reversed_price_band() -> None:
    payload = valid_project()
    payload["price_band_cny"] = (39, 19)

    with pytest.raises(ValidationError):
        ProjectCreate.model_validate(payload)


def test_project_rejects_unknown_fields() -> None:
    payload = valid_project()
    payload["invented"] = True

    with pytest.raises(ValidationError):
        ProjectCreate.model_validate(payload)


def test_project_strips_surrounding_whitespace() -> None:
    payload = valid_project()
    payload["name"] = "  桌面收纳试点  "

    project = ProjectCreate.model_validate(payload)

    assert project.name == "桌面收纳试点"


def test_run_json_schema_contains_state_enum() -> None:
    schema = RunRecord.model_json_schema()

    assert "RunState" in schema["$defs"]
    assert RunState.TREND_REVIEW.value in schema["$defs"]["RunState"]["enum"]
