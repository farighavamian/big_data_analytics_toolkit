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

## Development

```bash
uv run pytest                 # unit tests; BigQuery is mocked, runs offline
```

Integration tests run against real BigQuery. They create tables with random names in the given dataset and delete them afterwards:

```bash
ANALYTICS_TOOLKIT_IT_PROJECT=my-project \
ANALYTICS_TOOLKIT_IT_DATASET=my_dataset \
uv run pytest -m integration
```

### Adding another provider

BigQuery is the only supported provider today. To add one, create a module for it (such as `trino.py`), subclass `SQLClient` and implement these methods; their docstrings in `base.py` describe what each must do:

- `fetch`: run a query and return a DataFrame, respecting `max_rows`
- `_save_location`: where saved tables go, such as `catalog.schema`
- `_quote`: quote a table name for use in SQL
- `_write_table`: create or replace a table from a query, and store the query's hash with it
- `_stale_reason`: say why a saved table can't be reused, if it can't

Then set `env_vars` on the class to the variables that show the provider is configured, and register the class in `factory.py` so `get_client` can find it.

`save`, including `reuse=True`, then works without further code. `BQClient` in `bigquery.py` is a complete example.

## Data analysis on big data

To analyze big data, you need to take the code to the data. Given the current infrastructure, I elaborate my suggested workflow with the following example.

Let's say we have two large tables: `orders` and `users`. You would like to find the average order price per country. Using the `big-data-analytics-toolkit` library, we could do the following:

1. Connect
```python
from big_data_analytics_toolkit import get_client

client = get_client()  # settings come from .env
```

The client has two methods:

- `client.fetch(sql)` runs a query and returns a pandas DataFrame. It refuses to download more than `max_rows` rows (10,000,000 by default), so an accidental `select *` on a huge table fails fast instead of filling your memory. Pass `max_rows=None` to turn the check off.
- `client.save(sql, name)` runs a query and writes the result to a table in your dataset. It returns the table's full name, quoted for SQL, so you can put it straight into the next query.

2. Get a sample of data to analyze their schema:
```python
orders_df = client.fetch("select * from orders limit 10")
users_df = client.fetch("select * from users limit 10")
```

3. There is a chance that countries are saved with different formats. For instance, maybe Spain is once written as `ES` and the other time as `Spain`. Let's investigate that.

```python
countries = client.fetch("select distinct country from users")
```

I assume that the number of countries is small, so fetching the result is fine.

4. Some of the purchases could be of very large values. These purchases skew the data and significantly change the average order price per country.

To find such large and infrequent purchases, I suggest plotting the histogram of order prices. Note that we cannot get the data and then plot the histogram. We need to compute the histogram in BigQuery and then fetch the bins and their counts.

A simple way is to assume a bin size and compute bin floors. For instance, if the price is 14 and we assume a bin size of 10, the bin floor becomes (14//10)x10=10. With a bin size of 3, it becomes (14//3)x3=12. Let's assume a bin size of 10.

```python
hist_df = client.fetch(
    """
    select
        floor(order_price / 10) * 10 as bin_floor,
        count(id) as price_freq
    from orders
    group by bin_floor
    order by bin_floor
    """
)
```

I would suggest starting from larger bin sizes and decreasing the size as needed. The smaller the bin size, the more data you fetch.

The `hist_df` is an efficient histogram, meaning that bins with no data points are not in the dataframe. To plot it, draw a bar chart with `price_freq` on the y-axis and `bin_floor` on the x-axis.

```python
hist_df.set_index("bin_floor").plot.bar()  # needs matplotlib: pip install matplotlib
```

Analyzing this histogram, you can identify prices that are too large. It would be a good idea to investigate why these values exist. Are they the result of a data quality issue? Did we dump one-time large purchases in the database? Or ...

5. Now that we understand our data well, let's join the two tables.

After joining the tables, you would like to investigate the result in the same manner as in previous steps. But every time you run a query on the join, the join is executed again. This is extremely inefficient. Instead, save the result of the join as a separate table.

```python
joined = client.save(
    """
    select
        users.country as country,
        orders.order_price as order_price,
        users.os as user_os
    from users
    join orders
        on users.id = orders.user_id
    """,
    "user_price_joined",
)
# joined == "`my-project.my_dataset.user_price_joined`"
```

The expensive join is done only once. Note that I intentionally added other columns such as the user operating system. This is to check if the result of the join makes sense. For instance, if a country has only iOS devices, would you trust the data? I suggest adding many more columns, and exploring and plotting the data in search of anything that could bias your final analysis. You can do this many times cheaply because the join runs only once.

**Rerunning a notebook.** By default `save` rebuilds the table every time. Pass `reuse=True` to skip the query when the saved table is still up to date:

```python
joined = client.save(sql, "user_price_joined", reuse=True)
```

The table is reused only if it was built from exactly the same SQL and none of the tables the query reads from were modified after it was built. Otherwise it is rebuilt, and the client prints why.

6. Now that all these checks are done, it's time to compute the average order price per country by querying the saved table.

```python
avg_order_price_per_country_df = client.fetch(
    f"""
    select
        country,
        avg(order_price) as average_order_price
    from {joined}
    group by country
    """
)
```

## License

MIT
