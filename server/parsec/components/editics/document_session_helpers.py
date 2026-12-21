# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec.editics_protocol import (
    AuthChangeRecord,
    EditicsParticipantEntry,
    EditicsServerEventAuth,
    EditicsServerEventAuthChanges,
    EditicsServerEventConnectState,
    EditicsServerEventReleaseLock,
    MessageRecord,
)

from .document_session import EditicsDocumentSession
from .locks import release_participant_locks
from .participant_session import ParticipantSession


def _participant_entries(session: EditicsDocumentSession) -> list[EditicsParticipantEntry]:
    return [
        EditicsParticipantEntry(
            indexUser=participant.index,
            deviceId=participant.device_id,
            view=participant.authed.view,
        )
        for participant in session.participants.values()
        # Connections that haven't completed their `auth` handshake are not
        # real participants yet and participants whose connection dropped
        # are hidden until they restore it.
        if participant.authed and participant.connected
    ]


def _push_handshake_auth(
    session: EditicsDocumentSession, participant: ParticipantSession, with_changes_backlog: bool
) -> None:
    """
    Push on the participant's SSE channel the `authChanges` and `auth` server events
    completing its handshake.

    Since a `auth` client event triggers two server events (i.e. optional
    `authChanges`, then `auth`), we must push them through the same SSE channel
    (instead of e.g. having one through the SSE and the other through the HTTP POST
    response) to ensure they stay ordered.
    """
    if with_changes_backlog and session.changes:
        participant.send_event(
            EditicsServerEventAuthChanges(
                changes=[
                    AuthChangeRecord(
                        index=index + 1,
                        author=(change.author_device_id, change.author_index),
                        time=change.timestamp,
                        encryptedChange=change.encrypted_change,
                    )
                    for index, change in enumerate(session.changes)
                ],
            )
        )

    participant.send_event(
        EditicsServerEventAuth(
            participants=_participant_entries(session),
            participantSessionId=participant.participant_session_id,
            participantIndexUser=participant.index,
            participantSessionTimeConnect=participant.created_at,
            openedAt=session.created_at,
            locks=list(session.region_locks.values()),
            messages=[
                MessageRecord(
                    time=m.timestamp,
                    author=(m.author_device_id, m.author_index),
                    encryptedMessage=m.encrypted_message,
                )
                for m in session.chat_messages
            ],
            initialContentUploaded=session.encrypted_initial_content is not None,
            lastPersistedTime=session.last_persisted_timestamp,
        )
    )


def _release_auth_lock(session: EditicsDocumentSession) -> None:
    """
    Release the auth lock and complete the handshake of the participants
    parked behind it.
    """
    session.auth_lock_holder = None
    for other in session.participants.values():
        if (other_authed := other.authed) and other_authed.parked:
            other_authed.parked = False
            _push_handshake_auth(session, other, with_changes_backlog=True)


def handle_participant_departure(
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    *,
    notify_lock_release: bool,
) -> None:
    """
    Shared departure handling for a participant leaving a document session,
    whether voluntarily (`close` client event) or by SSE connection loss.

    The leaving participant stays in `session.participants` for a disconnect
    (hidden from the participants lists, so the connection can be restored) and
    is already removed for a `close`: the snapshots and broadcasts below skip it
    by ID, which is a no-op in the `close` case.

    `notify_lock_release` controls whether the released region locks are
    broadcast as a `releaseLock` event (broadcast for a voluntary `close`; but
    none for a disconnect: the other participants learn about it when they next
    try to take the lock).
    """
    leaver_id = participant.participant_session_id

    # The leaver may be the current persist operation assignee
    if session.pending_persist is not None and session.pending_persist.assignee == leaver_id:
        # Just need to clear the assignment: the persist monitor will then re-assign
        # the persist operation to someone else during its next cycle.
        session.pending_persist = None

    # Snapshot of the remaining established editors (i.e. connected
    # participants that completed their handshake and are not waiting for
    # the auth lock) and of the parked participants, before the departure
    # handling below potentially un-parks anyone: a participant un-parked
    # by this departure is not "established".
    established_editors = [
        other
        for other in session.participants.values()
        if (
            other.participant_session_id != leaver_id
            and other.connected
            and other.authed is not None
            and not other.authed.parked
            and not other.authed.view
        )
    ]
    remaining_parked = any(
        other_authed.parked
        for other in session.participants.values()
        if (
            other.participant_session_id != leaver_id and (other_authed := other.authed) is not None
        )
    )

    # Release the save lock if the participant held it (no `unSaveLock` is
    # sent: the only participant it is relevant to is the one leaving).
    if session.save_lock_holder == leaver_id:
        session.save_lock_holder = None

    # Release the region locks held by the participant, optionally notifying
    # the other participants with a `releaseLock` event.
    released_locks = release_participant_locks(session, participant)
    if notify_lock_release and released_locks:
        broadcasted_event = EditicsServerEventReleaseLock(locks=released_locks)
        for other in session.participants.values():
            if other.participant_session_id != leaver_id:
                other.send_event(broadcasted_event)

    # Release the auth lock if the participant held it: the participants parked
    # behind it can then complete their handshake.
    if session.auth_lock_holder == leaver_id:
        _release_auth_lock(session)

    # Back to single-editor mode: when the departure leaves exactly one
    # established editor, it takes the auth lock again. The OnlyOffice server
    # has no such persistent state: this re-take is how our model reproduces
    # its parking rule.
    if session.auth_lock_holder is None and not remaining_parked and len(established_editors) == 1:
        session.auth_lock_holder = established_editors[0].participant_session_id

    # Broadcast the new participant list (without the departed participant) to
    # the remaining ones. Like the OnlyOffice server, the
    # broadcast always carries `waitAuth=false`: the flag means "a newcomer got
    # parked behind the auth lock" and is only ever set by the broadcast
    # announcing such a newcomer (see the `auth` handling), not here.
    broadcasted_event = EditicsServerEventConnectState(
        participantsTimestamp=session.monotonic_now(),
        participants=_participant_entries(session),
        waitAuth=False,
    )
    for other in session.participants.values():
        if other.participant_session_id != leaver_id:
            other.send_event(broadcasted_event)
