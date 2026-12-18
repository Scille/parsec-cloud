# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from typing import Any
from unittest.mock import ANY

import httpx

from tests.common import (
    AdminUnauthErrorsTester,
    CoolorgRpcClients,
    next_organization_id,
)


async def test_list_organizations_auth(
    administration_route_unauth_errors_tester: AdminUnauthErrorsTester,
) -> None:
    url = "http://parsec.invalid/administration/organizations"

    async def do(client: httpx.AsyncClient):
        return await client.get(url)

    await administration_route_unauth_errors_tester(do)


async def test_bad_method(administration_client: httpx.AsyncClient) -> None:
    url = "http://parsec.invalid/administration/organizations"
    response = await administration_client.put(url)
    assert response.status_code == 405, response.content


async def test_ok(
    administration_client: httpx.AsyncClient,
    coolorg: CoolorgRpcClients,
) -> None:
    other_org_id = next_organization_id(prefix="MyOtherOrg")

    # For performances reason, organization created during previous tests are
    # never cleared. Hence the whitelist.
    too_keep_organizations: set[str] = {coolorg.organization_id.str, other_org_id.str}

    def _cook_result(body: dict[str, Any]) -> dict[str, Any]:
        kept_orgs = (
            organization
            for organization in body["organizations"]
            if organization["organization_id"] in too_keep_organizations
        )
        body["organizations"] = sorted(kept_orgs, key=lambda o: o["organization_id"])
        return body

    url = "http://parsec.invalid/administration/organizations"

    expected_coolorg = {
        "organization_id": coolorg.organization_id.str,
        "active_users_limit": None,
        "is_bootstrapped": True,
        "is_expired": False,
        "user_profile_outsider_allowed": True,
        "realm_minimum_archiving_period_before_deletion": 2592000,  # 30 days
        "tos": None,
    }

    # 1. Only the organization created by the `coolorg` fixture exists

    response = await administration_client.get(url)
    assert response.status_code == 200, response.content
    assert _cook_result(response.json()) == {
        "organizations": [
            expected_coolorg,
        ]
    }

    # 2. Add another organization and configure it through the admin API

    response = await administration_client.post(
        "http://parsec.invalid/administration/organizations",
        json={
            "organization_id": other_org_id.str,
            "active_users_limit": 1,
            "user_profile_outsider_allowed": False,
            "realm_minimum_archiving_period_before_deletion": 10,
            "tos": {"en_HK": "https://parsec.invalid/tos_en"},
        },
    )
    assert response.status_code == 200, response.content

    response = await administration_client.patch(
        f"http://parsec.invalid/administration/organizations/{other_org_id.str}",
        json={"is_expired": True},
    )
    assert response.status_code == 200, response.content

    # 3. The list reflects the changes

    expected_other_org = {
        "organization_id": other_org_id.str,
        "active_users_limit": 1,
        "is_bootstrapped": False,
        "is_expired": True,
        "user_profile_outsider_allowed": False,
        "realm_minimum_archiving_period_before_deletion": 10,
        "tos": {
            "updated_on": ANY,
            "per_locale_urls": {"en_HK": "https://parsec.invalid/tos_en"},
        },
    }

    response = await administration_client.get(url)
    assert response.status_code == 200, response.content
    assert _cook_result(response.json()) == {
        "organizations": [
            expected_other_org,
            expected_coolorg,
        ]
    }
