# big-data-analytics-toolkit

Helpers for analyzing big data in BigQuery from Python and pandas.

## Installation

Requires Python 3.11 or newer.

```bash
pip install big-data-analytics-toolkit
```

## Authentication

The client uses Google's [Application Default Credentials](https://cloud.google.com/docs/authentication/application-default-credentials). Log in once with:

```bash
gcloud auth application-default login
```

To use a service account instead, point `GOOGLE_APPLICATION_CREDENTIALS` at its key file.

## Configuration

Put your provider's settings in a `.env` file in your working directory (or one of its parents), or set them as normal environment variables. `get_client()` picks the provider from the settings it finds. BigQuery (`bq`) is the only provider for now:

```bash
BIGQUERY_PROJECT=my-project
BIGQUERY_DATASET=my_dataset
```

- `BIGQUERY_PROJECT` is the Google Cloud project that runs your queries. If only `BIGQUERY_DATASET` is set, Google's default project is used.
- `BIGQUERY_DATASET` is the dataset `save` writes tables to. Use `other-project.my_dataset` if it lives in a different project. It is only needed for `save`.

Arguments such as `get_client(dataset="other_dataset")` win over environment variables, which win over `.env`. Everything in the `.env` file is loaded into the process environment, so `GOOGLE_APPLICATION_CREDENTIALS` can go there too. Do not commit the file.

If settings for several providers are present, choose one by name: `get_client(provider="bq")`.

## Basic use

```python
from big_data_analytics_toolkit import get_client

client = get_client()  # settings come from .env

# Run a query and get a pandas DataFrame
df = client.fetch("select * from my_dataset.orders limit 10")

# Save a query's result as a table, then query that table
orders_per_country = client.save(
    "select country, count(*) as orders from my_dataset.orders group by country",
    "orders_per_country",
)
top_df = client.fetch(f"select * from {orders_per_country} order by orders desc limit 5")
```

- `fetch` raises `ResultTooLargeError` instead of downloading more than `max_rows` rows (10,000,000 by default). Pass `max_rows=None` to turn the check off.
- `save` writes to your configured dataset and **replaces any existing table with the same name**. It returns the table's full name, quoted for SQL.
- `save(..., reuse=True)` skips the query if neither the SQL nor its source tables have changed. Don't use it when the SQL depends on the current time, such as `current_date()`: the SQL text stays the same, so you would get the old result.

## SQL files and parameters

Queries can live in `.sql` files, with `{{ name }}` placeholders for the parts that change:

```sql
-- queries/avg_price.sql
select country, avg(order_price) as avg_price
from {{ orders }}
where order_date >= {{ start_date }}
  and country in {{ countries }}
group by country
```

Pass the file as a `Path`, and the values as `params`. `fetch` and `save` both accept them:

```python
from datetime import date
from pathlib import Path

from big_data_analytics_toolkit import Table

params = {
    "orders": Table("my_dataset.orders"),  # or a table returned by client.save(...)
    "start_date": date(2026, 1, 1),
    "countries": ["ES", "IT"],
}
df = client.fetch(Path("queries/avg_price.sql"), params=params)
```

- Values are escaped and written in the right form for your database: text, numbers, booleans, dates, datetimes, `None` (as `NULL`), and lists for use with `in`. Table names must be wrapped in `Table`.
- Don't put quotes around a placeholder, or place one inside a quoted text. Write `like concat('%', {{ text }}, '%')`, not `like '%{{ text }}%'`.
- Missing parameters raise an error before the query runs. Parameters the query doesn't use are ignored, so several files can share one `params`.
- `client.render(Path("queries/avg_price.sql"), params)` returns the final SQL without running it.
- `params` also works with SQL written as a string. Without `params`, a string is sent as it is.

## More

For a full example, see the [Data analysis on big data](https://github.com/farighavamian/big_data_analytics_toolkit/blob/main/examples/data_analysis_on_big_data.ipynb) notebook. To work on the package itself, see [CONTRIBUTING.md](https://github.com/farighavamian/big_data_analytics_toolkit/blob/main/CONTRIBUTING.md).

## License

MIT
