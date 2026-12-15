# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import httpx

from parsec._parsec import (
    DateTime,
    OrganizationID,
    RevokedUserCertificate,
    UserProfile,
    authenticated_cmds,
)
from parsec.backend import Backend
from parsec.webhooks import UserRevoked
from tests.common.client import CoolorgRpcClients
from tests.common.webhook import MOCK_WEBHOOK_URL, MockWebhook, WebhookEvent


async def test_webhook_ok(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    with_mock_webhook: MockWebhook,
):
    now = DateTime.now()

    certif = RevokedUserCertificate(
        author=coolorg.alice.device_id, timestamp=now, user_id=coolorg.bob.user_id
    ).dump_and_sign(coolorg.alice.signing_key)

    res = await coolorg.alice.user_revoke(certif)
    assert res == authenticated_cmds.latest.user_revoke.RepOk()

    assert with_mock_webhook.events == [
        WebhookEvent(
            url=httpx.URL(MOCK_WEBHOOK_URL),
            payload=UserRevoked(
                organization_id=coolorg.organization_id,
                user_profile=UserProfile.STANDARD,
            ).model_dump(mode="json"),
        )
    ]
    ev = with_mock_webhook.events.pop()
    assert ev.signature_is_valid


def test_snapshot():
    org_id = OrganizationID("foobar")
    assert UserRevoked(
        organization_id=org_id,
        user_profile=UserProfile.ADMIN,
    ).model_dump(mode="json") == {
        "type": "user-revoked",
        "organization_id": org_id.str,
        "user_profile": "ADMIN",
    }
