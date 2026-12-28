import os
import uuid

import pytest

from big_data_analytics_toolkit import BQClient


@pytest.fixture(scope="session")
def bq():
    project = os.environ["ANALYTICS_TOOLKIT_IT_PROJECT"]
    dataset = os.environ["ANALYTICS_TOOLKIT_IT_DATASET"]
    return BQClient(project=project, dataset=dataset)


@pytest.fixture
def table_name(bq):
    """Factory for unique table names; the tables are deleted afterwards."""
    created = []

    def make(suffix: str = "t") -> str:
        name = f"big_data_analytics_toolkit_it_{uuid.uuid4().hex[:10]}_{suffix}"
        created.append(name)
        return name

    yield make

    for name in created:
        bq.client.delete_table(f"{bq.dataset}.{name}", not_found_ok=True)
