# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import base64
from collections.abc import Callable
from functools import wraps
from typing import Concatenate

import click

from parsec.config import WebhookConfig


def _decode_webhook_hmac_key(
    _ctx: click.Context, _param: click.Parameter, value: str | None
) -> bytes | None:
    if value is None:
        return None
    return base64.b64decode(value)


def webhook_server_options[**P, R](
    fn: Callable[P, R],
) -> Callable[Concatenate[str | None, bytes | None, P], R]:
    @click.option(
        "--webhook-url",
        envvar="PARSEC_WEBHOOK_URL",
        show_envvar=True,
        metavar="URL",
        help="""
    URL to notify 3rd party service about server events (organization bootstrapped, ...)

    The server will send a JSON payload to the configured URL, for more information read the OpenAPI specification about webhook events.
    """,
    )
    @click.option(
        "--webhook-hmac-key",
        envvar="PARSEC_WEBHOOK_HMAC_KEY",
        show_envvar=True,
        metavar="KEY",
        callback=_decode_webhook_hmac_key,
        help="""
        Secret key shared between this server & webhook consumer used to sign & verify generated webhook events.

        The value must be provided in BASE64
        """,
    )
    @wraps(fn)
    def wrapper(
        webhook_url: str | None, webhook_hmac_key: bytes | None, *args: P.args, **kwargs: P.kwargs
    ) -> R:
        webhook_config: WebhookConfig | None = None

        if webhook_url is not None and webhook_hmac_key is not None:
            webhook_config = WebhookConfig(webhook_url, webhook_hmac_key)
        elif webhook_url is not None or webhook_hmac_key is not None:
            raise ValueError("Both webhook URL and webhook HMAC key should be provided together")

        kwargs["webhook_config"] = webhook_config
        return fn(*args, **kwargs)

    return wrapper
