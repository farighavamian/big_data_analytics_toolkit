"""Unit tests for SQL files and parameters, using standard SQL literals."""

import copy
import pickle
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from big_data_analytics_toolkit import SQLClient, Table


class StandardClient(SQLClient):
    """A provider that keeps the default literals."""

    def __init__(self):  # no `.env` needed
        pass

    def _quote(self, table_id):
        return ".".join(f'"{part}"' for part in table_id.split("."))

    def _fetch(self, sql, max_rows): ...
    def _save_location(self): ...
    def _write_table(self, sql, table_id, query_hash): ...
    def _stale_reason(self, sql, table_id, query_hash): ...


@pytest.fixture
def render():
    return StandardClient().render


@pytest.mark.parametrize(
    "value, expected",
    [
        ("ES", "'ES'"),
        ("", "''"),
        ("O'Brien", "'O''Brien'"),
        ("x' or 1=1 --", "'x'' or 1=1 --'"),
        ("{{ x }}", "'{{ x }}'"),
        (r"\1", r"'\1'"),
        (5, "5"),
        (-5, "(-5)"),
        (1.5, "1.5E0"),
        (-1.5, "(-1.5E0)"),
        (1e-7, "1e-07"),
        (True, "TRUE"),
        (False, "FALSE"),
        (None, "NULL"),
        (pd.NA, "NULL"),
        (pd.NaT, "NULL"),
        (Decimal("1.10"), "DECIMAL '1.10'"),
        (Decimal("1E+3"), "DECIMAL '1000'"),
        (date(2026, 1, 2), "DATE '2026-01-02'"),
        (datetime(2026, 1, 2, 3, 4), "TIMESTAMP '2026-01-02 03:04:00'"),
        (
            datetime(2026, 1, 2, 3, 4, tzinfo=timezone(timedelta(hours=2))),
            "TIMESTAMP '2026-01-02 01:04:00+00:00'",
        ),
        (pd.Timestamp("2026-01-02"), "TIMESTAMP '2026-01-02 00:00:00'"),
        (np.int64(5), "5"),
        (np.float64(1.5), "1.5E0"),
        (np.bool_(True), "TRUE"),
        (np.str_("ES"), "'ES'"),
        (np.datetime64("2026-01-02"), "TIMESTAMP '2026-01-02 00:00:00'"),
        (["ES", "I'T"], "('ES', 'I''T')"),
        ((1, 2), "(1, 2)"),
        (Table("my_dataset.orders"), '"my_dataset"."orders"'),
        (Table("a.b", quoted="`a.b`"), '"a"."b"'),
    ],
)
def test_values(render, value, expected):
    assert render("{{ x }}", {"x": value}) == expected


@pytest.mark.parametrize(
    "value, error, message",
    [
        ([], ValueError, "empty list"),
        (float("nan"), ValueError, "can't be used"),
        (float("inf"), ValueError, "can't be used"),
        (Decimal("NaN"), ValueError, "can't be used"),
        (pd.Timestamp("2026-01-01 00:00:00.000000001"), ValueError, "nanoseconds"),
        ({"ES"}, TypeError, "set"),
        ({"a": 1}, TypeError, "dict"),
        (b"x", TypeError, "bytes"),
        (timedelta(days=1), TypeError, "timedelta"),
        (np.timedelta64(1, "D"), TypeError, "timedelta64"),
        (np.array([1]), TypeError, "ndarray"),
        (pd.Series([1]), TypeError, "Series"),
        ([[1]], TypeError, "plain values"),
        ([Table("t")], TypeError, "plain values"),
    ],
)
def test_unsupported_values_name_the_parameter(render, value, error, message):
    with pytest.raises(error, match=f"Query parameter 'x': .*{message}"):
        render("{{ x }}", {"x": value})


def test_placeholder_spacing_and_repeats(render):
    assert render("{{a}} {{  a  }} {{ b }}", {"a": 1, "b": 2}) == "1 1 2"


def test_values_are_not_rendered_again(render):
    assert render("{{ a }}, {{ b }}", {"a": "{{ b }}", "b": 1}) == "'{{ b }}', 1"


def test_missing_parameters_are_all_named(render):
    with pytest.raises(ValueError, match="Missing query parameters: a, c"):
        render("{{ a }} {{ b }} {{ c }}", {"b": 1})


def test_unused_parameters_are_ignored(render):
    params = {"x": 1, "other": 2, "unsupported": object()}
    assert render("select {{ x }}", params) == "select 1"
    assert render("select 1", params) == "select 1"


def test_misspelled_parameter_is_reported_as_missing(render):
    with pytest.raises(ValueError, match="Missing query parameters: country"):
        render("{{ country }}", {"contry": 1})


@pytest.mark.parametrize("sql", ["'{{ x }}'", '"{{ x }}"', "`{{ x }}`", "'%{{ x }}'"])
def test_quoted_placeholder_is_rejected(render, sql):
    with pytest.raises(ValueError, match="Remove the quotes"):
        render(sql, {"x": "ES"})


def test_string_without_params_is_untouched(render):
    sql = "select '{{ x }}', r'\\d{2}'"
    assert render(sql) == sql


def test_other_braces_are_kept(render):
    assert render("r'\\d{2}' '{\"a\": 1}' {{ x }}", {"x": 1}) == "r'\\d{2}' '{\"a\": 1}' 1"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_file(render, tmp_path, encoding):
    path = tmp_path / "q.sql"
    path.write_text("select 'España', {{ x }}", encoding=encoding)
    assert render(path, {"x": 1}) == "select 'España', 1"


def test_file_without_params_still_reports_missing_ones(render, tmp_path):
    path = tmp_path / "q.sql"
    path.write_text("select {{ x }}")
    with pytest.raises(ValueError, match="Missing query parameters: x"):
        render(path)


def test_file_not_found(render, tmp_path):
    with pytest.raises(FileNotFoundError):
        render(tmp_path / "missing.sql")


@pytest.mark.parametrize("name", ["", "a`b", 'a"b', "a'b", "a\\b", "a\nb"])
def test_table_rejects_unsafe_names(name):
    with pytest.raises(ValueError, match="Invalid table name"):
        Table(name)


def test_table_can_be_copied():
    table = Table("a.b", quoted="`a.b`")
    for clone in (copy.deepcopy(table), pickle.loads(pickle.dumps(table))):
        assert (clone, clone.name, type(clone)) == ("`a.b`", "a.b", Table)
