# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import dataclasses as dt
import json
from typing import Any

import httpx
import pytest

from parsec.backend import Backend


@dt.dataclass
class WebhookEvent:
    url: httpx.URL
    payload: Any


MOCK_WEBHOOK_URL = "https://example.com/webhooks"


@dt.dataclass
class MockWebhook:
    transport: httpx.MockTransport
    events: list[WebhookEvent]


@pytest.fixture
def with_mock_webhook(backend: Backend) -> MockWebhook:
    backend.config.webhook_url = MOCK_WEBHOOK_URL
    events = []

    async def handler(req: httpx.Request) -> httpx.Response:
        req.url
        events.append(WebhookEvent(url=req.url, payload=json.loads(await req.aread())))
        return httpx.Response(status_code=200)

    mocked_transport = httpx.MockTransport(handler)
    backend.webhooks._http_client = httpx.AsyncClient(transport=mocked_transport)

    return MockWebhook(mocked_transport, events)
