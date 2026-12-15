# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import base64

import httpx

from parsec._parsec import (
    DateTime,
    DeviceID,
    HashAlgorithm,
    OrganizationID,
    RealmKeyRotationCertificate,
    SecretKeyAlgorithm,
    SequesterServiceID,
    VlobID,
    authenticated_cmds,
)
from parsec.asgi.administration import SequesterServiceConfigInWebhook
from parsec.backend import Backend
from parsec.webhooks import SequesterRealmRotateKey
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
    cert = RealmKeyRotationCertificate(
        author=sequestered_org.alice.device_id,
        timestamp=now,
        realm_id=sequestered_org.wksp1_id,
        key_index=4,
        encryption_algorithm=SecretKeyAlgorithm.BLAKE2B_XSALSA20_POLY1305,
        hash_algorithm=HashAlgorithm.SHA256,
        key_canary=b"foo",
    )
    keys_bundle = b"<keys bundle>"
    user_participants = {sequestered_org.alice.user_id, sequestered_org.bob.user_id}
    sequester_participants = {sequestered_org.sequester_service_2_id}

    rep = await sequestered_org.alice.realm_rotate_key(
        realm_key_rotation_certificate=cert.dump_and_sign(sequestered_org.alice.signing_key),
        per_participant_keys_bundle_access={
            user_id: f"<{user_id} keys bundle access>".encode() for user_id in user_participants
        },
        per_sequester_service_keys_bundle_access={
            seq_id: f"<{seq_id} keys bundle access>".encode() for seq_id in sequester_participants
        },
        keys_bundle=keys_bundle,
    )
    assert rep == authenticated_cmds.latest.realm_rotate_key.RepOk()

    assert with_mock_webhook.events == [
        WebhookEvent(
            url=httpx.URL(MOCK_WEBHOOK_URL + "/sequester"),
            payload=SequesterRealmRotateKey(
                author=sequestered_org.alice.device_id,
                encryption_algorithm=SecretKeyAlgorithm.BLAKE2B_XSALSA20_POLY1305,
                hash_algorithm=HashAlgorithm.SHA256,
                key_canary=cert.key_canary,
                key_index=cert.key_index,
                keys_bundle=keys_bundle,
                keys_bundle_access=f"<{sequestered_org.sequester_service_2_id} keys bundle access>".encode(),
                organization_id=sequestered_org.organization_id,
                realm_id=sequestered_org.wksp1_id,
                service_id=sequestered_org.sequester_service_2_id,
                timestamp=now,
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
    now = DateTime.now()

    assert SequesterRealmRotateKey(
        author=dev_id,
        encryption_algorithm=SecretKeyAlgorithm.BLAKE2B_XSALSA20_POLY1305,
        hash_algorithm=HashAlgorithm.SHA256,
        key_canary=b"canary",
        key_index=42,
        keys_bundle=b"bundle",
        keys_bundle_access=b"bundle_access",
        organization_id=org_id,
        realm_id=realm_id,
        service_id=service_id,
        timestamp=now,
    ).model_dump(mode="json") == {
        "type": "realm_rotate_key",
        "author": dev_id.hex,
        "encryption_algorithm": "BLAKE2B_XSALSA20_POLY1305",
        "hash_algorithm": "SHA256",
        "key_canary": base64.b64encode(b"canary").decode(),
        "key_index": 42,
        "keys_bundle": base64.b64encode(b"bundle").decode(),
        "keys_bundle_access": base64.b64encode(b"bundle_access").decode(),
        "organization_id": org_id.str,
        "realm_id": realm_id.hex,
        "service_id": service_id.hex,
        "timestamp": now.to_rfc3339(),
    }
