# Contributing

## Running the tests

```bash
uv run pytest                 # unit tests; BigQuery is mocked, runs offline
```

Integration tests run against real BigQuery. They create tables with random names in the given dataset and delete them afterwards:

```bash
ANALYTICS_TOOLKIT_IT_PROJECT=my-project \
ANALYTICS_TOOLKIT_IT_DATASET=my_dataset \
uv run pytest -m integration
```

## Adding another provider

BigQuery is the only supported provider today. To add one, create a module for it (such as `trino.py`), subclass `SQLClient` and implement these methods; their docstrings in `base.py` describe what each must do:

- `_fetch`: run a query and return a DataFrame, respecting `max_rows`
- `_save_location`: where saved tables go, such as `catalog.schema`
- `_quote`: quote a table name for use in SQL
- `_write_table`: create or replace a table from a query, and store the query's hash with it
- `_stale_reason`: say why a saved table can't be reused, if it can't

Query parameters are written as standard SQL literals. If your database differs, override `_literal` too, and test how it escapes text.

Then set `env_vars` on the class to the variables that show the provider is configured, and register the class in `factory.py` so `get_client` can find it.

`fetch` and `save`, including parameters and `reuse=True`, then work without further code. `BQClient` in `bigquery.py` is a complete example.

## Releasing

1. Run the integration tests.
2. Set the new version with `uv version <version>`, then commit and push to `main`. A version can only be uploaded once, even if it is deleted later.
3. Optional trial: on GitHub, run the **Publish** workflow by hand (**Actions → Publish → Run workflow**). It uploads to TestPyPI.
4. Publish a GitHub release with the tag `v<version>`, such as `v0.1.0`. The **Publish** workflow then uploads it to PyPI.
