"""Unit tests for get_client, with stand-in providers that never connect."""

import os
from unittest.mock import patch

import pytest

from big_data_analytics_toolkit import BQClient, get_client
from big_data_analytics_toolkit.factory import _PROVIDERS


class FakeBQ:
    env_vars = BQClient.env_vars

    def __init__(self, **options):
        self.options = options


class FakeTrino(FakeBQ):
    env_vars = ("TRINO_HOST",)


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """Two registered providers, no settings, and no developer `.env`."""
    with (
        patch.dict(os.environ),  # also undoes what load_dotenv sets
        patch.dict(_PROVIDERS, {"bq": FakeBQ, "trino": FakeTrino}, clear=True),
    ):
        for var in (*FakeBQ.env_vars, *FakeTrino.env_vars):
            os.environ.pop(var, None)
        monkeypatch.chdir(tmp_path)
        yield


@pytest.mark.parametrize(
    "dotenv, expected",
    [
        ("BIGQUERY_PROJECT=p\n", FakeBQ),
        ("BIGQUERY_DATASET=d\n", FakeBQ),
        ("TRINO_HOST=h\n", FakeTrino),
        ("BIGQUERY_PROJECT=\nTRINO_HOST=h\n", FakeTrino),  # empty means not set
    ],
)
def test_provider_is_selected_from_dotenv(tmp_path, dotenv, expected):
    (tmp_path / ".env").write_text(dotenv)
    assert type(get_client()) is expected


def test_provider_is_selected_from_environment(monkeypatch):
    monkeypatch.setenv("TRINO_HOST", "h")
    assert type(get_client()) is FakeTrino


def test_several_configured_providers_need_a_choice(tmp_path):
    (tmp_path / ".env").write_text("BIGQUERY_PROJECT=p\nTRINO_HOST=h\n")

    with pytest.raises(ValueError, match="Several providers are configured: bq, trino"):
        get_client()
    assert type(get_client(provider="bq")) is FakeBQ
    assert type(get_client(provider="trino")) is FakeTrino


def test_nothing_configured_explains_what_to_set():
    with pytest.raises(ValueError, match="BIGQUERY_PROJECT or BIGQUERY_DATASET"):
        get_client()


def test_explicit_provider_needs_no_settings():
    assert type(get_client("bq")) is FakeBQ


def test_unknown_provider():
    with pytest.raises(ValueError, match="Unknown provider 'oracle'. Available: bq, trino"):
        get_client(provider="oracle")


def test_options_are_passed_to_the_client():
    assert get_client("bq", dataset="d").options == {"dataset": "d"}
