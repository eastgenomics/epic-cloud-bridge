import pytest

from epic_cloud_bridge.database import open_database


@pytest.fixture
def connection(tmp_path):
    """A fresh, empty results database for each test."""
    with open_database(tmp_path / "results.sqlite") as opened_connection:
        yield opened_connection
