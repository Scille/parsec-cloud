# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec.editics_protocol import (
    EditicsClientEventIsSaveLock,
    EditicsClientEventSaveChanges,
    EditicsClientEventUnLockDocument,
    EditicsClientEventUnSaveLock,
    EditicsServerEventReleaseLock,
    EditicsServerEventSaveChanges,
    EditicsServerEventSaveLock,
    EditicsServerEventSavePartChanges,
    EditicsServerEventUnSaveLock,
    SaveChangeRecord,
)
from parsec.logging import get_logger

from .document_session import EditicsDocumentSession
from .document_session_helpers import _release_auth_lock
from .durable import BaseEditicsStorage
from .locks import recalculate_locks, release_participant_locks
from .participant_session import ParticipantSession
from .types import EditicsDocumentSessionKey, EditicsParticipantSendResult, StoredChange

logger = get_logger()


async def handle_unlock_document(
    storage: BaseEditicsStorage,
    session_key: EditicsDocumentSessionKey,
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    event: EditicsClientEventUnLockDocument,
) -> EditicsServerEventUnSaveLock | None:
    reply = None
    # UNDO support: a `deleteIndex` asks the server to destroy all
    # the stored changes above the client's save point (the client
    # drops the matching points from its own history at the same time,
    # so both sides stay index-aligned).
    # Like the real OnlyOffice server (its `checkEndAuthLock`, which
    # handles this *before* anything else), an index above the
    # current change count is logged and ignored.
    if event.deleteIndex is not None:
        if event.deleteIndex < len(session.changes):
            # Ditto the `saveChanges` handling: the truncation
            # mutated the session state, so the timestamps the
            # persist logic relies on are bumped.
            truncation_time = session.monotonic_now()
            new_first_change_ts = (
                session.first_change_or_truncate_since_persist_timestamp
                if session.first_change_or_truncate_since_persist_timestamp is not None
                else truncation_time
            )
            await storage._storage_save_changes(
                key=session_key,
                delete_index=event.deleteIndex,
                start_index=event.deleteIndex,
                new_changes=[],
                last_change_or_truncate_timestamp=truncation_time,
                first_change_or_truncate_since_persist_timestamp=new_first_change_ts,
                now_ms=truncation_time,
            )
            del session.changes[event.deleteIndex :]
            session.last_change_or_truncate_timestamp = truncation_time
            session.first_change_or_truncate_since_persist_timestamp = new_first_change_ts
        elif event.deleteIndex > len(session.changes):
            # Like the real OnlyOffice server's `checkEndAuthLock`:
            # - A `deleteIndex` equal to the current change count is
            #   a silent no-op (nothing to destroy)
            # - An index above it is a client bookkeeping error (note
            #   this is not necessary due to a client bug, it can also
            #   occur with concurrent changes: an undo arrives first
            #   and makes the other change's deleteIndex appear
            #   "above count" for a healthy client).
            logger.warning(
                f"Client event `unLockDocument`'s `deleteIndex={event.deleteIndex}` "
                f"is incompatible with server's session changes count `{len(session.changes)}`"
            )
    # `isSave` asks to cancel an in-progress save: release the save
    # lock if the participant holds it.
    save_canceled = event.isSave and session.save_lock_holder == participant.participant_session_id
    if save_canceled:
        session.save_lock_holder = None
    # The truncation (i.e. the `deleteIndex` handling above, whatever
    # it did to the history) and the save cancellation are both
    # acknowledged with a single `unSaveLock` reply with `index=None`
    # (no save point was established): a truncation acknowledgement
    # carries the session's current `time`/`syncChangesIndex` (the
    # client cannot know them by itself), while a pure cancellation
    # carries `None` for both, like the OnlyOffice protocol's `-1`
    # cancel sentinels (a canceled save mutates nothing, so there is
    # no state update to report).
    # Note no reply is sent otherwise: a mere auth lock release
    # (`unlock`) or locks release (`releaseLocks`) keeps having
    # none, like in the OnlyOffice protocol.
    if save_canceled or event.deleteIndex is not None:
        truncated = event.deleteIndex is not None
        reply = EditicsServerEventUnSaveLock(
            index=None,
            time=session.last_change_or_truncate_timestamp if truncated else None,
            syncChangesIndex=len(session.changes) if truncated else None,
        )
    # `releaseLocks` asks to release the region locks held by the
    # participant: like the OnlyOffice server, the releasing
    # participant is notified too (a `releaseLock` event carrying
    # its own released descriptors, acknowledging what was
    # released), and the other participants receive the same
    # event broadcast.
    if event.releaseLocks:
        released_locks = release_participant_locks(session, participant)
        if released_locks:
            broadcasted_event = EditicsServerEventReleaseLock(locks=released_locks)
            for other_participant in session.participants.values():
                other_participant.send_event(broadcasted_event)
    # Note there is no holder check: the client sends
    # `unLockDocument{unlock:true}` when it switches to co-editing
    # mode (see the auth lock logic in the `auth` handling), which
    # may happen even though nobody holds the auth lock, in which case
    # this is a no-op, like for the OnlyOffice protocol's fencing-token
    # check. Conversely, the client may send it after the lock was
    # already released (e.g. a save was in progress when it switched
    # to co-editing mode), while participants are still queued waiting
    # for their `auth`.
    if event.unlock:
        _release_auth_lock(session)
    return reply


def handle_is_save_lock(
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    event: EditicsClientEventIsSaveLock,
) -> EditicsServerEventSaveLock:
    # Try to take the save lock.
    # Lock is denied as long as the client's `syncChangesIndex` is
    # desynchronized.
    # Notes:
    # - `syncChangesIndex == 0` means the client has just joined the
    #   session and hasn't loaded any changes, and hence is never
    #   considered desynchronized.
    # - `syncChangesIndex` may stay the same in case of undo + new changes,
    #   however undo is only used in single-editor mode (in co-editors a
    #   change undoing the previous change is used instead). So there
    #   is no risk of having the server miss desynchronization this way.
    desynchronized = event.syncChangesIndex not in (0, len(session.changes))
    if not desynchronized and session.save_lock_holder in (
        None,
        participant.participant_session_id,
    ):
        session.save_lock_holder = participant.participant_session_id
        return EditicsServerEventSaveLock(lockedBySomebodyElse=False)
    else:
        return EditicsServerEventSaveLock(lockedBySomebodyElse=True)


async def handle_save_changes(
    storage: BaseEditicsStorage,
    session_key: EditicsDocumentSessionKey,
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    event: EditicsClientEventSaveChanges,
) -> EditicsParticipantSendResult:
    # No modification is allowed before an editor has uploaded the
    # initial content.
    # This should occurs though since an editor client is expected to
    # do the upload before actually starting the OnlyOffice editor.
    if not session.initial_content_uploaded:
        logger.warning("Discarding `saveChanges` event: no initial content in the session")
        # Kick the client out since it is most likely buggy
        return participant.access_denied_close_sse(
            send_disconnect_reason_event=False,
            description="`saveChange` send before initial content upload",
        )

    # Saving requires the save lock: OnlyOffice (re)acquires it at
    # the start of `saveChanges`, so do the same as a safety net.
    if session.save_lock_holder is None:
        session.save_lock_holder = participant.participant_session_id
    elif session.save_lock_holder != participant.participant_session_id:
        # Another participant holds the save lock, this should not
        # happen given the client is expected to acquire the lock
        # with `isSaveLock` first...
        logger.warning("Discarding `saveChanges` event: save lock held by another participant")
        # OnlyOffice server just discard the event, but it is safer to
        # kick the client out.
        return participant.access_denied_close_sse(
            send_disconnect_reason_event=False,
            description="`saveChange` send but save lock held by another participant",
        )

    # Undo support: truncate the change history from `deleteIndex`
    # (OnlyOffice semantics: only honored on the first chunk of the
    # save, `null` meaning no truncation).
    delete_index = event.deleteIndex if event.startSaveChanges else None
    actual_delete_index: int | None = None
    if delete_index is not None:
        if delete_index < len(session.changes):
            actual_delete_index = delete_index
        elif delete_index > len(session.changes):
            # Same defensive handling as `unLockDocument`:
            # - A `deleteIndex` equal to the current change count is
            #   a silent no-op (nothing to destroy), only an index ABOVE
            #   it is a client bookkeeping error.
            logger.warning(
                f"Client event `saveChanges`'s `deleteIndex={delete_index}` "
                f"is incompatible with server's session changes count `{len(session.changes)}`"
            )

    # Store the new changes (one entry per change fragment, i.e.
    # OnlyOffice `puckerIndex += len(encryptedChanges)`)
    start_index = actual_delete_index if actual_delete_index is not None else len(session.changes)
    changes_time = session.monotonic_now()
    new_stored_changes = [
        StoredChange(
            timestamp=changes_time,
            author_device_id=participant.device_id,
            author_index=participant.index,
            encrypted_change=encrypted_change,
        )
        for encrypted_change in event.encryptedChanges
    ]
    # The save mutated the session state (changes stored and/or history truncated): bump
    # the timestamps the persist logic relies on. Note `changes_time` is drawn after the
    # truncation, so it is strictly greater than any earlier change/truncation timestamp.
    if actual_delete_index is not None or new_stored_changes:
        new_first_change_ts = (
            session.first_change_or_truncate_since_persist_timestamp
            if session.first_change_or_truncate_since_persist_timestamp is not None
            else changes_time
        )
        await storage._storage_save_changes(
            key=session_key,
            delete_index=actual_delete_index,
            start_index=start_index,
            new_changes=new_stored_changes,
            last_change_or_truncate_timestamp=changes_time,
            first_change_or_truncate_since_persist_timestamp=new_first_change_ts,
            now_ms=changes_time,
        )
        if actual_delete_index is not None:
            del session.changes[actual_delete_index:]
        session.changes.extend(new_stored_changes)
        session.last_change_or_truncate_timestamp = changes_time
        session.first_change_or_truncate_since_persist_timestamp = new_first_change_ts
    # Save point for the saver (OnlyOffice semantics: only the first
    # chunk of a non-truncating save establishes a new save point).
    # `None` when no new save point is established (intermediate
    # chunk or truncating save), where OnlyOffice uses `-1`.
    changes_index = start_index if delete_index is None and event.startSaveChanges else None

    # `releaseLocks` asks to release the region locks held by the
    # saver after the save: the released blocks are carried in the
    # broadcast so the other participants update their lock table.
    released_locks = release_participant_locks(session, participant) if event.releaseLocks else []

    # A spreadsheet structural change (columns/rows inserted or
    # deleted) shifts the geometry: like the OnlyOffice server, the
    # stored locked ranges of the OTHER participants are
    # recalculated so they follow the shifted cells.
    # This is a no-op for the saves without structural change info
    # (`recalculate_locks` skips the `None` axes).
    if event.endSaveChanges:
        recalculate_locks(
            session,
            (participant.device_id, participant.index),
            index_cols=event.excelAdditionalInfoIndexCols,
            index_rows=event.excelAdditionalInfoIndexRows,
        )

    # Broadcast the changes to the other participants (the saver gets
    # `unSaveLock`/`savePartChanges` replies instead)
    broadcasted_event = EditicsServerEventSaveChanges(
        author=(participant.device_id, participant.index),
        changes=[
            SaveChangeRecord(
                time=changes_time,
                encryptedChange=encrypted_change,
            )
            for encrypted_change in event.encryptedChanges
        ],
        time=session.last_change_or_truncate_timestamp,
        changesIndex=len(session.changes),
        syncChangesIndex=len(session.changes),
        endSaveChanges=event.endSaveChanges,
        excelAdditionalInfoIndexCols=event.excelAdditionalInfoIndexCols,
        excelAdditionalInfoIndexRows=event.excelAdditionalInfoIndexRows,
        encryptedCursorAdditionalInfo=event.encryptedCursorAdditionalInfo,
        locks=released_locks,
    )
    for other_participant in session.participants.values():
        if other_participant.participant_session_id == participant.participant_session_id:
            continue
        other_participant.send_event(broadcasted_event)

    if event.endSaveChanges:
        # Save complete: release the save lock and reply to the saver
        # with its new save point. The reply's time is the session's
        # last change-or-truncation timestamp (i.e. the `saveChanges`
        # broadcasts only carry the *others'* changes' times, this
        # reply is how the saver also tracks when its own changes and
        # undo mutate the session).
        if session.save_lock_holder == participant.participant_session_id:
            session.save_lock_holder = None
        return EditicsServerEventUnSaveLock(
            index=changes_index,
            time=session.last_change_or_truncate_timestamp,
            syncChangesIndex=len(session.changes),
        )
    else:
        # Intermediate chunk of a save too big for a single event:
        # acknowledge it and wait for the next one. Note unlike
        # `unSaveLock` (which uses `None`), `savePartChanges` keeps
        # the OnlyOffice `-1` "no save point" sentinel.
        return EditicsServerEventSavePartChanges(
            changesIndex=changes_index if changes_index is not None else -1,
            syncChangesIndex=len(session.changes),
            time=session.last_change_or_truncate_timestamp,
        )


def handle_un_save_lock(
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    event: EditicsClientEventUnSaveLock,
) -> EditicsServerEventUnSaveLock:
    # Cancel the in-progress save: release the save lock and reply
    # with the cancellation reply (i.e. all fields `None`, matching
    # the OnlyOffice protocol's `-1` cancel sentinels: a canceled save
    # mutates nothing, so there is no state update to report).
    if session.save_lock_holder == participant.participant_session_id:
        session.save_lock_holder = None
    return EditicsServerEventUnSaveLock(index=None, time=None, syncChangesIndex=None)
