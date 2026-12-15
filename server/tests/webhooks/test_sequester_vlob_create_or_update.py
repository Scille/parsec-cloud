# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import base64

import httpx

from parsec._parsec import (
    DateTime,
    DeviceID,
    OrganizationID,
    SequesterServiceID,
    VlobID,
    authenticated_cmds,
)
from parsec.asgi.administration import SequesterServiceConfigInWebhook
from parsec.backend import Backend
from parsec.webhooks import SequesterVlobCreateOrUpdate
from tests.common.client import SequesteredOrgRpcClients
from tests.common.webhook import MOCK_WEBHOOK_URL, MockWebhook, WebhookEvent


async def test_webhook_ok(
    backend: Backend,
    sequestered_org: SequesteredOrgRpcClients,
    with_mock_webhook: MockWebhook,
    xfail_if_postgresql: None,
):
    res = await backend.sequester.update_config_for_service(
        sequestered_org.organization_id,
        sequestered_org.sequester_service_2_id,
        config=SequesterServiceConfigInWebhook(webhook_url=MOCK_WEBHOOK_URL + "/sequester").cooked,
    )
    assert res is None

    now = DateTime.now()
    vlob_id = VlobID.new()
    rep = await sequestered_org.alice.vlob_create(
        realm_id=sequestered_org.wksp1_id,
        vlob_id=vlob_id,
        key_index=3,
        timestamp=now,
        blob=b"foobar",
    )
    assert rep == authenticated_cmds.latest.vlob_create.RepOk()

    assert with_mock_webhook.events == [
        WebhookEvent(
            url=httpx.URL(MOCK_WEBHOOK_URL + "/sequester"),
            payload=SequesterVlobCreateOrUpdate(
                service_id=sequestered_org.sequester_service_2_id,
                organization_id=sequestered_org.organization_id,
                author=sequestered_org.alice.device_id,
                realm_id=sequestered_org.wksp1_id,
                vlob_id=vlob_id,
                key_index=3,
                version=1,
                timestamp=now,
                content=b"foobar",
            ).model_dump(mode="json"),
        )
    ]
    ev = with_mock_webhook.events.pop()
    # TODO: Sequester does not sign webhook payload and would use a different key than for "standard" webhooks
    assert not ev.signature_is_valid


def test_snapshot():
    service_id = SequesterServiceID.new()
    org_id = OrganizationID("example")
    dev_id = DeviceID.new()
    realm_id = VlobID.new()
    vlob_id = VlobID.new()
    now = DateTime.now()

    assert SequesterVlobCreateOrUpdate(
        service_id=service_id,
        organization_id=org_id,
        author=dev_id,
        realm_id=realm_id,
        vlob_id=vlob_id,
        key_index=42,
        version=21,
        timestamp=now,
        content=b"foobar",
    ).model_dump(mode="json") == {
        "type": "vlob_create_or_update",
        "service_id": service_id.hex,
        "organization_id": org_id.str,
        "author": dev_id.hex,
        "realm_id": realm_id.hex,
        "vlob_id": vlob_id.hex,
        "key_index": 42,
        "version": 21,
        "timestamp": now.to_rfc3339(),
        "content": base64.b64encode(b"foobar").decode(),
    }
