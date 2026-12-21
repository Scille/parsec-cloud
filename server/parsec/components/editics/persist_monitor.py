# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from collections.abc import Callable

import anyio

from parsec.config import BackendConfig
from parsec.editics_protocol import (
    EditicsServerEventParsecAssignPersist,
    EditicsServerEventParsecAssignPersistReason,
    EditicsTimestampMs,
)

from . import document_session as document_session_module
from .document_session import EditicsDocumentSession
from .types import EditicsDocumentSessionKey, PendingPersist, PersistAffinity

PERSIST_MONITOR_SLEEP_SECONDS: float = 1.0

type DocumentSessions = dict[EditicsDocumentSessionKey, EditicsDocumentSession]


# Isolate the sleep and now timestamp generation as they are mocked in the tests.
async def _persist_monitor_sleep() -> EditicsTimestampMs:
    await anyio.sleep(PERSIST_MONITOR_SLEEP_SECONDS)
    return document_session_module._editics_now()


async def persist_monitor(
    config: BackendConfig,
    get_document_sessions: Callable[[], DocumentSessions],
) -> None:
    # Persist monitor runs forever and poll each session regularly to determine when
    # (and by whom!) should a persist operation be run for any given document session.
    while True:
        now_ms = await _persist_monitor_sleep()

        for session in get_document_sessions().values():
            # Persist operation is already under way
            if session.pending_persist:
                if (
                    now_ms - session.pending_persist.persist_time
                ) < config.editics_persist_attempt_timeout:
                    continue
                else:
                    # Persist operation is too old, consider the assigned participant has failed
                    for participant in session.participants.values():
                        if participant.participant_session_id == session.pending_persist.assignee:
                            participant.persist_affinity = PersistAffinity.LatestFailure
                        elif participant.persist_affinity == PersistAffinity.LatestFailure:
                            participant.persist_affinity = PersistAffinity.PreviousFailure
                    session.pending_persist = None
                    # No `continue` here: we are going to re-assign the persist to someone else

            first_change_ts = session.first_change_or_truncate_since_persist_timestamp
            if first_change_ts is None:
                # No changes
                continue

            reason: EditicsServerEventParsecAssignPersistReason
            # Has a manual persist been requested and not fulfilled yet ?
            if session.persist_requested_by_participant_up_to is not None:
                assert (
                    session.persist_requested_by_participant_up_to
                    <= session.last_change_or_truncate_timestamp
                )
                # Manual persist: bypass min/max wait logic
                reason = "participantRequest"
            else:
                # The auto-save lets the changes settle for `min_wait`
                # (counted from the last change), but forces a round once
                # the oldest unpersisted change gets older than `max_wait`
                min_wait_reached = (
                    now_ms - session.last_change_or_truncate_timestamp
                ) > config.editics_persist_min_wait
                max_wait_reached = (now_ms - first_change_ts) > config.editics_persist_max_wait
                if not min_wait_reached and not max_wait_reached:
                    # Changes are too recent
                    continue
                reason = "autoSave"

            # Pick who should be in charge of the persist operation

            available_editors = (
                p
                for p in session.participants.values()
                if (
                    # Obviously ignore disconnected and not authenticated
                    p.connected
                    and p.authed
                    # Skip participant that are still waiting for the server
                    # `auth` event, as they are are likely to fail with a
                    # `notReady` outcome.
                    and not p.authed.parked
                    # A document can be opened in viewer mode by a user with
                    # write access on the workspace.
                    # However it would be strange to have a viewer editor
                    # triggering save in the workspace!
                    and not p.authed.view
                )
            )
            try:
                # Pick the editor with the best affinity, break tie on join order (oldest first)
                editor = min(available_editors, key=lambda p: (-p.persist_affinity, p.index))
            except ValueError:
                # Nobody available to save the changes :/
                continue

            # Register the persist operation and notify the picked participant

            persist_time = session.monotonic_now()
            session.pending_persist = PendingPersist(
                persist_time=persist_time,
                reason=reason,
                assignee=editor.participant_session_id,
            )
            editor.send_event(
                EditicsServerEventParsecAssignPersist(
                    persistTime=persist_time,
                    lastChangeTime=session.last_change_or_truncate_timestamp,
                    reason=reason,
                )
            )
