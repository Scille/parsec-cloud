# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from unittest.mock import AsyncMock

import anyio
import pytest

from parsec._parsec import BlockID, OrganizationID
from parsec.components.blockstore import (
    BaseBlockStoreComponent,
    BlockStoreCreateBadOutcome,
    BlockStoreReadBadOutcome,
)
from parsec.components.raid1_blockstore import RAID1BlockStoreComponent
from tests.blockstore.conftest import FakeBlockStore


def _make_failing_node() -> AsyncMock:
    node = AsyncMock(spec=BaseBlockStoreComponent)
    node.read.return_value = BlockStoreReadBadOutcome.STORE_UNAVAILABLE
    node.create.return_value = BlockStoreCreateBadOutcome.STORE_UNAVAILABLE
    return node


async def test_raid1_create_replicates_to_all_nodes() -> None:
    nodes = [FakeBlockStore() for _ in range(3)]
    store = RAID1BlockStoreComponent(list(nodes), partial_create_ok=False)

    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    payload = b"replicated-data"

    res = await store.create(org_id, block_id, payload)
    assert res is None

    for node in nodes:
        assert await node.read(org_id, block_id) == payload


async def test_raid1_create_strict_fails_if_one_node_fails() -> None:
    healthy_node = FakeBlockStore()
    failing_node = _make_failing_node()
    store = RAID1BlockStoreComponent([healthy_node, failing_node], partial_create_ok=False)

    res = await store.create(OrganizationID("CoolOrg"), BlockID.new(), b"data")
    assert res == BlockStoreCreateBadOutcome.STORE_UNAVAILABLE


async def test_raid1_create_partial_ok_succeeds_if_at_least_one_node_succeeds() -> None:
    healthy_node = FakeBlockStore()
    failing_node = _make_failing_node()
    store = RAID1BlockStoreComponent([failing_node, healthy_node], partial_create_ok=True)

    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    payload = b"partial-ok-data"

    res = await store.create(org_id, block_id, payload)
    assert res is None
    assert await healthy_node.read(org_id, block_id) == payload


async def test_raid1_create_partial_ok_fails_when_all_nodes_fail() -> None:
    store = RAID1BlockStoreComponent(
        [_make_failing_node(), _make_failing_node()], partial_create_ok=True
    )

    res = await store.create(OrganizationID("CoolOrg"), BlockID.new(), b"data")
    assert res == BlockStoreCreateBadOutcome.STORE_UNAVAILABLE


async def test_raid1_read_succeeds_when_only_one_node_survives_and_cancels_slow_nodes() -> None:
    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    payload = b"surviving-data"

    failing_node = _make_failing_node()
    healthy_node = FakeBlockStore()
    await healthy_node.create(org_id, block_id, payload)

    slow_node_cancelled = False
    slow_node = AsyncMock(spec=BaseBlockStoreComponent)

    async def slow_read(*args, **kwargs):
        nonlocal slow_node_cancelled
        try:
            await anyio.sleep(10)
        except anyio.get_cancelled_exc_class():
            slow_node_cancelled = True
            raise

    slow_node.read.side_effect = slow_read

    store = RAID1BlockStoreComponent([failing_node, healthy_node, slow_node])
    res = await store.read(org_id, block_id)

    assert res == payload
    assert slow_node_cancelled


async def test_raid1_read_fails_when_all_nodes_fail() -> None:
    store = RAID1BlockStoreComponent([_make_failing_node(), _make_failing_node()])

    res = await store.read(OrganizationID("CoolOrg"), BlockID.new())
    assert res == BlockStoreReadBadOutcome.STORE_UNAVAILABLE


def test_raid1_init_requires_at_least_one_node() -> None:
    with pytest.raises(ValueError, match="RAID1 block store needs at least 1 child block store"):
        RAID1BlockStoreComponent([])


async def test_raid1_read_returns_block_not_found_when_missing_on_all_mirrors() -> None:
    store = RAID1BlockStoreComponent([FakeBlockStore() for _ in range(3)])

    res = await store.read(OrganizationID("CoolOrg"), BlockID.new())
    assert res == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND


async def test_raid1_read_returns_store_unavailable_on_mixed_not_found_and_unavailable() -> None:
    store = RAID1BlockStoreComponent([FakeBlockStore(), _make_failing_node()])

    res = await store.read(OrganizationID("CoolOrg"), BlockID.new())
    assert res == BlockStoreReadBadOutcome.STORE_UNAVAILABLE


async def test_raid1_wipe_organization_data_clears_all_mirrors() -> None:
    nodes = [FakeBlockStore() for _ in range(3)]
    store = RAID1BlockStoreComponent(list(nodes))

    org_to_wipe = OrganizationID("WipeOrg")
    other_org = OrganizationID("KeepOrg")
    block_a = BlockID.new()
    block_b = BlockID.new()

    assert await store.create(org_to_wipe, block_a, b"wipe-mirror-data") is None
    assert await store.create(other_org, block_b, b"keep-mirror-data") is None

    await store.wipe_organization_data(org_to_wipe)

    assert await store.read(org_to_wipe, block_a) == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND
    for node in nodes:
        assert all(org_id != org_to_wipe for org_id, _ in node.blocks)

    assert await store.read(other_org, block_b) == b"keep-mirror-data"
