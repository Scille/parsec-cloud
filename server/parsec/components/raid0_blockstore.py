# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from typing import override

import anyio

from parsec._parsec import BlockID, OrganizationID
from parsec.components.blockstore import (
    BaseBlockStoreComponent,
    BlockStoreCreateBadOutcome,
    BlockStoreReadBadOutcome,
)


class RAID0BlockStoreComponent(BaseBlockStoreComponent):
    """Distribute (stripe) blocks across multiple child blockstores without redundancy.

    Each block is routed deterministically to a single child blockstore using
    ``block_id.int % len(blockstores)``. Reads and writes only touch that
    target store, trading fault tolerance for horizontal capacity/throughput.
    """

    def __init__(self, blockstores: list[BaseBlockStoreComponent]) -> None:
        if not blockstores:
            raise ValueError("RAID0 block store needs at least 1 child block store")
        self.blockstores = blockstores

    def _get_blockstore(self, block_id: BlockID) -> BaseBlockStoreComponent:
        return self.blockstores[block_id.int % len(self.blockstores)]

    @override
    async def read(
        self, organization_id: OrganizationID, block_id: BlockID
    ) -> bytes | BlockStoreReadBadOutcome:
        blockstore = self._get_blockstore(block_id)
        return await blockstore.read(organization_id, block_id)

    @override
    async def create(
        self, organization_id: OrganizationID, block_id: BlockID, block: bytes
    ) -> BlockStoreCreateBadOutcome | None:
        blockstore = self._get_blockstore(block_id)
        return await blockstore.create(organization_id, block_id, block)

    @override
    async def wipe_organization_data(self, organization_id: OrganizationID) -> None:
        async with anyio.create_task_group() as task_group:
            for blockstore in self.blockstores:
                task_group.start_soon(blockstore.wipe_organization_data, organization_id)
