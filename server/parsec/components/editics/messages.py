# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec.editics_protocol import (
    EditicsClientEventCursor,
    EditicsClientEventMessage,
    EditicsServerEventCursor,
    EditicsServerEventMessage,
    MessageRecord,
)

from .document_session import EditicsDocumentSession
from .participant_session import ParticipantSession
from .types import ChatMessage


def handle_get_messages(session: EditicsDocumentSession) -> EditicsServerEventMessage:
    return EditicsServerEventMessage(
        messages=[
            MessageRecord(
                time=m.timestamp,
                author=(m.author_device_id, m.author_index),
                encryptedMessage=m.encrypted_message,
            )
            for m in session.chat_messages
        ],
    )


def handle_message(
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    event: EditicsClientEventMessage,
) -> EditicsServerEventMessage:
    message_record = MessageRecord(
        time=session.monotonic_now(),
        author=(participant.device_id, participant.index),
        encryptedMessage=event.encryptedMessage,
    )
    session.chat_messages.append(
        ChatMessage(
            timestamp=message_record.time,
            author_device_id=participant.device_id,
            author_index=participant.index,
            encrypted_message=event.encryptedMessage,
        ),
    )
    # Message is broadcasted to everyone (including the author), we
    # broadcast to the auth in the response since it is faster.
    broadcasted_event = EditicsServerEventMessage(messages=[message_record])
    for other_participant in session.participants.values():
        if other_participant.participant_session_id == participant.participant_session_id:
            continue
        other_participant.send_event(broadcasted_event)
    return broadcasted_event


def handle_cursor(
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    event: EditicsClientEventCursor,
) -> None:
    # Cursor messages are ephemeral (i.e. not part of the session
    # history like chat messages) and are only broadcasted to the
    # other participants.
    broadcasted_event = EditicsServerEventCursor(
        time=session.monotonic_now(),
        author=(participant.device_id, participant.index),
        encryptedCursor=event.encryptedCursor,
    )
    for other_participant in session.participants.values():
        if other_participant.participant_session_id == participant.participant_session_id:
            continue
        other_participant.send_event(broadcasted_event)
    return None
