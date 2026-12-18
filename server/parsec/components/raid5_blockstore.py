# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from functools import partial
from typing import override

import anyio
import structlog

from parsec._parsec import BlockID, OrganizationID
from parsec.components.blockstore import (
    BaseBlockStoreComponent,
    BlockStoreCreateBadOutcome,
    BlockStoreReadBadOutcome,
)

logger = structlog.get_logger()


def _xor_chunks(chunks: list[bytes]) -> bytes:
    """Bitwise-XOR equal-length byte chunks using big-integer arithmetic."""
    chunk_len = len(chunks[0])
    acc = 0
    for chunk in chunks:
        assert len(chunk) == chunk_len
        # Technically, since a ^ b is bitwise and symmetric on equal-length byte strings,
        # "little" and "big" produce identical results. Using "little" avoids
        # platform-dependent ``sys.byteorder`` lookups so parity generation and
        # reconstruction remain deterministic across hosts with different native endianness.
        acc ^= int.from_bytes(chunk, "little")
    return acc.to_bytes(chunk_len, "little")


def split_block_in_chunks(block: bytes, nb_chunks: int) -> list[bytes]:
    """Pad ``block`` and split it into ``nb_chunks`` equal-sized chunks.

    Uses PKCS#7-style padding where every padding byte stores ``padding_len``
    (always at least 1 byte, up to ``nb_chunks`` bytes). Capping ``nb_chunks``
    at 255 guarantees ``padding_len`` fits in a single byte, allowing direct
    encoding via ``bytes([padding_len])`` without ``struct.pack``.
    """
    assert 2 <= nb_chunks <= 255
    chunk_size = len(block) // nb_chunks + 1
    padding_len = chunk_size * nb_chunks - len(block)
    assert 1 <= padding_len <= nb_chunks
    padded_block = block + bytes([padding_len]) * padding_len
    return [padded_block[i * chunk_size : (i + 1) * chunk_size] for i in range(nb_chunks)]


def generate_checksum_chunk(chunks: list[bytes]) -> bytes:
    """Compute the RAID5 XOR parity chunk across all data chunks."""
    assert len(chunks) >= 2
    return _xor_chunks(chunks)


def rebuild_block_from_chunks(chunks: list[bytes | None], checksum: bytes | None) -> bytes:
    """Reconstruct the original unpadded block from data chunks (and parity if needed).

    If exactly one chunk in ``chunks`` is ``None``, recovers it by XORing the
    remaining data chunks with ``checksum``, then strips the trailing PKCS#7-style
    padding bytes.
    """
    missing_indices = [i for i, chunk in enumerate(chunks) if chunk is None]
    if missing_indices:
        assert len(missing_indices) == 1
        assert checksum is not None
        missing_idx = missing_indices[0]
        present_chunks = [chunk for chunk in chunks if chunk is not None]
        chunks[missing_idx] = _xor_chunks([*present_chunks, checksum])

    complete_chunks: list[bytes] = [chunk for chunk in chunks if chunk is not None]
    assert len(complete_chunks) == len(chunks)

    padded_block = b"".join(complete_chunks)
    padding_len = padded_block[-1]
    assert 1 <= padding_len <= len(chunks)
    return padded_block[:-padding_len]


class RAID5BlockStoreComponent(BaseBlockStoreComponent):
    """Stripe blocks across N-1 data nodes with a single XOR parity node (N >= 3).

    Blocks are padded and split evenly across all child block stores *except*
    the last one which is dedicated XOR parity:

    - ``blockstores[:-1]``: nodes used to store block data
    - ``blockstores[-1]`` : node used to store block bitwise XOR checksums

    BaseBlockStoreComponents implementation details:
    - ``create`` writes all data chunks and the parity chunk concurrently. When
      ``partial_create_ok`` is True, up to 1 node write failure is tolerated.

    - ``read`` fetches only the N-1 data nodes on the happy path. If a single
      data node fails, it fetches the parity chunk and reconstructs the missing
      chunk via XOR; if 2 or more nodes fail, the read fails.
    """

    def __init__(
        self,
        blockstores: list[BaseBlockStoreComponent],
        partial_create_ok: bool = False,
    ) -> None:
        if len(blockstores) < 3:
            raise ValueError("RAID5 block store needs at least 3 child block stores")
        if len(blockstores) > 256:
            raise ValueError("RAID5 block store supports at most 256 child block stores")

        # NOTE: this is RAID4 behavior, not true RAID5
        # This implementation places every parity chunk on the last node (blockstores[-1]),
        # creating a write hotspot on it rather than rotating parity across nodes.
        self.blockstores = blockstores
        self.data_blockstores = blockstores[:-1]
        self.checksum_blockstore = blockstores[-1]
        self.partial_create_ok = partial_create_ok

    @override
    async def read(
        self, organization_id: OrganizationID, block_id: BlockID
    ) -> bytes | BlockStoreReadBadOutcome:
        # 1. Start with a list of STORE_UNAVAILABLE as result for all child blockstores
        fetch_results: list[bytes | BlockStoreReadBadOutcome] = [
            BlockStoreReadBadOutcome.STORE_UNAVAILABLE for _ in self.data_blockstores
        ]

        async def _fetch_from_blockstore(index: int, node: BaseBlockStoreComponent) -> None:
            # 2. Update result based on actual read from the child blockstore,
            # this could be either STORE_UNAVAILABLE, BLOCK_NOT_FOUND, or the actual block.
            fetch_results[index] = await node.read(organization_id, block_id)

        async with anyio.create_task_group() as task_group:
            for i, blockstore in enumerate(self.data_blockstores):
                task_group.start_soon(partial(_fetch_from_blockstore, i, blockstore))

        errors = sum(1 for res in fetch_results if isinstance(res, BlockStoreReadBadOutcome))
        if errors == 0:
            # No error, return block (re)built from data chunks
            return rebuild_block_from_chunks(
                [res if isinstance(res, bytes) else None for res in fetch_results],
                checksum=None,
            )

        if errors > 1:
            # More than 1 error, cannot use parity chunk to rebuild the block
            if all(res == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND for res in fetch_results):
                return BlockStoreReadBadOutcome.BLOCK_NOT_FOUND
            return BlockStoreReadBadOutcome.STORE_UNAVAILABLE

        # Exactly 1 error, use parity chunk to rebuild the block
        assert sum(1 for res in fetch_results if isinstance(res, BlockStoreReadBadOutcome)) == 1
        checksum = await self.checksum_blockstore.read(organization_id, block_id)
        if isinstance(checksum, BlockStoreReadBadOutcome):
            # Error reading the parity chunk, all hope is lost
            if checksum == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND and all(
                res == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND
                for res in fetch_results
                if isinstance(res, BlockStoreReadBadOutcome)
            ):
                return BlockStoreReadBadOutcome.BLOCK_NOT_FOUND
            return BlockStoreReadBadOutcome.STORE_UNAVAILABLE

        return rebuild_block_from_chunks(
            [res if isinstance(res, bytes) else None for res in fetch_results],
            checksum=checksum,
        )

    @override
    async def create(
        self, organization_id: OrganizationID, block_id: BlockID, block: bytes
    ) -> BlockStoreCreateBadOutcome | None:
        # 0. Build data chunks and checksum chunk (payloads) from block
        chunks = split_block_in_chunks(block, len(self.data_blockstores))
        checksum = generate_checksum_chunk(chunks)
        payloads = [*chunks, checksum]

        # 1. Start with a list of STORE_UNAVAILABLE as result for all child blockstores
        create_results: list[BlockStoreCreateBadOutcome | None] = [
            BlockStoreCreateBadOutcome.STORE_UNAVAILABLE for _ in self.blockstores
        ]

        async def _create_on_blockstore(
            index: int, blockstore: BaseBlockStoreComponent, payload: bytes
        ) -> None:
            # 2. Update result based on actual create on the child blockstore,
            # this could be either STORE_UNAVAILABLE or None (if no error)
            create_results[index] = await blockstore.create(organization_id, block_id, payload)

        async with anyio.create_task_group() as task_group:
            for i, (blockstore, payload) in enumerate(zip(self.blockstores, payloads, strict=True)):
                task_group.start_soon(partial(_create_on_blockstore, i, blockstore, payload))

        errors = sum(1 for res in create_results if res is not None)
        if errors == 0:
            return None
        if self.partial_create_ok and errors <= 1:
            return None
        return BlockStoreCreateBadOutcome.STORE_UNAVAILABLE

    @override
    async def wipe_organization_data(self, organization_id: OrganizationID) -> None:
        async with anyio.create_task_group() as task_group:
            for blockstore in self.blockstores:
                task_group.start_soon(blockstore.wipe_organization_data, organization_id)
