# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

# cspell: words textfmts pygments

import base64
import dataclasses as dt
import hashlib
import hmac
import json
import random
from typing import Any, Literal

import httpx
import pytest

from parsec._parsec import DateTime
from parsec.backend import Backend
from parsec.config import WebhookConfig


@dt.dataclass
class WebhookEvent:
    url: httpx.URL
    payload: Any
    signature: bytes | None = None
    signature_is_valid: bool = False
    signature_timestamp: DateTime | None = None

    def __eq__(self, value: object, /) -> bool:
        if isinstance(value, WebhookEvent):
            return self.url == value.url and self.payload == value.payload
        return False


MOCK_WEBHOOK_URL = "https://example.com/webhooks"


@dt.dataclass
class MockWebhook:
    transport: httpx.MockTransport
    events: list[WebhookEvent]


@pytest.fixture
def with_mock_webhook(backend: Backend) -> MockWebhook:
    key = random.randbytes(32)
    backend.config.webhook_config = WebhookConfig(url=MOCK_WEBHOOK_URL, secret_hmac_key=key)
    events = []

    async def handler(req: httpx.Request) -> httpx.Response:
        body = await req.aread()
        dump_http_request(req, body)
        raw_signature: str | None = req.headers.get("Webhook-Signature", None)
        signature = raw_signature.encode() if raw_signature else None
        event = WebhookEvent(url=req.url, signature=signature, payload=json.loads(body))
        if signature:
            event.signature_is_valid, event.signature_timestamp = verify_signature(
                key, signature, body
            )
        events.append(event)
        return httpx.Response(status_code=200)

    mocked_transport = httpx.MockTransport(handler)
    backend.webhooks._http_client = httpx.AsyncClient(transport=mocked_transport)

    return MockWebhook(mocked_transport, events)


def dump_http_request(req: httpx.Request, body: bytes):
    """
    Print the request in HTTP wire format.

    Parseable by `pygments.lexers.textfmts.HttpLexer`, e.g. when using the `http` code block in pytest output
    """
    print(f"{req.method} {req.url.raw_path.decode()} HTTP/1.1")
    for header, value in req.headers.items():
        print(f"{header}: {value}")
    print()
    print(body.decode())


type VerifySignatureRes = tuple[Literal[False], Literal[None]] | tuple[bool, DateTime]


def verify_signature(key: bytes, header_value: bytes, body: bytes) -> VerifySignatureRes:
    timestamp: int | None = None
    signature_sha256: bytes | None = None

    for value in header_value.split(b","):
        header, value = value.split(b"=", maxsplit=1)
        match header:
            case b"t":
                timestamp = int(value)
            case b"HMAC-SHA256":
                signature_sha256 = base64.b64decode(value)
            case _:
                pass

    if timestamp is None or signature_sha256 is None:
        return (False, None)

    to_sign = str(timestamp).encode() + b"." + body
    expected = hmac.digest(key, to_sign, hashlib.sha256)

    return (
        hmac.compare_digest(signature_sha256, expected),
        DateTime.from_timestamp_micros(timestamp),
    )
