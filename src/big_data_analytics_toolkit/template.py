"""SQL files and `{{ name }}` placeholders. Nothing here depends on a database."""

import os
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Optional, Union

SQL = Union[str, "os.PathLike[str]"]

_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_]\w*)\s*\}\}")
_QUOTES = "'\"`"


class Table(str):
    """A table name to use as a query parameter, such as Table("my_dataset.orders").

    `name` is the unquoted name. The string itself is `quoted` if given, which is
    how `save` returns names that are ready to drop into SQL.
    """

    name: str

    def __new__(cls, name: str, quoted: Optional[str] = None) -> "Table":
        if not name or re.search(r"['\"`\\\r\n]", name):
            raise ValueError(
                f"Invalid table name {name!r}. Write it without quotes, "
                "for example Table('my_dataset.orders')."
            )
        table = super().__new__(cls, name if quoted is None else quoted)
        table.name = name
        return table

    def __getnewargs__(self) -> tuple[str, str]:  # type: ignore[override]
        return self.name, str(self)  # for copy and pickle


def render(
    sql: SQL, params: Optional[Mapping[str, Any]], to_sql: Callable[[Any], str]
) -> str:
    """Read `sql` if it is a path, and replace its placeholders using `to_sql`.

    A string without `params` is returned untouched, whatever it contains.
    """
    if isinstance(sql, str):
        if params is None:
            return sql
        text = sql
    else:
        text = Path(sql).read_text(encoding="utf-8-sig")
    params = params or {}

    names = set(_PLACEHOLDER.findall(text))
    if missing := sorted(names - params.keys()):
        raise ValueError(f"Missing query parameters: {', '.join(missing)}.")
    if unused := sorted(str(name) for name in params.keys() - names):
        raise ValueError(f"Parameters not used in the query: {', '.join(unused)}.")

    def replace(match: re.Match[str]) -> str:
        name = match[1]
        before = text[max(match.start() - 1, 0) : match.start()]
        after = text[match.end() : match.end() + 1]
        if (before and before in _QUOTES) or (after and after in _QUOTES):
            raise ValueError(
                f"Remove the quotes around {match[0]}; they are added automatically."
            )
        try:
            return to_sql(params[name])
        except (TypeError, ValueError) as error:
            raise type(error)(f"Query parameter {name!r}: {error}") from None

    # One pass, so placeholders inside a value are not replaced again.
    return _PLACEHOLDER.sub(replace, text)
