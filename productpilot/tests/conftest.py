from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from productpilot.api import create_app


@pytest.fixture
def client(tmp_path) -> Iterator[TestClient]:
    application = create_app(tmp_path / "productpilot.db")
    with TestClient(application) as test_client:
        yield test_client
