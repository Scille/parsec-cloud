# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import httpx

from parsec._parsec import (
    AccessToken,
    ApiVersion,
    DateTime,
    DeviceID,
    DeviceLabel,
    EmailAddress,
    HumanHandle,
    OrganizationID,
    PrivateKey,
    SigningKey,
    UserID,
    UserProfile,
    anonymous_cmds,
)
from parsec.backend import Backend
from parsec.client_context import AnonymousClientContext
from parsec.webhooks import OrganizationBootstrapWebhook
from tests.common.utils import generate_new_device_certificates, generate_new_user_certificates
from tests.common.webhook import MOCK_WEBHOOK_URL, MockWebhook, WebhookEvent


async def test_webhook_ok(backend: Backend, with_mock_webhook: MockWebhook):
    now = DateTime.now()
    org_id = OrganizationID("webhook")
    access_token = await backend.organization.create(now, org_id)
    assert isinstance(access_token, AccessToken)

    signing_key = SigningKey.generate()
    verify_key = signing_key.verify_key

    user_certs = generate_new_user_certificates(
        timestamp=now,
        user_id=UserID.new(),
        human_handle=HumanHandle(EmailAddress("alice@example.com"), "Alice"),
        profile=UserProfile.ADMIN,
        public_key=PrivateKey.generate().public_key,
        author_signing_key=signing_key,
    )
    device_certs = generate_new_device_certificates(
        timestamp=now,
        user_id=user_certs.certificate.user_id,
        device_id=DeviceID.new(),
        device_label=DeviceLabel("Alice Device"),
        verify_key=verify_key,  # We use the same verify key for simplicity
        author_signing_key=signing_key,
    )

    req = anonymous_cmds.latest.organization_bootstrap.Req(
        bootstrap_token=access_token,
        root_verify_key=verify_key,
        user_certificate=user_certs.signed_certificate,
        device_certificate=device_certs.signed_certificate,
        redacted_user_certificate=user_certs.signed_redacted_certificate,
        redacted_device_certificate=device_certs.signed_redacted_certificate,
        sequester_authority_certificate=None,
    )
    context = AnonymousClientContext(
        client_api_version=ApiVersion.API_LATEST_VERSION,
        settled_api_version=ApiVersion.API_LATEST_VERSION,
        organization_id=org_id,
        organization_internal_id=0,
        client_user_agent="Test",
    )
    res = await backend.organization.api_organization_bootstrap(
        context,
        req,
    )
    assert res == anonymous_cmds.latest.organization_bootstrap.RepOk()

    assert with_mock_webhook.events == [
        WebhookEvent(
            url=httpx.URL(MOCK_WEBHOOK_URL),
            payload=OrganizationBootstrapWebhook(
                organization_id=org_id,
                device_id=device_certs.certificate.device_id,
                device_label=device_certs.certificate.device_label,
                human_email=user_certs.certificate.human_handle.email,
                human_label=user_certs.certificate.human_handle.label,
            ).model_dump(mode="json"),
        )
    ]
    ev = with_mock_webhook.events.pop()
    assert ev.signature_is_valid


def test_snapshot():
    dev_id = DeviceID.new()
    org_id = OrganizationID("foobar")
    label = DeviceLabel("Alice device")
    email = EmailAddress("alice@example.com")
    assert OrganizationBootstrapWebhook(
        organization_id=org_id,
        device_id=dev_id,
        device_label=label,
        human_email=email,
        human_label="Alice",
    ).model_dump(mode="json") == {
        "type": "organization-bootstrapped",
        "organization_id": org_id.str,
        "device_id": dev_id.hex,
        "device_label": "Alice device",
        "human_email": "alice@example.com",
        "human_label": "Alice",
    }
