# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from enum import auto
from typing import TYPE_CHECKING

from parsec._parsec import BlockID, OrganizationID
from parsec.config import (
    BaseBlockStoreConfig,
    DisabledBlockStoreConfig,
    MockedBlockStoreConfig,
    PostgreSQLBlockStoreConfig,
    RAID0BlockStoreConfig,
    RAID1BlockStoreConfig,
    RAID5BlockStoreConfig,
    S3BlockStoreConfig,
    SWIFTBlockStoreConfig,
)
from parsec.types import BadOutcomeEnum

if TYPE_CHECKING:
    from parsec.components.memory.datamodel import MemoryDatamodel
    from parsec.components.postgresql import AsyncpgPool


class BlockStoreReadBadOutcome(BadOutcomeEnum):
    BLOCK_NOT_FOUND = auto()
    STORE_UNAVAILABLE = auto()


class BlockStoreCreateBadOutcome(BadOutcomeEnum):
    STORE_UNAVAILABLE = auto()


class BaseBlockStoreComponent:
    """Base interface for server-side block storage backends.

    BaseBlockStoreComponent wraps a distributed object storage service where
    there is no atomicity or object locking (that's how AWS S3 works).
    Two  consecutive ``create`` calls with the same ``(organization_id, block_id)``
    can both succeed, with eventual consistency converging on a single state.
    ``BlockComponent`` (which drives ``BlockStoreComponent``) is responsible for enforcing
    uniqueness and atomicity via PostgreSQL transactions.

    Key invariants for subclasses:
    - **Idempotent writes**: ``create`` must be idempotent, assuming repeated writes for the same
      ``(organization_id, block_id)`` carry identical client-side encrypted bytes.
      On partial write failures (e.g., in RAID  backends), retries overwrite all target stores
      since object storage lacks overwrite protection.
    - **Explicit error outcomes**: Never raise storage or network exceptions to callers.
      Map failures to ``BlockStoreReadBadOutcome`` or ``BlockStoreCreateBadOutcome`` enum values.
      Because ``BlockComponent`` verifies block existence in PostgreSQL beforehand,
      a missing block in storage indicates underlying storage corruption or desynchronization.
    - **Error logging:** Subclasses should log underlying storage errors, as they typically
      require operator maintenance.
    """

    async def read(
        self, organization_id: OrganizationID, block_id: BlockID
    ) -> bytes | BlockStoreReadBadOutcome:
        """Returns raw block bytes, ``BLOCK_NOT_FOUND``, or ``STORE_UNAVAILABLE``."""
        raise NotImplementedError

    async def create(
        self, organization_id: OrganizationID, block_id: BlockID, block: bytes
    ) -> BlockStoreCreateBadOutcome | None:
        """Returns ``None`` on success or ``STORE_UNAVAILABLE`` on failure."""
        raise NotImplementedError

    async def wipe_organization_data(self, organization_id: OrganizationID) -> None:
        """Deletes all stored blocks belonging to the given organization during tenant cleanup."""
        raise NotImplementedError


def blockstore_factory(
    config: BaseBlockStoreConfig,
    postgresql_pool: AsyncpgPool | None = None,
    mocked_data: MemoryDatamodel | None = None,
) -> BaseBlockStoreComponent:
    """Instantiate a blockstore backend from configuration.

    Builds single backends (PostgreSQL, S3, Swift, in-memory, or disabled)
    and recursively composes RAID wrappers (``RAID0``, ``RAID1``, ``RAID5``)
    from their nested sub-configurations.

    Raises ``ValueError`` if required dependencies or optional drivers are
    unavailable, or if a RAID5 layout has fewer than 3 nodes.
    """

    if isinstance(config, DisabledBlockStoreConfig):
        return BaseBlockStoreComponent()

    elif isinstance(config, MockedBlockStoreConfig):
        from parsec.components.memory import MemoryBlockStoreComponent

        if not mocked_data:
            raise ValueError("In-memory mocked block store is not available")
        return MemoryBlockStoreComponent(mocked_data)

    elif isinstance(config, PostgreSQLBlockStoreConfig):
        from parsec.components.postgresql.block import PGBlockStoreComponent

        if not postgresql_pool:
            raise ValueError("PostgreSQL block store is not available")
        return PGBlockStoreComponent(postgresql_pool)

    elif isinstance(config, S3BlockStoreConfig):
        try:
            from parsec.components.s3_blockstore import S3BlockStoreComponent

            return S3BlockStoreComponent(
                config.s3_region,
                config.s3_bucket,
                config.s3_key,
                config.s3_secret,
                config.s3_endpoint_url,
            )
        except ImportError as exc:
            raise ValueError("S3 block store is not available") from exc

    elif isinstance(config, SWIFTBlockStoreConfig):
        try:
            from parsec.components.swift_blockstore import SwiftBlockStoreComponent

            return SwiftBlockStoreComponent(
                config.swift_authurl,
                config.swift_tenant,
                config.swift_container,
                config.swift_user,
                config.swift_password,
            )
        except ImportError as exc:
            raise ValueError("Swift block store is not available") from exc

    elif isinstance(config, RAID1BlockStoreConfig):
        from parsec.components.raid1_blockstore import RAID1BlockStoreComponent

        blocks = [blockstore_factory(sub_conf, postgresql_pool) for sub_conf in config.blockstores]

        return RAID1BlockStoreComponent(blocks, partial_create_ok=config.partial_create_ok)

    elif isinstance(config, RAID0BlockStoreConfig):
        from parsec.components.raid0_blockstore import RAID0BlockStoreComponent

        blocks = [blockstore_factory(sub_conf, postgresql_pool) for sub_conf in config.blockstores]

        return RAID0BlockStoreComponent(blocks)

    elif isinstance(config, RAID5BlockStoreConfig):
        from parsec.components.raid5_blockstore import RAID5BlockStoreComponent

        if len(config.blockstores) < 3:
            raise ValueError("RAID5 block store needs at least 3 nodes")

        blocks = [blockstore_factory(sub_conf, postgresql_pool) for sub_conf in config.blockstores]

        return RAID5BlockStoreComponent(blocks, partial_create_ok=config.partial_create_ok)

    else:
        raise ValueError(f"Unknown block store configuration `{config}`")
