# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from typing import override

from parsec._parsec import BlockID, OrganizationID
from parsec.components.blockstore import (
    BaseBlockStoreComponent,
    BlockStoreCreateBadOutcome,
    BlockStoreReadBadOutcome,
)


class FakeBlockStore(BaseBlockStoreComponent):
    """Minimal in-memory BaseBlockStoreComponent implementation."""

    def __init__(self) -> None:
        self.blocks: dict[tuple[OrganizationID, BlockID], bytes] = {}

    @override
    async def read(
        self, organization_id: OrganizationID, block_id: BlockID
    ) -> bytes | BlockStoreReadBadOutcome:
        return self.blocks.get(
            (organization_id, block_id), BlockStoreReadBadOutcome.BLOCK_NOT_FOUND
        )

    @override
    async def create(
        self, organization_id: OrganizationID, block_id: BlockID, block: bytes
    ) -> BlockStoreCreateBadOutcome | None:
        self.blocks[(organization_id, block_id)] = block
        return None

    @override
    async def wipe_organization_data(self, organization_id: OrganizationID) -> None:
        self.blocks = {
            key: value for key, value in self.blocks.items() if key[0] != organization_id
        }
