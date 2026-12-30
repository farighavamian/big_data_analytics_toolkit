"""What every provider shares. Nothing here may depend on a specific database."""

import hashlib
import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Optional

import pandas as pd
from dotenv import find_dotenv, load_dotenv

from big_data_analytics_toolkit import template
from big_data_analytics_toolkit.template import SQL, Table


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

    def fetch(
        self,
        sql: SQL,
        max_rows: Optional[int] = 10_000_000,
        *,
        params: Optional[Mapping[str, Any]] = None,
    ) -> pd.DataFrame:
        """Run a query and return the result as a DataFrame.

        `sql` is SQL text, or a `Path` to a file. `params` fills in its
        `{{ name }}` placeholders; see `render`.

        Raises ResultTooLargeError if the result has more than `max_rows` rows.
        Pass `max_rows=None` to disable the check.
        """
        return self._fetch(self.render(sql, params), max_rows)

    def render(self, sql: SQL, params: Optional[Mapping[str, Any]] = None) -> str:
        """Return the SQL that `fetch` and `save` would run, without running it.

        Each `{{ name }}` in `sql` is replaced by `params["name"]`, written as SQL
        for this database: text, numbers, booleans, dates, datetimes and None as
        literals, a list or tuple as `(a, b)` for use with `in`, and a `Table` as
        a quoted table name. Don't put quotes around placeholders.

        Raises ValueError if parameters are missing. Parameters the query doesn't
        use are ignored. A string without `params` is returned as it is.
        """
        return template.render(sql, params, self._to_sql)

    def _to_sql(self, value: Any) -> str:
        if isinstance(value, Table):
            return self._quote(value.name)
        if isinstance(value, (list, tuple)):
            if not value:
                raise ValueError("an empty list can't be used in SQL.")
            if any(isinstance(item, (Table, list, tuple)) for item in value):
                raise TypeError("a list can only contain plain values.")
            return f"({', '.join(self._to_sql(item) for item in value)})"

        if getattr(value, "ndim", None) == 0 and hasattr(value, "dtype"):  # NumPy scalar
            if value.dtype.kind == "M":
                value = pd.Timestamp(value)
            elif value.dtype.kind != "m":
                value = value.item()
        if value is None or value is pd.NaT or value is pd.NA:
            return "NULL"
        if isinstance(value, (float, Decimal)) and not math.isfinite(value):
            raise ValueError(f"{value} can't be used in SQL.")
        if getattr(value, "nanosecond", 0):
            raise ValueError("nanoseconds are not supported; round the timestamp first.")
        return self._literal(value)

    def _literal(self, value: Any) -> str:
        """Write a single, non-null value as a literal, escaped for this database.

        This is standard SQL. Override it for the types a database writes
        differently, and call `super()._literal(value)` for the rest.
        """
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, (int, float)):
            number = repr(float(value)) if isinstance(value, float) else str(int(value))
            if isinstance(value, float) and "e" not in number:
                number += "E0"  # without an exponent, standard SQL reads a decimal
            # Parentheses, so that `x -{{ n }}` can't turn into a `--` comment
            return f"({number})" if number.startswith("-") else number
        if isinstance(value, Decimal):
            return f"DECIMAL '{value:f}'"
        if isinstance(value, str):
            return "'" + value.replace("'", "''") + "'"
        if isinstance(value, datetime):
            if value.tzinfo is not None:
                value = value.astimezone(timezone.utc)
            return f"TIMESTAMP '{value.isoformat(sep=' ')}'"
        if isinstance(value, date):
            return f"DATE '{value.isoformat()}'"
        raise TypeError(
            f"values of type {type(value).__name__} are not supported. "
            "Convert it first, for example to a list, str or number."
        )

    @abstractmethod
    def _fetch(self, sql: str, max_rows: Optional[int]) -> pd.DataFrame:
        """Run `sql` and return the result as a DataFrame.

        Must raise ResultTooLargeError rather than return more than `max_rows`
        rows, and avoid downloading the full result to find out. If the database
        doesn't report a row count up front, read at most `max_rows + 1` rows.
        `max_rows=None` disables the check.
        """

    def save(
        self,
        sql: SQL,
        name: str,
        reuse: bool = False,
        *,
        params: Optional[Mapping[str, Any]] = None,
    ) -> Table:
        """Run a query and write the result to table `name`.

        `sql` is SQL text, or a `Path` to a file. `params` fills in its
        `{{ name }}` placeholders; see `render`.

        Replaces any existing table with that name, whoever created it.

        Returns the table's full name, quoted and ready to drop into SQL:
            joined = client.save("select ...", "user_orders")
            client.fetch(f"select count(*) from {joined}")
        It can also be passed to another query in `params`.

        With `reuse=True` the query is skipped if the existing table was built
        from the same SQL and parameters, and none of the tables it reads from have changed since.
        Don't use it for SQL that depends on the current time, such as
        `current_date()`: the text stays the same, so you would get old results.
        """
        query = self.render(sql, params)
        location = self._save_location()
        if "." in name:
            raise ValueError(
                f"`name` should be a bare table name, got {name!r}. "
                f"Tables are saved in {location}."
            )

        table_id = f"{location}.{name}"
        table_ref = Table(table_id, quoted=self._quote(table_id))
        query_hash = hashlib.sha256(query.strip().encode()).hexdigest()[:32]

        if reuse:
            stale_reason = self._stale_reason(query, table_id, query_hash)
            if stale_reason is None:
                print(f"Reusing {table_ref} (query and source tables unchanged).")
                return table_ref
            print(f"Rebuilding {table_ref}: {stale_reason}.")

        self._write_table(query, table_id, query_hash)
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
