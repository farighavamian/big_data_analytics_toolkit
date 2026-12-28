import os
from typing import Any, Optional

from big_data_analytics_toolkit.base import SQLClient, load_env
from big_data_analytics_toolkit.bigquery import BQClient

# To add a provider, register its client here under the name users will type.
_PROVIDERS: dict[str, type[SQLClient]] = {
    "bq": BQClient,
}


def get_client(provider: Optional[str] = None, **options: Any) -> SQLClient:
    """Return a client for the provider configured in the environment or `.env`.

    Pass `provider` (such as "bq") to choose one yourself, which is required when
    several are configured. `options` go to that provider's client and override
    its settings, for example `get_client(dataset="my_dataset")`.

    Raises ValueError if the provider is unknown or can't be determined.
    """
    if provider is None:
        provider = _detect_provider()
    elif provider not in _PROVIDERS:
        raise ValueError(
            f"Unknown provider {provider!r}. Available: {', '.join(_PROVIDERS)}."
        )
    return _PROVIDERS[provider](**options)


def _detect_provider() -> str:
    load_env()
    configured = [
        name
        for name, client_cls in _PROVIDERS.items()
        if any(os.environ.get(var) for var in client_cls.env_vars)
    ]
    if len(configured) == 1:
        return configured[0]
    if configured:
        raise ValueError(
            f"Several providers are configured: {', '.join(configured)}. "
            f"Choose one, for example get_client(provider={configured[0]!r})."
        )
    settings = "; ".join(
        f"{name}: {' or '.join(client_cls.env_vars)}"
        for name, client_cls in _PROVIDERS.items()
    )
    raise ValueError(
        "No provider is configured. Set its variables in the environment or in a "
        f"`.env` file ({settings}), or pass `provider=`."
    )
