# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from parsec.editics_protocol import EditicsTimestampMs

from . import document_session as document_session_module
from .types import EditicsDocumentSessionKey

if TYPE_CHECKING:
    from .component import BaseEditicsComponent

DURABLE_PURGE_MONITOR_SLEEP_SECONDS: float = 60.0


# Isolate the sleep and now timestamp generation as they are mocked in the tests.
async def _durable_purge_monitor_sleep() -> EditicsTimestampMs:
    await anyio.sleep(DURABLE_PURGE_MONITOR_SLEEP_SECONDS)
    return document_session_module._editics_now()


async def durable_purge_monitor(component: BaseEditicsComponent) -> None:
    """Refresh durable heartbeats and purge abandoned editics sessions."""
    while True:
        now_ms = await _durable_purge_monitor_sleep()
        await run_durable_purge_cycle(component, now_ms)


async def run_durable_purge_cycle(
    component: BaseEditicsComponent, now_ms: EditicsTimestampMs
) -> None:
    # This cycle periodically:
    # 1) refreshes the heartbeat of sessions that still have connected
    #    participants on this server instance,
    # 2) purges from durable storage sessions that have no participants
    #    and whose changes have all been persisted (or are stalled beyond
    #    the configurable timeout),
    # 3) evicts abandoned in-memory sessions whose participants disconnected
    #    without sending `close` and never came back.
    heartbeat_cutoff_ms = now_ms - component._config.editics_durable_purge_heartbeat_timeout
    stalled_cutoff_ms = now_ms - component._config.editics_durable_purge_stalled_session_timeout

    live_durable_keys: list[EditicsDocumentSessionKey] = []
    abandoned_memory_keys: list[EditicsDocumentSessionKey] = []

    for session_key, session in list(component._document_sessions.items()):
        if any(p.connected for p in session.participants.values()):
            session.last_connected_at = now_ms
            if session.initial_content_uploaded:
                live_durable_keys.append(session_key)
        elif session.last_connected_at < heartbeat_cutoff_ms:
            abandoned_memory_keys.append(session_key)

    purged_durable_keys = set(
        await component._storage_durable_purge(
            live_keys=live_durable_keys,
            now_ms=now_ms,
            heartbeat_cutoff_ms=heartbeat_cutoff_ms,
            stalled_cutoff_ms=stalled_cutoff_ms,
        )
    )

    for session_key in set(abandoned_memory_keys) | purged_durable_keys:
        async with component._lock_session_key(session_key):
            session = component._document_sessions.get(session_key)
            if session is not None and not any(p.connected for p in session.participants.values()):
                if (
                    session_key in purged_durable_keys
                    or session.last_connected_at < heartbeat_cutoff_ms
                ):
                    del component._document_sessions[session_key]
