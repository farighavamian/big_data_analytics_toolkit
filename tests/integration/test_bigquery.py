"""Integration tests against real BigQuery.

Run with:
    ANALYTICS_TOOLKIT_IT_PROJECT=my-project \
    ANALYTICS_TOOLKIT_IT_DATASET=my_dataset \
    uv run pytest -m integration

Tables are created in that dataset with random names and deleted afterwards.
"""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from big_data_analytics_toolkit import ResultTooLargeError

pytestmark = pytest.mark.integration

THREE_ROWS = "select x from unnest([1, 2, 3]) as x"


def test_fetch_returns_dataframe(bq):
    df = bq.fetch("select 1 as a, 'b' as b, date '2026-01-02' as d")

    assert df.shape == (1, 3)
    assert df.loc[0, "a"] == 1
    assert df.loc[0, "b"] == "b"
    assert str(df.loc[0, "d"]) == "2026-01-02"


def test_fetch_enforces_max_rows(bq):
    with pytest.raises(ResultTooLargeError):
        bq.fetch(THREE_ROWS, max_rows=2)
    assert len(bq.fetch(THREE_ROWS, max_rows=3)) == 3


def test_save_then_fetch(bq, table_name):
    name = table_name()

    ref = bq.save(THREE_ROWS, name)

    assert ref == f"`{bq.dataset}.{name}`"
    df = bq.fetch(f"select sum(x) as total from {ref}")
    assert df.loc[0, "total"] == 6


def test_save_replaces_existing_table(bq, table_name):
    name = table_name()
    bq.save(THREE_ROWS, name)

    ref = bq.save("select 10 as x", name)

    assert bq.fetch(f"select x from {ref}")["x"].tolist() == [10]


def test_save_labels_table(bq, table_name):
    name = table_name()
    bq.save(THREE_ROWS, name)

    table = bq.client.get_table(f"{bq.dataset}.{name}")
    assert "query_hash" in (table.labels or {})


def test_reuse_lifecycle(bq, table_name, capsys):
    name = table_name()

    bq.save(THREE_ROWS, name, reuse=True)
    assert "table does not exist" in capsys.readouterr().out

    bq.save(THREE_ROWS, name, reuse=True)
    assert "Reusing" in capsys.readouterr().out

    bq.save("select 99 as x", name, reuse=True)
    assert "query changed" in capsys.readouterr().out


def test_reuse_rebuilds_when_source_changes(bq, table_name, capsys):
    source = bq.save(THREE_ROWS, table_name("src"))
    derived_name = table_name("derived")
    derived_sql = f"select sum(x) as total from {source}"

    bq.save(derived_sql, derived_name, reuse=True)
    bq.save(derived_sql, derived_name, reuse=True)
    capsys.readouterr()

    bq.save("select 100 as x", source.strip("`").split(".")[-1])
    derived = bq.save(derived_sql, derived_name, reuse=True)

    assert "changed" in capsys.readouterr().out
    assert bq.fetch(f"select total from {derived}").loc[0, "total"] == 100


@pytest.mark.parametrize(
    "value, sql_type",
    [
        ("O'Brien", "STRING"),
        ("\\' or 1=1 --", "STRING"),
        ("ends with \\", "STRING"),
        ("line\r\nbreak\ttab \u2028 \"double\" `back` España 🎉 {{ x }}", "STRING"),
        (-5, "INT64"),
        (0.1, "FLOAT64"),
        (-1e300, "FLOAT64"),
        (True, "BOOL"),
        (Decimal("-1.5"), "NUMERIC"),
        (Decimal("9" * 29), "NUMERIC"),
        (Decimal("0.1234567891"), "BIGNUMERIC"),
        (date(2026, 1, 2), "DATE"),
        (datetime(2026, 1, 2, 3, 4, 5, 6), "DATETIME"),
        (datetime(2026, 1, 2, 3, 4, 5, 6, tzinfo=timezone.utc), "TIMESTAMP"),
    ],
)
def test_parameter_values_reach_bigquery_unchanged(bq, value, sql_type):
    sql = bq.render("select {{ x }} as x", {"x": value})

    rows = bq.client.query(sql).result()

    legacy_names = {"INTEGER": "INT64", "FLOAT": "FLOAT64", "BOOLEAN": "BOOL"}
    field_type = rows.schema[0].field_type
    assert legacy_names.get(field_type, field_type) == sql_type
    assert next(iter(rows)).x == value


def test_sql_file_with_params(bq, table_name, tmp_path):
    source = bq.save("select x, d from unnest([1, 2, 3]) as x, unnest([date '2026-01-02']) as d",
                     table_name("src"))
    path = tmp_path / "query.sql"
    path.write_text(
        "select x from {{ source }} where d >= {{ start }} and x in {{ wanted }}"
    )
    params = {"source": source, "start": date(2026, 1, 1), "wanted": [2, 3, 4]}

    assert sorted(bq.fetch(path, params=params)["x"]) == [2, 3]

    saved = bq.save(path, table_name("out"), params=params)
    total = bq.fetch("select sum(x) as total from {{ t }}", params={"t": saved})
    assert total.loc[0, "total"] == 5
