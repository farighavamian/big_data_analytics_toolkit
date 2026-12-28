from importlib.metadata import version

from big_data_analytics_toolkit.base import ResultTooLargeError, SQLClient
from big_data_analytics_toolkit.bigquery import BQClient
from big_data_analytics_toolkit.factory import get_client
from big_data_analytics_toolkit.template import Table

__version__ = version("big-data-analytics-toolkit")
__all__ = ["BQClient", "ResultTooLargeError", "SQLClient", "Table", "__version__", "get_client"]
