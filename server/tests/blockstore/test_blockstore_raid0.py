# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from unittest.mock import AsyncMock

import pytest

from parsec._parsec import BlockID, OrganizationID
from parsec.components.blockstore import (
    BaseBlockStoreComponent,
    BlockStoreReadBadOutcome,
)
from parsec.components.raid0_blockstore import RAID0BlockStoreComponent
from tests.blockstore.conftest import FakeBlockStore


@pytest.fixture
def raid0_nodes() -> list[FakeBlockStore]:
    return [FakeBlockStore() for _ in range(3)]


@pytest.fixture
def raid0_store(raid0_nodes: list[FakeBlockStore]) -> RAID0BlockStoreComponent:
    return RAID0BlockStoreComponent(list(raid0_nodes))


async def test_raid0_sharding_and_read_write(
    raid0_store: RAID0BlockStoreComponent,
    raid0_nodes: list[FakeBlockStore],
) -> None:
    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    payload = b"raid0-block-content"

    res = await raid0_store.create(org_id, block_id, payload)
    assert res is None

    # The block should be created in exactly one child block store (node)
    # based on its block_id.int
    expected_node_index = block_id.int % len(raid0_nodes)
    for idx, node in enumerate(raid0_nodes):
        node_read = await node.read(org_id, block_id)
        if idx == expected_node_index:
            # Block should be present on this child block store (node)
            assert node_read == payload
        else:
            assert node_read == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND

    assert await raid0_store.read(org_id, block_id) == payload


async def test_raid0_read_propagates_node_failure() -> None:
    failing_node = AsyncMock(spec=BaseBlockStoreComponent)
    failing_node.read.return_value = BlockStoreReadBadOutcome.STORE_UNAVAILABLE
    store = RAID0BlockStoreComponent([failing_node])

    res = await store.read(OrganizationID("CoolOrg"), BlockID.new())
    assert res == BlockStoreReadBadOutcome.STORE_UNAVAILABLE


def test_raid0_init_requires_at_least_one_node() -> None:
    with pytest.raises(ValueError, match="RAID0 block store needs at least 1 child block store"):
        RAID0BlockStoreComponent([])


async def test_raid0_read_returns_block_not_found() -> None:
    store = RAID0BlockStoreComponent([FakeBlockStore() for _ in range(3)])

    res = await store.read(OrganizationID("CoolOrg"), BlockID.new())
    assert res == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND


async def test_raid0_wipe_organization_data_clears_all_nodes() -> None:
    nodes = [FakeBlockStore() for _ in range(3)]
    store = RAID0BlockStoreComponent(list(nodes))

    # Two organizations with blocks: one to wipe, one to keep.
    org_to_wipe = OrganizationID("WipeOrg")
    other_org = OrganizationID("KeepOrg")
    blocks_to_wipe = [BlockID.new() for _ in range(10)]
    kept_block = BlockID.new()

    for block_id in blocks_to_wipe:
        assert await store.create(org_to_wipe, block_id, b"wipe-me") is None
    assert await store.create(other_org, kept_block, b"keep-me") is None

    await store.wipe_organization_data(org_to_wipe)

    for block_id in blocks_to_wipe:
        assert await store.read(org_to_wipe, block_id) == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND
    for node in nodes:
        assert all(org_id != org_to_wipe for org_id, _ in node.blocks)

    assert await store.read(other_org, kept_block) == b"keep-me"
