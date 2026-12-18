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
from parsec.components.memory.datamodel import (
    MemoryDatamodel,
    MemoryEditicsSession,
    MemoryRealm,
)
from parsec.config import BackendConfig
from parsec.editics_protocol import EditicsTimestampMs


class MemoryEditicsComponent(BaseEditicsComponent):
    def __init__(
        self,
        data: MemoryDatamodel,
        config: BackendConfig,
        event_bus: EventBus,
        background_task_group: anyio.abc.TaskGroup,
    ) -> None:
        super().__init__(config, event_bus, background_task_group)
        self._data = data

    @classmethod
    @asynccontextmanager
    async def run(
        cls,
        data: MemoryDatamodel,
        config: BackendConfig,
        event_bus: EventBus,
    ) -> AsyncGenerator[MemoryEditicsComponent]:
        async with anyio.create_task_group() as tg:
            yield cls(data, config, event_bus, tg)
            tg.cancel_scope.cancel()

    def _get_realm(self, key: EditicsDocumentSessionKey) -> MemoryRealm | None:
        organization_id, realm_id, _ = key
        org = self._data.organizations.get(organization_id)
        if org is None:
            return None
        return org.realms.get(realm_id)

    @override
    async def _storage_load_session(
        self,
        key: EditicsDocumentSessionKey,
        now_ms: EditicsTimestampMs,
    ) -> DurableDocumentSession | None:
        _, _, document_id = key
        realm = self._get_realm(key)
        if realm is None:
            return None
        stored = realm.editics_sessions.get(document_id)
        if stored is None:
            return None
        stored.participants_heartbeat = now_ms
        return DurableDocumentSession(
            created_at=stored.created_at,
            last_change_or_truncate_timestamp=stored.last_change_or_truncate_timestamp,
            first_change_or_truncate_since_persist_timestamp=(
                stored.first_change_or_truncate_since_persist_timestamp
            ),
            last_persisted_timestamp=stored.last_persisted_timestamp,
            changes=list(stored.changes),
        )

    @override
    async def _storage_upload_initial_content(
        self,
        key: EditicsDocumentSessionKey,
        created_at: EditicsTimestampMs,
        last_persisted_timestamp: EditicsTimestampMs,
        now_ms: EditicsTimestampMs,
        key_index: int,
        parts: AsyncIterator[bytes | memoryview[int]],
    ) -> EditicsUploadInitialContentBadOutcome | None:
        _, _, document_id = key
        realm = self._get_realm(key)
        assert realm is not None
        if document_id in realm.editics_sessions:
            return EditicsUploadInitialContentBadOutcome.ALREADY_UPLOADED

        collected_parts = [bytes(part) async for part in parts]
        if not collected_parts:
            return EditicsUploadInitialContentBadOutcome.NO_PART_PROVIDED

        if document_id in realm.editics_sessions:
            return EditicsUploadInitialContentBadOutcome.ALREADY_UPLOADED

        realm.editics_sessions[document_id] = MemoryEditicsSession(
            created_at=created_at,
            initial_content_key_index=key_index,
            initial_content_parts=collected_parts,
            last_change_or_truncate_timestamp=0,
            first_change_or_truncate_since_persist_timestamp=None,
            last_persisted_timestamp=last_persisted_timestamp,
            last_activity_at=now_ms,
            participants_heartbeat=now_ms,
        )
        return None

    @override
    async def _storage_fetch_initial_content(
        self,
        key: EditicsDocumentSessionKey,
    ) -> tuple[int, AsyncIterator[bytes]] | EditicsFetchInitialContentBadOutcome:
        _, _, document_id = key
        realm = self._get_realm(key)
        if realm is None:
            return EditicsFetchInitialContentBadOutcome.NOT_UPLOADED
        stored = realm.editics_sessions.get(document_id)
        if stored is None:
            return EditicsFetchInitialContentBadOutcome.NOT_UPLOADED

        key_index = stored.initial_content_key_index
        parts = list(stored.initial_content_parts)

        async def _stream_parts() -> AsyncIterator[bytes]:
            for part in parts:
                yield part

        return (key_index, _stream_parts())

    @override
    async def _storage_save_changes(
        self,
        key: EditicsDocumentSessionKey,
        delete_index: int | None,
        start_index: int,
        new_changes: list[StoredChange],
        last_change_or_truncate_timestamp: EditicsTimestampMs,
        first_change_or_truncate_since_persist_timestamp: EditicsTimestampMs | None,
        now_ms: EditicsTimestampMs,
    ) -> None:
        _, _, document_id = key
        realm = self._get_realm(key)
        assert realm is not None
        stored = realm.editics_sessions[document_id]
        if delete_index is not None:
            del stored.changes[delete_index:]
        assert len(stored.changes) == start_index
        stored.changes.extend(new_changes)
        stored.last_change_or_truncate_timestamp = last_change_or_truncate_timestamp
        stored.first_change_or_truncate_since_persist_timestamp = (
            first_change_or_truncate_since_persist_timestamp
        )
        stored.last_activity_at = now_ms
        stored.participants_heartbeat = now_ms

    @override
    async def _storage_record_persist(
        self,
        key: EditicsDocumentSessionKey,
        last_persisted_timestamp: EditicsTimestampMs,
        first_change_or_truncate_since_persist_timestamp: EditicsTimestampMs | None,
        now_ms: EditicsTimestampMs,
    ) -> None:
        _, _, document_id = key
        realm = self._get_realm(key)
        assert realm is not None
        stored = realm.editics_sessions[document_id]
        stored.last_persisted_timestamp = last_persisted_timestamp
        stored.first_change_or_truncate_since_persist_timestamp = (
            first_change_or_truncate_since_persist_timestamp
        )
        stored.last_activity_at = now_ms
        stored.participants_heartbeat = now_ms

    @override
    async def _storage_mark_no_participants(
        self,
        key: EditicsDocumentSessionKey,
    ) -> None:
        _, _, document_id = key
        realm = self._get_realm(key)
        if realm is None:
            return
        stored = realm.editics_sessions.get(document_id)
        if stored is not None:
            stored.participants_heartbeat = None

    @override
    async def _storage_durable_purge(
        self,
        live_keys: list[EditicsDocumentSessionKey],
        now_ms: EditicsTimestampMs,
        heartbeat_cutoff_ms: EditicsTimestampMs,
        stalled_cutoff_ms: EditicsTimestampMs,
    ) -> list[EditicsDocumentSessionKey]:
        for key in live_keys:
            _, _, document_id = key
            realm = self._get_realm(key)
            if realm is not None:
                stored = realm.editics_sessions.get(document_id)
                if stored is not None:
                    stored.participants_heartbeat = now_ms

        purged_durable_keys: list[EditicsDocumentSessionKey] = []
        for org_id, org in self._data.organizations.items():
            for realm_id, realm in org.realms.items():
                for document_id, stored in list(realm.editics_sessions.items()):
                    no_live_participants = (
                        stored.participants_heartbeat is None
                        or stored.participants_heartbeat < heartbeat_cutoff_ms
                    )
                    persisted_or_stalled = (
                        stored.first_change_or_truncate_since_persist_timestamp is None
                        or stored.last_activity_at < stalled_cutoff_ms
                    )
                    if no_live_participants and persisted_or_stalled:
                        del realm.editics_sessions[document_id]
                        purged_durable_keys.append((org_id, realm_id, document_id))
        return purged_durable_keys
