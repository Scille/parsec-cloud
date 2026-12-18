# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec._parsec import RealmRole
from parsec.components.auth import EditicsAuthInfo
from parsec.editics_protocol import (
    EditicsClientEventAuth,
    EditicsParticipantEntry,
    EditicsParticipantSessionID,
    EditicsServerEventConnectState,
    EditicsServerEventError,
    EditicsServerEventGetLock,
    EditicsServerEventWaitAuth,
)

from .document_session import EditicsDocumentSession
from .document_session_helpers import _participant_entries, _push_handshake_auth
from .locks import _lock_table_snapshot
from .participant_session import ParticipantSession, ParticipantSessionAuthed
from .types import EditicsParticipantSendBadOutcome, EditicsParticipantSendResult


def handle_auth(
    auth_info: EditicsAuthInfo,
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    participant_session_id: EditicsParticipantSessionID,
    event: EditicsClientEventAuth,
) -> EditicsParticipantSendResult:
    participant_view: bool

    match event.mode:
        case "edit":
            match auth_info.realm_role:
                case RealmRole.READER:
                    return EditicsParticipantSendBadOutcome.READER_MUST_BE_VIEWER

                case RealmRole.OWNER | RealmRole.MANAGER | RealmRole.CONTRIBUTOR:
                    participant_view = False

                case unknown:
                    # TODO: Implement `Enum` on `RealmRole` so we can use `assert_never` here
                    # (see https://github.com/Scille/parsec-cloud/issues/12725)
                    assert False, unknown

        case "view":
            participant_view = True

    # Handle transport-level reconnection of a participant.
    # Note we check the provided participant ID. This is expected to
    # be the same value the transport already carries (the participant ID
    # in the listen/send routes URL), but the transport *identifies* the connection
    # while this field is the client's *statement of intent*: the server only
    # restores a participant's session when the client explicitly says so, and
    # echoing the ID lets it validate the client's bookkeeping.
    if event.reconnect is not None:
        if event.reconnect.participantSessionId != participant_session_id:
            return EditicsParticipantSendBadOutcome.PARTICIPANT_SESSION_ID_MISMATCH
        # Participant sessions only live in server memory: if this participant
        # is not known as already authenticated (e.g. after a server restart,
        # or before any initial `auth`), refuse the restore so the client
        # restarts its editor cleanly.
        if participant.authed is None:
            return EditicsServerEventError(
                code=4010, description="Restore error. Document modified."
            )
        if participant.authed.view != participant_view:
            return EditicsParticipantSendBadOutcome.PARTICIPANT_MODE_MISMATCH

        # Reconnection is only possible if no modification occurred in the
        # meantime, for a non-viewer only: like the OnlyOffice server, we
        # don't check the viewers (their `lastOtherSaveTime` is not
        # meaningful, since they never save by themselves and hence have
        # no save point to be refused on).
        if session.changes and not participant.authed.view:
            last_change = session.changes[-1]
            if (
                # Consider the participant always know about its own changes...
                last_change.author_index != participant.index
                # ...otherwise the participant must know about the last change
                and event.reconnect.lastOtherSaveTime != last_change.timestamp
            ):
                # Note we don't clear `participant.authed` here: instead
                # the client should react to this event by closing the
                # co-authoring session (i.e. sending a `close` client event).
                return EditicsServerEventError(
                    code=4010, description="Restore error. Document modified."
                )

        # Reconnect

        # The OnlyOffice server re-adds a restored participant at the
        # end of the participants lists (its entry was dropped when
        # the connection was lost).
        del session.participants[participant_session_id]
        session.participants[participant_session_id] = participant
        # Back to single-editor mode: a restored non-viewer takes the
        # auth lock when no other established editor remains.
        # Note the lock is left as-is when already held: the holder
        # keeps it until its client switches to co-editing mode, and
        # the participants parked behind it keep waiting for its release.
        if (
            not participant_view
            and session.auth_lock_holder is None
            and not any(
                not other_authed.view
                for other in session.participants.values()
                if (
                    other.participant_session_id != participant.participant_session_id
                    and other.connected
                    and (other_authed := other.authed) is not None
                    and not other_authed.parked
                )
            )
        ):
            session.auth_lock_holder = participant.participant_session_id
        # Push the lock table (the OnlyOffice server pushes it as a
        # `getLock` event on restoration) to the restorer and the
        # non-viewer participants: its restore path re-checks the
        # blocks of a non-viewer restorer only, and the broadcast
        # targets the non-viewer connections.
        # Then broadcast the new participant list, and complete with
        # the `auth` reply: no changes backlog is pushed, the
        # participant never left the session logically so it already
        # has the changes.
        if not participant_view:
            lock_table_event = EditicsServerEventGetLock(locks=_lock_table_snapshot(session))
            for other in session.participants.values():
                other_authed = other.authed
                if other.participant_session_id != participant.participant_session_id and (
                    other_authed is None or other_authed.view
                ):
                    continue
                other.send_event(lock_table_event)
        # Restored participants don't take part in the auth lock logic
        # (the OnlyOffice server's `endAuth` only considers *fresh*
        # connections), so this broadcast always carries `waitAuth=false`,
        # even when the auth lock is held: the flag means "a newcomer
        # got parked behind the auth lock", not "the lock is held"
        # (see the `auth` handling).
        broadcasted_event = EditicsServerEventConnectState(
            participantsTimestamp=session.monotonic_now(),
            participants=_participant_entries(session),
            waitAuth=False,
        )
        for other in session.participants.values():
            if other.participant_session_id == participant.participant_session_id:
                continue
            other.send_event(broadcasted_event)
        _push_handshake_auth(session, participant, with_changes_backlog=False)
        return None

    # The handshake is complete: from now on the participant appears
    # in the participants lists (i.e. the `auth` replies and
    # `connectState` broadcasts), before that only its SSE
    # connection was registered in the session.
    participant.authed = ParticipantSessionAuthed(view=participant_view)

    # The RPC reply is either:
    # - `None`: For `authChanges`&`auth`, since they are send through SSE to stay ordered.
    # - `EditicsServerEventWaitAuth`: No ordering issue since it is a single event.
    rpc_reply: EditicsServerEventWaitAuth | None = None

    # Viewers are ignored from the auth lock logic (don't take or wait for lock)
    if participant_view:
        _push_handshake_auth(session, participant, with_changes_backlog=True)

    else:
        # Auth lock logic according to OnlyOffice 9.3.0 (`endAuth` in
        # the OnlyOffice server's `DocsCoServer.js`):
        # - Restored participants (i.e. `auth` with reconnection info,
        #   see above) never take part in the auth lock logic: they get
        #   their `auth` reply right away.
        # - The server parks a non-viewer newcomer only when it connects
        #   as exactly the *second* non-viewer of the session (`2 ===
        #   countNoView`): the newcomer receives a `waitAuth` server
        #   event, and the lock is taken on the established editor's
        #   behalf.
        # - Subsequent non-viewers *do not* get parked (the server-side
        #   `2 === countNoView` condition no longer holds): like the
        #   restore case, they get their `auth` reply right away.
        # - The lock holder releases the lock with an
        #   `unLockDocument{unlock:true}` client event. The client sends
        #   it when a `connectState` server event switches it from
        #   single-editor to co-editing mode (i.e. a participant list
        #   change leaving two non-viewers or more), *not* because of
        #   the `connectState`'s `waitAuth` flag, which the OnlyOffice
        #   client only ever uses for error logging.
        # - Once the lock is released, the server completes the handshake
        #   of *all* newcomers waiting on it: the subsequent non-viewer
        #   receives a second `auth` server event (the client is fine with
        #   that), hence the `parked` flag below marking newcomers that
        #   already got their `auth` reply.

        session_already_has_parked_participants = any(
            other_authed.parked
            for other in session.participants.values()
            if (
                other.participant_session_id != participant.participant_session_id
                and other.connected
                and (other_authed := other.authed) is not None
            )
        )

        if session.auth_lock_holder:
            # Mark the newcomer as waiting on the auth lock: the holder's
            # `unLockDocument{unlock:true}` completes its handshake (see
            # the auth lock logic comment above for why this also marks
            # newcomers that already got their `auth` reply).
            participant.authed.parked = True

        if session.auth_lock_holder and not session_already_has_parked_participants:
            # An established editor holds the auth lock, the newcomer
            # must be parked and wait until the holder releases it.
            assert session.auth_lock_holder is not None
            lock_holder = session.participants[session.auth_lock_holder]
            assert (
                lock_holder.authed is not None
            )  # Lock gets dropped whenever the participant leaves
            rpc_reply = EditicsServerEventWaitAuth(
                authLockedBy=EditicsParticipantEntry(
                    deviceId=lock_holder.device_id,
                    indexUser=lock_holder.index,
                    view=lock_holder.authed.view,  # Expected to be always be `False`
                )
            )
        else:
            # Lock is not held, or a newcomer is already parked behind
            # it (i.e. this newcomer is at least the third non-viewer:
            # the OnlyOffice server doesn't park it, but it still takes
            # part in the lock release completion below).

            session_already_has_editors = any(
                not other_authed.view
                for other in session.participants.values()
                if (
                    other.participant_session_id != participant.participant_session_id
                    and other.connected
                    and (other_authed := other.authed) is not None
                )
            )
            if not session_already_has_editors:
                # We are the first non-viewer connecting to the session,
                # so it switches to single-editor mode with us as the
                # auth lock holder.
                session.auth_lock_holder = participant.participant_session_id

            _push_handshake_auth(session, participant, with_changes_backlog=True)

    broadcasted_event = EditicsServerEventConnectState(
        participantsTimestamp=session.monotonic_now(),
        participants=_participant_entries(session),
        # The OnlyOffice server sets this flag only in this broadcast,
        # and only when the newcomer got parked behind the auth lock
        # (it is `false` in every other case, e.g. the restore and
        # disconnection broadcasts). Note the client does not use it
        # as a trigger: the lock holder releases the lock because of
        # the co-editing mode transition (see the auth lock logic
        # comment above), and only ever uses the flag for error logging.
        waitAuth=isinstance(rpc_reply, EditicsServerEventWaitAuth),
    )
    for other_participant in session.participants.values():
        if other_participant.participant_session_id == participant.participant_session_id:
            continue
        other_participant.send_event(broadcasted_event)

    return rpc_reply
