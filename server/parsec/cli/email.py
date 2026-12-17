# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS


from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Concatenate

import click

from parsec._parsec import EmailAddress
from parsec.cli.options import (
    PORT,
)
from parsec.config import MockedEmailConfig, SmtpEmailConfig
from parsec.logging import get_logger

logger = get_logger()


def email_server_options[**P, R](
    fn: Callable[P, R],
) -> Callable[Concatenate[str, int, str | None, str | None, bool, bool, EmailAddress | None, P], R]:

    @click.option(
        "--email-host",
        envvar="PARSEC_EMAIL_HOST",
        show_envvar=True,
        required=True,
        help="The host to use for sending email, set to `MOCKED` to output emails to temporary file",
    )
    @click.option(
        "--email-port",
        envvar="PARSEC_EMAIL_PORT",
        show_envvar=True,
        type=PORT,
        default=25,
        show_default=True,
        help="Port to use for the SMTP server defined in EMAIL_HOST",
    )
    @click.option(
        "--email-host-user",
        envvar="PARSEC_EMAIL_HOST_USER",
        help="Username to use for the SMTP server defined in EMAIL_HOST",
    )
    @click.option(
        "--email-host-password",
        envvar="PARSEC_EMAIL_HOST_PASSWORD",
        show_envvar=True,
        help=(
            "Password to use for the SMTP server defined in EMAIL_HOST."
            " This setting is used in conjunction with EMAIL_HOST_USER when authenticating to the SMTP server."
        ),
    )
    @click.option(
        "--email-use-ssl",
        envvar="PARSEC_EMAIL_USE_SSL",
        show_envvar=True,
        is_flag=True,
        help=(
            "Whether to use a TLS (secure) connection when talking to the SMTP server."
            " This is used for explicit TLS connections, generally on port 587."
        ),
    )
    @click.option(
        "--email-use-tls",
        envvar="PARSEC_EMAIL_USE_TLS",
        show_envvar=True,
        is_flag=True,
        help=(
            "Whether to use an implicit TLS (secure) connection when talking to the SMTP server."
            " In most email documentation this type of TLS connection is referred to as SSL."
            " It is generally used on port 465."
            " Note that --email-use-tls/--email-use-ssl are mutually exclusive,"
            " so only set one of those settings to True."
        ),
    )
    @click.option(
        "--email-sender",
        envvar="PARSEC_EMAIL_SENDER",
        show_envvar=True,
        # using a callback instead of just setting it to required to check a mocked email is not used
        type=EmailAddress,
        metavar="EMAIL",
        help="Sender address used in sent emails",
    )
    @wraps(fn)
    def wrapper(
        email_host: str,
        email_port: int,
        email_host_user: str | None,
        email_host_password: str | None,
        email_use_ssl: bool,
        email_use_tls: bool,
        email_sender: EmailAddress | None,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> R:
        if email_host == "MOCKED":
            email_config = MockedEmailConfig(EmailAddress("mocked@example.com"))
        else:
            if email_sender is None:
                raise click.BadArgumentUsage(
                    "--email-sender is required when --email-host is not mocked"
                )
            email_config = SmtpEmailConfig(
                host=email_host,
                port=email_port,
                host_user=email_host_user,
                host_password=email_host_password,
                use_ssl=email_use_ssl,
                use_tls=email_use_tls,
                sender=email_sender,
            )

        kwargs["email_config"] = email_config
        return fn(*args, **kwargs)

    return wrapper
