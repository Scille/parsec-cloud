# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from unittest.mock import AsyncMock

import pytest

from parsec._parsec import BlockID, OrganizationID
from parsec.components.blockstore import (
    BaseBlockStoreComponent,
    BlockStoreCreateBadOutcome,
    BlockStoreReadBadOutcome,
)
from parsec.components.raid5_blockstore import (
    RAID5BlockStoreComponent,
    generate_checksum_chunk,
    rebuild_block_from_chunks,
    split_block_in_chunks,
)
from tests.blockstore.conftest import FakeBlockStore


def _make_failing_node() -> AsyncMock:
    node = AsyncMock(spec=BaseBlockStoreComponent)
    node.read.return_value = BlockStoreReadBadOutcome.STORE_UNAVAILABLE
    node.create.return_value = BlockStoreCreateBadOutcome.STORE_UNAVAILABLE
    return node


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"a",
        b"exact-multiple-len",
        b"arbitrary-unaligned-block-payload-for-raid5-testing!" * 17,
    ],
)
@pytest.mark.parametrize("nb_chunks", [2, 3, 4])
def test_raid5_chunk_split_and_rebuild_roundtrip(payload: bytes, nb_chunks: int) -> None:
    chunks = split_block_in_chunks(payload, nb_chunks)
    assert len(chunks) == nb_chunks
    assert len({len(c) for c in chunks}) == 1

    checksum = generate_checksum_chunk(chunks)

    assert rebuild_block_from_chunks(list(chunks), None) == payload

    for missing_idx in range(nb_chunks):
        degraded: list[bytes | None] = list(chunks)
        degraded[missing_idx] = None
        assert rebuild_block_from_chunks(degraded, checksum) == payload


async def test_raid5_read_nominal_does_not_fetch_checksum_node() -> None:
    data_nodes = [FakeBlockStore() for _ in range(3)]
    parity_node = FakeBlockStore()
    store = RAID5BlockStoreComponent([*data_nodes, parity_node])

    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    payload = b"raid5-nominal-block-data"

    assert await store.create(org_id, block_id, payload) is None

    parity_read_spy = AsyncMock(wraps=parity_node.read)
    parity_node.read = parity_read_spy  # type: ignore[method-assign]

    res = await store.read(org_id, block_id)
    assert res == payload
    parity_read_spy.assert_not_called()


@pytest.mark.parametrize("failed_data_node_index", [0, 1, 2])
async def test_raid5_read_rebuilds_from_parity_on_single_data_node_failure(
    failed_data_node_index: int,
) -> None:
    nodes: list[BaseBlockStoreComponent] = [FakeBlockStore() for _ in range(4)]
    store = RAID5BlockStoreComponent(nodes)

    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    payload = b"raid5-degraded-recovery-payload-123456789"

    assert await store.create(org_id, block_id, payload) is None

    # Failure of a single data node on the store itself
    store.data_blockstores[failed_data_node_index] = _make_failing_node()

    res = await store.read(org_id, block_id)
    assert res == payload


async def test_raid5_read_fails_when_two_nodes_fail() -> None:
    nodes: list[BaseBlockStoreComponent] = [FakeBlockStore() for _ in range(4)]
    store = RAID5BlockStoreComponent(nodes)

    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    assert await store.create(org_id, block_id, b"some-data") is None

    store.data_blockstores[0] = _make_failing_node()
    store.data_blockstores[2] = _make_failing_node()

    res = await store.read(org_id, block_id)
    assert res == BlockStoreReadBadOutcome.STORE_UNAVAILABLE


async def test_raid5_create_strict_fails_on_single_node_error() -> None:
    nodes: list[BaseBlockStoreComponent] = [FakeBlockStore() for _ in range(3)]
    nodes.append(_make_failing_node())
    store = RAID5BlockStoreComponent(nodes, partial_create_ok=False)

    res = await store.create(OrganizationID("CoolOrg"), BlockID.new(), b"data")
    assert res == BlockStoreCreateBadOutcome.STORE_UNAVAILABLE


async def test_raid5_create_partial_ok_tolerates_one_failure_and_can_read_back() -> None:
    nodes: list[BaseBlockStoreComponent] = [FakeBlockStore() for _ in range(3)]
    nodes[1] = _make_failing_node()
    store = RAID5BlockStoreComponent(nodes, partial_create_ok=True)

    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    payload = b"created-in-degraded-mode"

    assert await store.create(org_id, block_id, payload) is None
    assert await store.read(org_id, block_id) == payload


async def test_raid5_create_partial_ok_fails_on_two_node_errors() -> None:
    nodes: list[BaseBlockStoreComponent] = [FakeBlockStore() for _ in range(4)]
    nodes[0] = _make_failing_node()
    nodes[3] = _make_failing_node()
    store = RAID5BlockStoreComponent(nodes, partial_create_ok=True)

    res = await store.create(OrganizationID("CoolOrg"), BlockID.new(), b"data")
    assert res == BlockStoreCreateBadOutcome.STORE_UNAVAILABLE


@pytest.mark.parametrize("node_count", [0, 1, 2])
def test_raid5_init_requires_at_least_three_nodes(node_count: int) -> None:
    with pytest.raises(ValueError, match="RAID5 block store needs at least 3 child block stores"):
        RAID5BlockStoreComponent([FakeBlockStore() for _ in range(node_count)])


async def test_raid5_read_returns_block_not_found_when_missing_everywhere() -> None:
    nodes: list[BaseBlockStoreComponent] = [FakeBlockStore() for _ in range(4)]
    store = RAID5BlockStoreComponent(nodes)

    res = await store.read(OrganizationID("CoolOrg"), BlockID.new())
    assert res == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND


async def test_raid5_read_returns_block_not_found_when_one_data_and_checksum_missing() -> None:
    nodes: list[BaseBlockStoreComponent] = [FakeBlockStore() for _ in range(4)]
    store = RAID5BlockStoreComponent(nodes)

    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    assert await store.create(org_id, block_id, b"some-payload") is None

    # Simulate block missing on one data node and on the checksum node, while present on the rest
    assert isinstance(nodes[0], FakeBlockStore)
    assert isinstance(nodes[-1], FakeBlockStore)
    del nodes[0].blocks[(org_id, block_id)]
    del nodes[-1].blocks[(org_id, block_id)]

    res = await store.read(org_id, block_id)
    assert res == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND


async def test_raid5_read_returns_store_unavailable_on_mixed_not_found_and_unavailable() -> None:
    nodes: list[BaseBlockStoreComponent] = [FakeBlockStore() for _ in range(4)]
    store = RAID5BlockStoreComponent(nodes)

    store.data_blockstores[0] = _make_failing_node()

    res = await store.read(OrganizationID("CoolOrg"), BlockID.new())
    assert res == BlockStoreReadBadOutcome.STORE_UNAVAILABLE


async def test_raid5_wipe_organization_data_clears_all_nodes() -> None:
    nodes = [FakeBlockStore() for _ in range(4)]
    store = RAID5BlockStoreComponent(list(nodes))

    org_to_wipe = OrganizationID("WipeOrg")
    other_org = OrganizationID("KeepOrg")
    block_a = BlockID.new()
    block_b = BlockID.new()

    assert await store.create(org_to_wipe, block_a, b"secret-org-data") is None
    assert await store.create(other_org, block_b, b"other-org-data") is None

    await store.wipe_organization_data(org_to_wipe)

    assert await store.read(org_to_wipe, block_a) == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND
    for node in nodes:
        assert all(org_id != org_to_wipe for org_id, _ in node.blocks)

    assert await store.read(other_org, block_b) == b"other-org-data"
