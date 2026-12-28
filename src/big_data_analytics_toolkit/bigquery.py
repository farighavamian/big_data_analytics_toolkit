import os
from typing import Optional

import pandas as pd
from google.api_core.exceptions import NotFound
from google.cloud import bigquery

from big_data_analytics_toolkit.base import ResultTooLargeError, SQLClient

_QUERY_HASH_LABEL = "query_hash"


class BQClient(SQLClient):
    env_vars = ("BIGQUERY_PROJECT", "BIGQUERY_DATASET")

    def __init__(
        self,
        project: Optional[str] = None,
        dataset: Optional[str] = None,
    ) -> None:
        """Connect to BigQuery.

        `project` is the Google Cloud project that runs the queries. `dataset` is
        where `save` writes tables: either "my_dataset" (in `project`) or
        "other-project.my_dataset". It is only needed for `save`.

        Anything not passed is read from BIGQUERY_PROJECT and BIGQUERY_DATASET,
        set in the environment or in a `.env` file in the working directory or one
        of its parents. Without a project, Google's default project is used.
        """
        super().__init__()  # loads `.env`
        project = project or os.environ.get("BIGQUERY_PROJECT") or None
        dataset = dataset or os.environ.get("BIGQUERY_DATASET") or None

        self.client = bigquery.Client(project)
        if dataset and "." not in dataset:
            dataset = f"{self.client.project}.{dataset}"
        self.dataset = dataset

    def fetch(self, sql: str, max_rows: Optional[int] = 10_000_000) -> pd.DataFrame:
        """Run `sql` and return the result as a DataFrame.

        Raises ResultTooLargeError before downloading anything if the result has
        more than `max_rows` rows. Pass `max_rows=None` to disable the check.
        """
        rows = self.client.query(sql).result()
        if max_rows is not None and rows.total_rows > max_rows:
            raise ResultTooLargeError(
                f"Query returned {rows.total_rows:,} rows (max_rows={max_rows:,}). "
                "Aggregate or filter it further, persist it with `save(...)` and "
                "query the saved table, or raise `max_rows`."
            )
        return rows.to_dataframe()

    def _save_location(self) -> str:
        if not self.dataset:
            raise ValueError(
                "`save` needs a dataset to write to. Pass `dataset=` to BQClient "
                "or set BIGQUERY_DATASET."
            )
        return self.dataset

    def _quote(self, table_id: str) -> str:
        return f"`{table_id}`"

    def _write_table(self, sql: str, table_id: str, query_hash: str) -> None:
        job_config = bigquery.QueryJobConfig(
            destination=table_id,
            write_disposition="WRITE_TRUNCATE",
        )
        self.client.query_and_wait(sql, job_config=job_config)

        table = self.client.get_table(table_id)
        table.labels = {**(table.labels or {}), _QUERY_HASH_LABEL: query_hash}
        self.client.update_table(table, ["labels"])

    def _stale_reason(self, sql: str, table_id: str, query_hash: str) -> Optional[str]:
        try:
            saved = self.client.get_table(table_id)
        except NotFound:
            return "table does not exist"

        if (saved.labels or {}).get(_QUERY_HASH_LABEL) != query_hash:
            return "query changed"

        dry_run = self.client.query(
            sql, job_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False)
        )
        for ref in dry_run.referenced_tables:
            try:
                source = self.client.get_table(ref)
            except Exception:
                return f"could not check source table {ref.path}"
            if source.modified is None or source.modified > saved.modified:
                return f"source table {source.full_table_id} changed"

        return None
