# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from dataclasses import dataclass

from anyio import BrokenResourceError, ClosedResourceError, WouldBlock
from anyio.streams.memory import MemoryObjectSendStream

from parsec._parsec import DeviceID, UserID
from parsec.editics_protocol import (
    EditicsParticipantIndex,
    EditicsParticipantSessionID,
    EditicsServerEvent,
    EditicsServerEventDisconnectReason,
    EditicsTimestampMs,
)
from parsec.logging import get_logger

from .types import PersistAffinity

logger = get_logger()


@dataclass(slots=True)
class ParticipantSessionAuthed:
    # Joined while the auth lock was held: the participant is queued to receive
    # its `auth` server event when the lock is released.
    # Note this also marks newcomers that got their `auth` reply right away
    # (i.e. joining as a third+ non-viewer while the lock is held): the OnlyOffice
    # server completes the handshake of *all* newcomers waiting on the lock when
    # it is released, so they receive a second `auth` server event (which the
    # client tolerates).
    parked: bool = False
    # The participant takes part in the session as a view (i.e. read-only mode).
    # This mode is mandatory for user with only READER role, but can also be used
    # for user with write access (e.g. CONTRIBUTOR role) for live preview.
    # When in view mode, the participant never co-edits, and hence never holds nor
    # waits for the locks.
    view: bool = True


@dataclass(slots=True)
class ParticipantSession:
    """
    Represents a single OnlyOffice editor's *participant session* within a
    *document session* (see `EditicsDocumentSession`).

    - A device can have multiple participant sessions.
    - Participant sessions are automatically created on client request (typically
      the client starts by SSE on /listen route).
    - At most one SSE connection is possible for a given participant (any older
      one is considered as a zombie and gets closed when a new one arrives).
    - A participant session survives SSE disconnection: instead it is only destroyed
      when the client timeouts or sends a `close` event.
    """

    participant_session_id: EditicsParticipantSessionID
    index: EditicsParticipantIndex
    user_id: UserID
    device_id: DeviceID
    # Timestamp of the participant session's creation (i.e. the very first
    # connection of the participant).
    created_at: EditicsTimestampMs
    # `None` if no SSE connection is listening for the participant.
    # At most one SSE connection is possible for a given participant (any older
    # one is considered as a zombie and gets closed when a new one arrives).
    sse_channel_sender: MemoryObjectSendStream[EditicsServerEvent] | None = None
    # Completed its `auth` handshake: only then does the participant appear in
    # the participants lists (before that, only its SSE connection is
    # registered in the session).
    authed: ParticipantSessionAuthed | None = None
    persist_affinity: PersistAffinity = PersistAffinity.Unknown

    # Whether the participant currently has a live SSE connection: a participant
    # whose connection dropped is hidden from the participants lists and loses
    # the locks it holds, but stays in the session so the connection can be
    # restored.
    @property
    def connected(self) -> bool:
        return self.sse_channel_sender is not None

    def send_event(self, event: EditicsServerEvent) -> None:
        """
        Push `event` on the participant's SSE channel.

        No-op if:
        - it has no live SSE connection
        - it is not currently authenticated
        """
        if self.authed is None or self.sse_channel_sender is None:
            return
        try:
            self.sse_channel_sender.send_nowait(event)
        except WouldBlock:
            # The channel is full: close it so the coroutine serving the SSE
            # connection ends.
            logger.warning(
                "Closing SSE connection due to event channel full",
                participant=self.participant_session_id,
                device=self.device_id,
            )
            self.sse_channel_sender.close()
        except (BrokenResourceError, ClosedResourceError):
            # The channel is already closed (e.g. it was full and closed by a
            # previous event, or the SSE connection teardown is in progress).
            pass

    def access_denied_close_sse(
        self, send_disconnect_reason_event: bool = True, description: str | None = None
    ) -> EditicsServerEventDisconnectReason:
        event = EditicsServerEventDisconnectReason.access_denied(description=description)
        if send_disconnect_reason_event:
            self.send_event(event)

        if self.sse_channel_sender is not None:
            # Closing the channel will trigger teardown in `participant_listen()`.
            # Note `participant_listen()` will first pump all the events in the
            # channel (i.e. that have been send before the close) and send them
            # on the SSE. This is an expected behavior so that the `disconnectReason`
            # event is correctly provided to the client before closing the SSE.
            self.sse_channel_sender.close()

        # Don't set `self.sse_channel_sender` to `None` here: this done in
        # `participant_listen()`'s teardown with a guard to avoid overwriting a
        # newer connection.

        # Some access control are done when handling the `auth` client event,
        # so we have to invalidate the authentication: otherwise a CONTRIBUTOR
        # that sent a `auth` event as editor, and then became READER (hence
        # getting kicked out), could re-connect to get editor access!
        self.authed = None

        return event
