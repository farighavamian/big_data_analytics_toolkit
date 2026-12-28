"""Unit tests for the provider-independent logic, using an in-memory provider."""

import pandas as pd
import pytest

from big_data_analytics_toolkit import SQLClient

SQL = "select 1 as x"


class FakeClient(SQLClient):
    """Remembers what was written; quotes names differently from BigQuery."""

    def __init__(self):
        super().__init__()
        self.tables = {}  # table_id -> query_hash
        self.writes = []  # (sql, table_id)

    def fetch(self, sql, max_rows=10_000_000):
        return pd.DataFrame()

    def _save_location(self):
        return "catalog.schema"

    def _quote(self, table_id):
        return ".".join(f'"{part}"' for part in table_id.split("."))

    def _write_table(self, sql, table_id, query_hash):
        self.writes.append((sql, table_id))
        self.tables[table_id] = query_hash

    def _stale_reason(self, sql, table_id, query_hash):
        if self.tables.get(table_id) != query_hash:
            return "query changed"
        return None


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # keep the developer's `.env` out of the tests
    return FakeClient()


def test_save_writes_table_and_returns_provider_quoting(client):
    assert client.save(SQL, "t") == '"catalog"."schema"."t"'
    assert client.writes == [(SQL, "catalog.schema.t")]


def test_save_without_reuse_always_writes(client):
    client.save(SQL, "t")
    client.save(SQL, "t")
    assert len(client.writes) == 2


def test_reuse_skips_write_when_fresh(client, capsys):
    client.save(SQL, "t")

    # surrounding whitespace doesn't make it a different query
    assert client.save(f"\n {SQL} \n", "t", reuse=True) == '"catalog"."schema"."t"'

    assert len(client.writes) == 1
    assert 'Reusing "catalog"."schema"."t"' in capsys.readouterr().out


def test_reuse_rebuilds_and_prints_reason_when_stale(client, capsys):
    client.save(SQL, "t")

    client.save("select 2 as x", "t", reuse=True)

    assert client.writes[-1] == ("select 2 as x", "catalog.schema.t")
    assert 'Rebuilding "catalog"."schema"."t": query changed.' in capsys.readouterr().out


def test_dotted_name_is_rejected_before_writing(client):
    with pytest.raises(ValueError, match="Tables are saved in catalog.schema"):
        client.save(SQL, "other.t")
    assert client.writes == []


def test_incomplete_provider_cannot_be_instantiated():
    class Incomplete(SQLClient):
        def fetch(self, sql, max_rows=None):
            return pd.DataFrame()

    with pytest.raises(TypeError, match="_write_table"):
        Incomplete()
