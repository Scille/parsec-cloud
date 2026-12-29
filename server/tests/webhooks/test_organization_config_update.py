# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import httpx

from parsec._parsec import (
    ActiveUsersLimit,
    DateTime,
    OrganizationID,
)
from parsec.asgi.administration import PatchOrganizationIn
from parsec.components.organization import Organization
from parsec.webhooks import OrganizationConfigUpdated
from tests.common import (
    MOCK_WEBHOOK_URL,
    Backend,
    CoolorgRpcClients,
    MockWebhook,
    WebhookEvent,
)


async def test_webhook_ok(
    backend: Backend,
    with_mock_webhook: MockWebhook,
    administration_client: httpx.AsyncClient,
    coolorg: CoolorgRpcClients,
):
    res = await administration_client.patch(
        f"/administration/organizations/{coolorg.organization_id}",
        json=PatchOrganizationIn(is_expired=True).model_dump(mode="json", exclude_unset=True),
    )
    json_response = res.json()
    assert res.is_success, json_response

    org = await backend.organization.get(coolorg.organization_id)
    assert isinstance(org, Organization)
    expected_expired_on = org.expired_on

    assert with_mock_webhook.events == [
        WebhookEvent(
            url=httpx.URL(MOCK_WEBHOOK_URL),
            payload=OrganizationConfigUpdated(
                organization_id=coolorg.organization_id,
                expired_on=expected_expired_on,
                user_profile_outsider_allowed=True,
                active_users_limit=ActiveUsersLimit.NO_LIMIT,
                realm_minimum_archiving_period_before_deletion=2592000,
                tos=None,
            ).model_dump(mode="json"),
        )
    ]
    ev = with_mock_webhook.events.pop()
    assert ev.signature_is_valid


def test_snapshot():
    org_id = OrganizationID("foobar")
    now = DateTime.now()
    assert OrganizationConfigUpdated(
        organization_id=org_id,
        expired_on=now,
        user_profile_outsider_allowed=False,
        active_users_limit=ActiveUsersLimit.limited_to(5),
        realm_minimum_archiving_period_before_deletion=5,
        tos=None,
    ).model_dump(mode="json") == {
        "type": "organization-config-updated",
        "organization_id": org_id.str,
        "expired_on": now.to_rfc3339(),
        "user_profile_outsider_allowed": False,
        "active_users_limit": 5,
        "realm_minimum_archiving_period_before_deletion": 5,
        "tos": None,
    }
