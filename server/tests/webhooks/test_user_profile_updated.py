# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import httpx

from parsec._parsec import (
    DateTime,
    OrganizationID,
    UserProfile,
    UserUpdateCertificate,
    authenticated_cmds,
)
from parsec.backend import Backend
from parsec.webhooks import UserProfileUpdated
from tests.common.client import CoolorgRpcClients
from tests.common.webhook import MOCK_WEBHOOK_URL, MockWebhook, WebhookEvent


async def test_webhook_ok(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    with_mock_webhook: MockWebhook,
):
    now = DateTime.now()
    cert = UserUpdateCertificate(
        author=coolorg.alice.device_id,
        timestamp=now,
        user_id=coolorg.bob.user_id,
        new_profile=UserProfile.ADMIN,
    ).dump_and_sign(coolorg.alice.signing_key)

    res = await coolorg.alice.user_update(cert)
    assert res == authenticated_cmds.latest.user_update.RepOk()

    assert with_mock_webhook.events == [
        WebhookEvent(
            url=httpx.URL(MOCK_WEBHOOK_URL),
            payload=UserProfileUpdated(
                organization_id=coolorg.organization_id,
                previous_profile=UserProfile.STANDARD,
                new_profile=UserProfile.ADMIN,
            ).model_dump(mode="json"),
        )
    ]


def test_snapshot():
    org_id = OrganizationID("foobar")
    assert UserProfileUpdated(
        organization_id=org_id,
        previous_profile=UserProfile.OUTSIDER,
        new_profile=UserProfile.ADMIN,
    ).model_dump(mode="json") == {
        "type": "user-profile-updated",
        "organization_id": org_id.str,
        "previous_profile": "OUTSIDER",
        "new_profile": "ADMIN",
    }
