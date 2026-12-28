import os

import pytest

IT_VARS = ("ANALYTICS_TOOLKIT_IT_PROJECT", "ANALYTICS_TOOLKIT_IT_DATASET")


def pytest_collection_modifyitems(config, items):
    """Skip integration tests unless a BigQuery project and dataset are configured."""
    if all(os.environ.get(var) for var in IT_VARS):
        return
    skip = pytest.mark.skip(reason=f'set {" and ".join(IT_VARS)} to run integration tests')
    for item in items:
        if "integration" in item.keywords:
            item.add_marker(skip)
