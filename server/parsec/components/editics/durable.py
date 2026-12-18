# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass

from parsec.editics_protocol import EditicsTimestampMs

from .types import (
    EditicsDocumentSessionKey,
    EditicsFetchInitialContentBadOutcome,
    EditicsUploadInitialContentBadOutcome,
    StoredChange,
)


@dataclass(slots=True)
class DurableDocumentSession:
    created_at: EditicsTimestampMs
    last_change_or_truncate_timestamp: EditicsTimestampMs
    first_change_or_truncate_since_persist_timestamp: EditicsTimestampMs | None
    last_persisted_timestamp: EditicsTimestampMs
    changes: list[StoredChange]


class BaseEditicsStorage(ABC):
    """Durable storage used by the editics component."""

    @abstractmethod
    async def _storage_load_session(
        self,
        key: EditicsDocumentSessionKey,
        now_ms: EditicsTimestampMs,
    ) -> DurableDocumentSession | None:
        raise NotImplementedError

    @abstractmethod
    async def _storage_upload_initial_content(
        self,
        key: EditicsDocumentSessionKey,
        created_at: EditicsTimestampMs,
        last_persisted_timestamp: EditicsTimestampMs,
        now_ms: EditicsTimestampMs,
        key_index: int,
        parts: AsyncIterator[bytes | memoryview[int]],
    ) -> EditicsUploadInitialContentBadOutcome | None:
        raise NotImplementedError

    @abstractmethod
    async def _storage_fetch_initial_content(
        self,
        key: EditicsDocumentSessionKey,
    ) -> tuple[int, AsyncIterator[bytes]] | EditicsFetchInitialContentBadOutcome:
        raise NotImplementedError

    @abstractmethod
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
        raise NotImplementedError

    @abstractmethod
    async def _storage_record_persist(
        self,
        key: EditicsDocumentSessionKey,
        last_persisted_timestamp: EditicsTimestampMs,
        first_change_or_truncate_since_persist_timestamp: EditicsTimestampMs | None,
        now_ms: EditicsTimestampMs,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    async def _storage_mark_no_participants(
        self,
        key: EditicsDocumentSessionKey,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    async def _storage_durable_purge(
        self,
        live_keys: list[EditicsDocumentSessionKey],
        now_ms: EditicsTimestampMs,
        heartbeat_cutoff_ms: EditicsTimestampMs,
        stalled_cutoff_ms: EditicsTimestampMs,
    ) -> list[EditicsDocumentSessionKey]:
        """Refresh live heartbeats and purge eligible sessions atomically."""
        raise NotImplementedError
