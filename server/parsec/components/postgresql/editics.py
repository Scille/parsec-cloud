# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from typing import override

import anyio

from parsec.components.editics.component import BaseEditicsComponent
from parsec.components.editics.durable import DurableDocumentSession
from parsec.components.editics.types import (
    EditicsDocumentSessionKey,
    EditicsFetchInitialContentBadOutcome,
    EditicsUploadInitialContentBadOutcome,
    StoredChange,
)
from parsec.components.events import EventBus
from parsec.components.postgresql import AsyncpgConnection, AsyncpgPool
from parsec.components.postgresql.editics_durable_purge import editics_durable_purge
from parsec.components.postgresql.editics_fetch_initial_content import (
    editics_fetch_initial_content,
)
from parsec.components.postgresql.editics_load_session import editics_load_session
from parsec.components.postgresql.editics_mark_no_participants import (
    editics_mark_no_participants,
)
from parsec.components.postgresql.editics_record_persist import editics_record_persist
from parsec.components.postgresql.editics_save_changes import editics_save_changes
from parsec.components.postgresql.editics_upload_initial_content import (
    editics_upload_initial_content,
)
from parsec.components.postgresql.utils import transaction
from parsec.config import BackendConfig
from parsec.editics_protocol import EditicsTimestampMs


class PGEditicsComponent(BaseEditicsComponent):
    def __init__(
        self,
        pool: AsyncpgPool,
        config: BackendConfig,
        event_bus: EventBus,
        background_task_group: anyio.abc.TaskGroup,
    ) -> None:
        super().__init__(config, event_bus, background_task_group)
        self.pool = pool

    @classmethod
    @asynccontextmanager
    async def run(
        cls,
        pool: AsyncpgPool,
        config: BackendConfig,
        event_bus: EventBus,
    ) -> AsyncGenerator[PGEditicsComponent]:
        async with anyio.create_task_group() as tg:
            yield cls(pool, config, event_bus, tg)
            tg.cancel_scope.cancel()

    @override
    @transaction
    async def _storage_load_session(
        self,
        conn: AsyncpgConnection,
        key: EditicsDocumentSessionKey,
        now_ms: EditicsTimestampMs,
    ) -> DurableDocumentSession | None:
        return await editics_load_session(conn, key, now_ms)

    @override
    @transaction
    async def _storage_upload_initial_content(
        self,
        conn: AsyncpgConnection,
        key: EditicsDocumentSessionKey,
        created_at: EditicsTimestampMs,
        last_persisted_timestamp: EditicsTimestampMs,
        now_ms: EditicsTimestampMs,
        key_index: int,
        parts: AsyncIterator[bytes | memoryview[int]],
    ) -> EditicsUploadInitialContentBadOutcome | None:
        return await editics_upload_initial_content(
            conn,
            key,
            created_at,
            last_persisted_timestamp,
            now_ms,
            key_index,
            parts,
        )

    @override
    async def _storage_fetch_initial_content(
        self,
        key: EditicsDocumentSessionKey,
    ) -> tuple[int, AsyncIterator[bytes]] | EditicsFetchInitialContentBadOutcome:
        return await editics_fetch_initial_content(self.pool, key)

    @override
    @transaction
    async def _storage_save_changes(
        self,
        conn: AsyncpgConnection,
        key: EditicsDocumentSessionKey,
        delete_index: int | None,
        start_index: int,
        new_changes: list[StoredChange],
        last_change_or_truncate_timestamp: EditicsTimestampMs,
        first_change_or_truncate_since_persist_timestamp: EditicsTimestampMs | None,
        now_ms: EditicsTimestampMs,
    ) -> None:
        return await editics_save_changes(
            conn,
            key,
            delete_index,
            start_index,
            new_changes,
            last_change_or_truncate_timestamp,
            first_change_or_truncate_since_persist_timestamp,
            now_ms,
        )

    @override
    @transaction
    async def _storage_record_persist(
        self,
        conn: AsyncpgConnection,
        key: EditicsDocumentSessionKey,
        last_persisted_timestamp: EditicsTimestampMs,
        first_change_or_truncate_since_persist_timestamp: EditicsTimestampMs | None,
        now_ms: EditicsTimestampMs,
    ) -> None:
        return await editics_record_persist(
            conn,
            key,
            last_persisted_timestamp,
            first_change_or_truncate_since_persist_timestamp,
            now_ms,
        )

    @override
    @transaction
    async def _storage_mark_no_participants(
        self,
        conn: AsyncpgConnection,
        key: EditicsDocumentSessionKey,
    ) -> None:
        return await editics_mark_no_participants(conn, key)

    @override
    @transaction
    async def _storage_durable_purge(
        self,
        conn: AsyncpgConnection,
        live_keys: list[EditicsDocumentSessionKey],
        now_ms: EditicsTimestampMs,
        heartbeat_cutoff_ms: EditicsTimestampMs,
        stalled_cutoff_ms: EditicsTimestampMs,
    ) -> list[EditicsDocumentSessionKey]:
        return await editics_durable_purge(
            conn,
            live_keys,
            now_ms,
            heartbeat_cutoff_ms,
            stalled_cutoff_ms,
        )
