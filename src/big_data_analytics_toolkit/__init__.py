from importlib.metadata import version

from big_data_analytics_toolkit.base import ResultTooLargeError, SQLClient
from big_data_analytics_toolkit.bigquery import BQClient
from big_data_analytics_toolkit.factory import get_client

__version__ = version("big-data-analytics-toolkit")
__all__ = ["BQClient", "ResultTooLargeError", "SQLClient", "__version__", "get_client"]
