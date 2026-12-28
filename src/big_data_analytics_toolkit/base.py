"""What every provider shares. Nothing here may depend on a specific database."""

import hashlib
from abc import ABC, abstractmethod
from typing import Optional

import pandas as pd
from dotenv import find_dotenv, load_dotenv


class ResultTooLargeError(Exception):
    """Raised when `fetch` would pull more rows than `max_rows`."""


def load_env() -> None:
    """Load `.env` from the working directory or its closest parent that has one.

    Variables that are already set in the environment are kept.
    """
    # usecwd: by default dotenv searches from this file, i.e. site-packages.
    load_dotenv(find_dotenv(usecwd=True))


class SQLClient(ABC):
    """Base class for providers. Implement the abstract methods to add one.

    Subclasses that define `__init__` should call `super().__init__()` before
    reading environment variables or connecting, so that `.env` is loaded.
    """

    # `get_client` treats the provider as configured if any of these is set.
    env_vars: tuple[str, ...] = ()

    def __init__(self) -> None:
        load_env()

    @abstractmethod
    def fetch(self, sql: str, max_rows: Optional[int] = 10_000_000) -> pd.DataFrame:
        """Run `sql` and return the result as a DataFrame.

        Must raise ResultTooLargeError rather than return more than `max_rows`
        rows, and avoid downloading the full result to find out. If the database
        doesn't report a row count up front, read at most `max_rows + 1` rows.
        `max_rows=None` disables the check.
        """

    def save(self, sql: str, name: str, reuse: bool = False) -> str:
        """Run `sql` and write the result to table `name`.

        Replaces any existing table with that name, whoever created it.

        Returns the table's full name, quoted and ready to drop into SQL:
            joined = client.save("select ...", "user_orders")
            client.fetch(f"select count(*) from {joined}")

        With `reuse=True` the query is skipped if the existing table was built
        from the same SQL and none of the tables it reads from have changed since.
        Don't use it for SQL that depends on the current time, such as
        `current_date()`: the text stays the same, so you would get old results.
        """
        location = self._save_location()
        if "." in name:
            raise ValueError(
                f"`name` should be a bare table name, got {name!r}. "
                f"Tables are saved in {location}."
            )

        table_id = f"{location}.{name}"
        table_ref = self._quote(table_id)
        query_hash = hashlib.sha256(sql.strip().encode()).hexdigest()[:32]

        if reuse:
            stale_reason = self._stale_reason(sql, table_id, query_hash)
            if stale_reason is None:
                print(f"Reusing {table_ref} (query and source tables unchanged).")
                return table_ref
            print(f"Rebuilding {table_ref}: {stale_reason}.")

        self._write_table(sql, table_id, query_hash)
        return table_ref

    @abstractmethod
    def _save_location(self) -> str:
        """Return the unquoted prefix of saved tables, e.g. "project.dataset".

        Raise ValueError if the client isn't configured with one.
        """

    @abstractmethod
    def _quote(self, table_id: str) -> str:
        """Quote a full table name for use in SQL."""

    @abstractmethod
    def _write_table(self, sql: str, table_id: str, query_hash: str) -> None:
        """Create or replace `table_id` with the result of `sql`.

        Store `query_hash` with the table so `_stale_reason` can compare it.
        """

    @abstractmethod
    def _stale_reason(self, sql: str, table_id: str, query_hash: str) -> Optional[str]:
        """Return why the saved table can't be reused, or None if it can.

        If the database can't tell, return a reason, so the table is rebuilt.
        """
