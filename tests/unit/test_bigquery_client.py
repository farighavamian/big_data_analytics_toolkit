"""Unit tests for BQClient. BigQuery is mocked; nothing here touches the network."""

import hashlib
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from google.api_core.exceptions import NotFound

import big_data_analytics_toolkit
from big_data_analytics_toolkit import BQClient, ResultTooLargeError, Table, get_client

DATASET = "proj.ds"
SQL = "select 1 as x"
BUILT_AT = datetime(2026, 1, 1, tzinfo=timezone.utc)


def query_hash(sql: str) -> str:
    return hashlib.sha256(sql.strip().encode()).hexdigest()[:32]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    """Isolate tests from the developer's environment and `.env` file."""
    with patch.dict(os.environ):  # also undoes what load_dotenv sets
        os.environ.pop("BIGQUERY_PROJECT", None)
        os.environ.pop("BIGQUERY_DATASET", None)
        monkeypatch.chdir(tmp_path)
        yield


@pytest.fixture
def client_cls():
    """The mocked google.cloud.bigquery.Client class."""
    with patch("big_data_analytics_toolkit.bigquery.bigquery.Client") as cls:
        cls.side_effect = lambda project: cls.return_value
        cls.return_value.project = "proj"
        yield cls


@pytest.fixture
def gcp(client_cls):
    """The mocked google.cloud.bigquery.Client instance."""
    return client_cls.return_value


@pytest.fixture
def bq(gcp):
    return BQClient(project="proj", dataset=DATASET)


def make_table(labels=None, modified=BUILT_AT, full_table_id="proj:ds.t"):
    table = MagicMock()
    table.labels = labels
    table.modified = modified
    table.full_table_id = full_table_id
    return table


# --------------------------------------------------------------------------- init


def test_package_exports():
    assert big_data_analytics_toolkit.__version__
    assert big_data_analytics_toolkit.BQClient is BQClient


def test_init_uses_arguments(client_cls):
    bq = BQClient(project="proj", dataset="other-proj.ds")
    client_cls.assert_called_once_with("proj")
    assert bq.dataset == "other-proj.ds"


def test_init_adds_project_to_bare_dataset(client_cls):
    assert BQClient(project="proj", dataset="ds").dataset == "proj.ds"


def test_init_reads_environment(client_cls, monkeypatch):
    monkeypatch.setenv("BIGQUERY_PROJECT", "proj")
    monkeypatch.setenv("BIGQUERY_DATASET", "env_ds")
    bq = BQClient()
    client_cls.assert_called_once_with("proj")
    assert bq.dataset == "proj.env_ds"


def test_init_reads_dotenv_from_parent_of_working_directory(client_cls, monkeypatch, tmp_path):
    (tmp_path / ".env").write_text("BIGQUERY_PROJECT=proj\nBIGQUERY_DATASET=file_ds\n")
    (tmp_path / "notebooks").mkdir()
    monkeypatch.chdir(tmp_path / "notebooks")
    bq = BQClient()
    client_cls.assert_called_once_with("proj")
    assert bq.dataset == "proj.file_ds"


def test_init_precedence_is_argument_then_environment_then_dotenv(
    client_cls, monkeypatch, tmp_path
):
    (tmp_path / ".env").write_text("BIGQUERY_DATASET=file_ds\n")
    monkeypatch.setenv("BIGQUERY_DATASET", "env_ds")
    assert BQClient().dataset == "proj.env_ds"
    assert BQClient(dataset="arg_ds").dataset == "proj.arg_ds"


def test_get_client_builds_bqclient_from_dotenv(client_cls, tmp_path):
    (tmp_path / ".env").write_text("BIGQUERY_PROJECT=proj\nBIGQUERY_DATASET=file_ds\n")
    client = get_client()
    assert isinstance(client, BQClient)
    client_cls.assert_called_once_with("proj")
    assert client.dataset == "proj.file_ds"
    assert get_client(dataset="arg_ds").dataset == "proj.arg_ds"


def test_init_without_configuration(client_cls, gcp):
    bq = BQClient()
    client_cls.assert_called_once_with(None)  # Google picks the default project
    assert bq.dataset is None
    with pytest.raises(ValueError, match="BIGQUERY_DATASET"):
        bq.save(SQL, "my_table")
    gcp.query_and_wait.assert_not_called()


# --------------------------------------------------------------------------- fetch


def mock_result(gcp, total_rows, df=None):
    rows = gcp.query.return_value.result.return_value
    rows.total_rows = total_rows
    rows.to_dataframe.return_value = df if df is not None else pd.DataFrame()
    return rows


def test_fetch_returns_dataframe(bq, gcp):
    df = pd.DataFrame({"x": [1, 2]})
    mock_result(gcp, total_rows=2, df=df)

    result = bq.fetch(SQL)

    gcp.query.assert_called_once_with(SQL)
    pd.testing.assert_frame_equal(result, df)


def test_fetch_at_limit_is_allowed(bq, gcp):
    mock_result(gcp, total_rows=5)
    bq.fetch(SQL, max_rows=5)


def test_fetch_over_limit_raises_without_downloading(bq, gcp):
    rows = mock_result(gcp, total_rows=6)

    with pytest.raises(ResultTooLargeError, match="6 rows"):
        bq.fetch(SQL, max_rows=5)
    rows.to_dataframe.assert_not_called()


def test_fetch_default_limit_is_ten_million(bq, gcp):
    mock_result(gcp, total_rows=10_000_001)
    with pytest.raises(ResultTooLargeError):
        bq.fetch(SQL)


def test_fetch_max_rows_none_disables_check(bq, gcp):
    rows = mock_result(gcp, total_rows=10**12)
    bq.fetch(SQL, max_rows=None)
    rows.to_dataframe.assert_called_once()


# --------------------------------------------------------------------------- save


def test_save_rejects_dotted_name(bq, gcp):
    with pytest.raises(ValueError, match="bare table name"):
        bq.save(SQL, "other_ds.table")
    gcp.query_and_wait.assert_not_called()


def test_save_writes_to_dataset_and_returns_ref(bq, gcp):
    gcp.get_table.return_value = make_table(labels=None)

    ref = bq.save(SQL, "my_table")

    assert ref == f"`{DATASET}.my_table`"
    (sql,), kwargs = gcp.query_and_wait.call_args
    assert sql == SQL
    job_config = kwargs["job_config"]
    assert job_config.destination.path.endswith("/datasets/ds/tables/my_table")
    assert job_config.write_disposition == "WRITE_TRUNCATE"


def test_save_labels_table_with_query_hash(bq, gcp):
    table = make_table(labels=None)
    gcp.get_table.return_value = table

    bq.save(SQL, "my_table")

    assert table.labels == {"query_hash": query_hash(SQL)}
    gcp.update_table.assert_called_once_with(table, ["labels"])


def test_save_keeps_existing_labels(bq, gcp):
    table = make_table(labels={"owner": "me", "query_hash": "old"})
    gcp.get_table.return_value = table

    bq.save(SQL, "my_table")

    assert table.labels == {"owner": "me", "query_hash": query_hash(SQL)}


def test_query_hash_ignores_surrounding_whitespace(bq, gcp):
    table = make_table()
    gcp.get_table.return_value = table

    bq.save(f"\n   {SQL}  \n", "my_table")

    assert table.labels["query_hash"] == query_hash(SQL)


# --------------------------------------------------------------------------- save(reuse=True)


def setup_reuse(gcp, saved, sources):
    """`saved` is the existing saved table (or an exception); `sources` maps
    source table path -> table mock (or exception) returned by get_table."""
    refs = []
    for path in sources:
        ref = MagicMock()
        ref.path = path
        refs.append(ref)
    gcp.query.return_value.referenced_tables = refs

    def get_table(ref):
        if isinstance(ref, str):  # the saved table
            # once rebuilt, save() reads the new table back to label it
            result = make_table() if gcp.query_and_wait.called else saved
        else:
            result = sources[ref.path]
        if isinstance(result, Exception):
            raise result
        return result

    gcp.get_table.side_effect = get_table


def test_reuse_skips_query_when_up_to_date(bq, gcp, capsys):
    saved = make_table(labels={"query_hash": query_hash(SQL)}, modified=BUILT_AT)
    source = make_table(modified=BUILT_AT - timedelta(hours=1))
    setup_reuse(gcp, saved, {"/src": source})

    ref = bq.save(SQL, "my_table", reuse=True)

    assert ref == f"`{DATASET}.my_table`"
    gcp.query_and_wait.assert_not_called()
    gcp.update_table.assert_not_called()
    assert "Reusing" in capsys.readouterr().out
    # the freshness check must be a dry run that bypasses the cache
    job_config = gcp.query.call_args.kwargs["job_config"]
    assert job_config.dry_run is True
    assert job_config.use_query_cache is False


def test_reuse_with_no_source_tables(bq, gcp):
    saved = make_table(labels={"query_hash": query_hash(SQL)})
    setup_reuse(gcp, saved, {})

    bq.save(SQL, "my_table", reuse=True)

    gcp.query_and_wait.assert_not_called()


@pytest.mark.parametrize(
    "saved, sources, reason",
    [
        pytest.param(
            NotFound("nope"), {}, "table does not exist", id="missing-table"
        ),
        pytest.param(
            make_table(labels=None), {}, "query changed", id="no-labels"
        ),
        pytest.param(
            make_table(labels={"query_hash": "different"}), {}, "query changed",
            id="different-query",
        ),
        pytest.param(
            make_table(labels={"query_hash": query_hash(SQL)}),
            {"/src": make_table(modified=BUILT_AT + timedelta(seconds=1),
                                full_table_id="proj:ds.src")},
            "source table proj:ds.src changed",
            id="source-newer",
        ),
        pytest.param(
            make_table(labels={"query_hash": query_hash(SQL)}),
            {"/src": make_table(modified=None, full_table_id="proj:ds.src")},
            "source table proj:ds.src changed",
            id="source-modified-unknown",
        ),
        pytest.param(
            make_table(labels={"query_hash": query_hash(SQL)}),
            {"/src": PermissionError("denied")},
            "could not check source table /src",
            id="source-unreadable",
        ),
    ],
)
def test_reuse_rebuilds_when_stale(bq, gcp, capsys, saved, sources, reason):
    setup_reuse(gcp, saved, sources)

    bq.save(SQL, "my_table", reuse=True)

    gcp.query_and_wait.assert_called_once()
    assert f"Rebuilding `{DATASET}.my_table`: {reason}." in capsys.readouterr().out


def test_reuse_skips_dry_run_when_query_changed(bq, gcp):
    setup_reuse(gcp, make_table(labels={"query_hash": "different"}), {})

    bq.save(SQL, "my_table", reuse=True)

    gcp.query.assert_not_called()


# --------------------------------------------------------------------------- literals


@pytest.mark.parametrize(
    "value, expected",
    [
        ("O'Brien", r"'O\'Brien'"),
        ("a\\", r"'a\\'"),
        ("\\' or 1=1 --", r"'\\\' or 1=1 --'"),
        ("a\r\nb", r"'a\r\nb'"),
        (Decimal("1.5"), "NUMERIC '1.5'"),
        (Decimal("0.1234567891"), "BIGNUMERIC '0.1234567891'"),
        (Decimal(10) ** 29, f"BIGNUMERIC '1{'0' * 29}'"),
        (datetime(2026, 1, 2, 3, 4), "DATETIME '2026-01-02 03:04:00'"),
        (BUILT_AT, "TIMESTAMP '2026-01-01 00:00:00+00:00'"),
        (["ES", 1], "('ES', 1)"),
        (Table("p.d.t"), "`p.d.t`"),
    ],
)
def test_literals(bq, value, expected):
    assert bq.render("{{ x }}", {"x": value}) == expected
