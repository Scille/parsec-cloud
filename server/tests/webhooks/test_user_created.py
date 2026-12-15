# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import httpx

from parsec._parsec import (
    DateTime,
    DeviceLabel,
    EmailAddress,
    HumanHandle,
    OrganizationID,
    UserProfile,
    authenticated_cmds,
)
from parsec.backend import Backend
from parsec.webhooks import UserCreated
from tests.common.client import CoolorgRpcClients
from tests.common.utils import generate_new_device_certificates, generate_new_user_certificates
from tests.common.webhook import MOCK_WEBHOOK_URL, MockWebhook, WebhookEvent


async def test_webhook_ok(
    coolorg: CoolorgRpcClients,
    backend: Backend,
    with_mock_webhook: MockWebhook,
):
    now = DateTime.now()
    user_certs = generate_new_user_certificates(
        timestamp=now,
        human_handle=HumanHandle(EmailAddress("marty@parsec.invalid"), "Marty"),
        profile=UserProfile.OUTSIDER,
        author_device_id=coolorg.alice.device_id,
        author_signing_key=coolorg.alice.signing_key,
    )
    device_certs = generate_new_device_certificates(
        timestamp=now,
        user_id=user_certs.certificate.user_id,
        device_label=DeviceLabel("Alice Device"),
        author_device_id=coolorg.alice.device_id,
        author_signing_key=coolorg.alice.signing_key,
    )

    res = await coolorg.alice.user_create(
        user_certificate=user_certs.signed_certificate,
        device_certificate=device_certs.signed_certificate,
        redacted_user_certificate=user_certs.signed_redacted_certificate,
        redacted_device_certificate=device_certs.signed_redacted_certificate,
    )
    assert res == authenticated_cmds.latest.user_create.RepOk()

    assert with_mock_webhook.events == [
        WebhookEvent(
            url=httpx.URL(MOCK_WEBHOOK_URL),
            payload=UserCreated(
                organization_id=coolorg.organization_id,
                user_profile=UserProfile.OUTSIDER,
            ).model_dump(mode="json"),
        )
    ]
    ev = with_mock_webhook.events.pop()
    assert ev.signature_is_valid


def test_snapshot():
    org_id = OrganizationID("foobar")
    assert UserCreated(
        organization_id=org_id,
        user_profile=UserProfile.ADMIN,
    ).model_dump(mode="json") == {
        "type": "user-created",
        "organization_id": org_id.str,
        "user_profile": "ADMIN",
    }
