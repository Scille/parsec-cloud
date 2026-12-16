# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from functools import partial
from typing import override

import anyio

from parsec._parsec import BlockID, OrganizationID
from parsec.components.blockstore import (
    BaseBlockStoreComponent,
    BlockStoreCreateBadOutcome,
    BlockStoreReadBadOutcome,
)


class RAID1BlockStoreComponent(BaseBlockStoreComponent):
    """Mirror every block identically across all child blockstores.

    - ``create`` writes concurrently to every mirror. When ``partial_create_ok``
      is False, all mirrors must succeed; when True, at least one mirror must succeed.
    - ``read`` queries all mirrors in parallel and returns as soon as the first
      mirror responds with data, cancelling remaining in-flight reads.
    """

    def __init__(
        self,
        blockstores: list[BaseBlockStoreComponent],
        partial_create_ok: bool = False,
    ) -> None:
        if not blockstores:
            raise ValueError("RAID1 block store needs at least 1 child block store")
        self.blockstores = blockstores
        self.partial_create_ok = partial_create_ok

    @override
    async def read(
        self, organization_id: OrganizationID, block_id: BlockID
    ) -> bytes | BlockStoreReadBadOutcome:
        block_data: bytes | None = None
        # 1. Start with a list of STORE_UNAVAILABLE as result for all child blockstores
        read_results: list[bytes | BlockStoreReadBadOutcome] = [
            BlockStoreReadBadOutcome.STORE_UNAVAILABLE for _ in self.blockstores
        ]

        async with anyio.create_task_group() as task_group:

            async def _read_from_blockstore(
                index: int, blockstore: BaseBlockStoreComponent
            ) -> None:
                nonlocal block_data
                res = await blockstore.read(organization_id, block_id)
                # 2. Update result based on actual read from the child blockstore,
                # this could be either STORE_UNAVAILABLE, BLOCK_NOT_FOUND, or the actual block.
                read_results[index] = res
                if isinstance(res, bytes):
                    block_data = res
                    # 3. On succeed, we can safely cancel the task group
                    task_group.cancel_scope.cancel()

            for i, blockstore in enumerate(self.blockstores):
                task_group.start_soon(partial(_read_from_blockstore, i, blockstore))

        # Return either:
        # - block_data: if at least one child blockstore succeeds (RAID1 is mirroring blocks)
        # - BLOCK_NOT_FOUND: if block was not found in any child blockstore
        # - STORE_UNAVAILABLE: if none of the above
        if block_data is not None:
            return block_data
        if all(res == BlockStoreReadBadOutcome.BLOCK_NOT_FOUND for res in read_results):
            return BlockStoreReadBadOutcome.BLOCK_NOT_FOUND
        return BlockStoreReadBadOutcome.STORE_UNAVAILABLE

    @override
    async def create(
        self, organization_id: OrganizationID, block_id: BlockID, block: bytes
    ) -> BlockStoreCreateBadOutcome | None:
        # 1. Start with a list of STORE_UNAVAILABLE as result for all child blockstores
        create_results: list[BlockStoreCreateBadOutcome | None] = [
            BlockStoreCreateBadOutcome.STORE_UNAVAILABLE for _ in self.blockstores
        ]

        async def _create_on_blockstore(index: int, node: BaseBlockStoreComponent) -> None:
            # 2. Update result based on actual create on the child blockstore,
            # this could be either STORE_UNAVAILABLE or None (if no error)
            create_results[index] = await node.create(organization_id, block_id, block)

        async with anyio.create_task_group() as task_group:
            for i, blockstore in enumerate(self.blockstores):
                task_group.start_soon(partial(_create_on_blockstore, i, blockstore))

        errors = sum(1 for res in create_results if res is not None)
        if errors == 0:
            return None
        if self.partial_create_ok and errors < len(self.blockstores):
            return None
        return BlockStoreCreateBadOutcome.STORE_UNAVAILABLE

    @override
    async def wipe_organization_data(self, organization_id: OrganizationID) -> None:
        async with anyio.create_task_group() as task_group:
            for blockstore in self.blockstores:
                task_group.start_soon(blockstore.wipe_organization_data, organization_id)
