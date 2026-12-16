# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from unittest.mock import MagicMock

import pytest
from swiftclient.exceptions import ClientException

from parsec._parsec import BlockID, OrganizationID
from parsec.components.blockstore import (
    BlockStoreCreateBadOutcome,
    BlockStoreReadBadOutcome,
)
from parsec.components.swift_blockstore import SwiftBlockStoreComponent, build_swift_slug


@pytest.fixture
def swift_client_mock(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock_conn = MagicMock()
    monkeypatch.setattr("swiftclient.Connection", MagicMock(return_value=mock_conn))
    return mock_conn


@pytest.fixture
def swift_store(swift_client_mock: MagicMock) -> SwiftBlockStoreComponent:
    return SwiftBlockStoreComponent(
        auth_url="https://swift.local",
        tenant="parsec-tenant",
        container="parsec-container",
        user="parsec-user",
        password="secret-password",
    )


def test_build_swift_slug() -> None:
    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    slug = build_swift_slug(org_id, block_id)
    assert slug == f"CoolOrg/{block_id.hyphenated}"


def test_swift_init_checks_container(
    swift_client_mock: MagicMock,
    swift_store: SwiftBlockStoreComponent,
) -> None:
    swift_client_mock.head_container.assert_called_once_with("parsec-container")


async def test_swift_create_ok(
    swift_store: SwiftBlockStoreComponent,
    swift_client_mock: MagicMock,
) -> None:
    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    payload = b"encrypted-swift-block"

    res = await swift_store.create(org_id, block_id, payload)

    assert res is None
    expected_slug = build_swift_slug(org_id, block_id)
    swift_client_mock.put_object.assert_called_once_with("parsec-container", expected_slug, payload)


async def test_swift_create_unavailable(
    swift_store: SwiftBlockStoreComponent,
    swift_client_mock: MagicMock,
) -> None:
    swift_client_mock.put_object.side_effect = ClientException("Swift put failed", http_status=503)

    res = await swift_store.create(OrganizationID("CoolOrg"), BlockID.new(), b"data")

    assert res == BlockStoreCreateBadOutcome.STORE_UNAVAILABLE


async def test_swift_read_ok(
    swift_store: SwiftBlockStoreComponent,
    swift_client_mock: MagicMock,
) -> None:
    expected_data = b"encrypted-swift-block"
    swift_client_mock.get_object.return_value = ({"etag": "12345"}, expected_data)

    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()

    res = await swift_store.read(org_id, block_id)

    assert res == expected_data
    expected_slug = build_swift_slug(org_id, block_id)
    swift_client_mock.get_object.assert_called_once_with("parsec-container", expected_slug)


async def test_swift_read_unavailable(
    swift_store: SwiftBlockStoreComponent,
    swift_client_mock: MagicMock,
) -> None:
    swift_client_mock.get_object.side_effect = ClientException("Object not found", http_status=404)

    res = await swift_store.read(OrganizationID("CoolOrg"), BlockID.new())

    assert res == BlockStoreReadBadOutcome.STORE_UNAVAILABLE


async def test_swift_wipe_organization_data(
    swift_store: SwiftBlockStoreComponent,
    swift_client_mock: MagicMock,
) -> None:
    org_id = OrganizationID("CoolOrg")
    block_1 = BlockID.new()
    block_2 = BlockID.new()
    slug_1 = build_swift_slug(org_id, block_1)
    slug_2 = build_swift_slug(org_id, block_2)

    swift_client_mock.get_container.return_value = (
        {},
        [{"name": slug_1}, {"name": slug_2}],
    )

    await swift_store.wipe_organization_data(org_id)

    swift_client_mock.get_container.assert_called_once_with(
        "parsec-container", prefix="CoolOrg/", full_listing=True
    )
    assert swift_client_mock.delete_object.call_count == 2
    swift_client_mock.delete_object.assert_any_call("parsec-container", slug_1)
    swift_client_mock.delete_object.assert_any_call("parsec-container", slug_2)
