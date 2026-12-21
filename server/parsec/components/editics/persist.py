# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec.editics_protocol import (
    EditicsClientEventParsecPersistOutcome,
    EditicsServerEventParsecPersisted,
)
from parsec.logging import get_logger

from .document_session import EditicsDocumentSession
from .participant_session import ParticipantSession
from .types import PersistAffinity

logger = get_logger()


def handle_request_persist(session: EditicsDocumentSession) -> None:
    # Do nothing if the document session is already fully persisted, as
    # this is likely due to a concurrent persist operation occurring
    # after the persist request was send.
    if session.first_change_or_truncate_since_persist_timestamp is not None:
        session.persist_requested_by_participant_up_to = session.last_change_or_truncate_timestamp
    # No HTTP reply: the requester learns of the completion through
    # the `parsecPersisted` broadcast (or locally, if it
    # ends up being the assignee).
    return None


def handle_persist_outcome(
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    event: EditicsClientEventParsecPersistOutcome,
) -> None:
    pending = session.pending_persist
    if (
        pending is None
        or pending.persist_time != event.persistTime
        or pending.assignee != participant.participant_session_id
    ):
        logger.info(
            "Ignoring mismatched persist outcome",
            session=session.document_session_id,
            participant=participant.participant_session_id,
            persist_time=event.persistTime,
            outcome=event.outcome,
        )
        return None

    match event.outcome:
        case "success":
            for p in session.participants.values():
                if p.persist_affinity == PersistAffinity.LatestSuccess:
                    p.persist_affinity = PersistAffinity.PreviousSuccess
            participant.persist_affinity = PersistAffinity.LatestSuccess
            # The assignee reports its persist completed: the workspace
            # file now contains at least the session state as of the
            # assignment (i.e. every change and history truncation with
            # a timestamp smaller than the assignment's `persistTime`,
            # the assignee being caught up and the SSE stream being
            # FIFO).
            #
            # Any change or undo the session got since then has a greater
            # timestamp, and hence keeps the session marked as needing a
            # new persist round.
            if session.last_change_or_truncate_timestamp <= pending.persist_time:
                # All changes has been persisted
                session.first_change_or_truncate_since_persist_timestamp = None
            else:
                # Some changes occurred after the last persist operation
                # has started (and hence are considered not persisted).
                #
                # First change timestamp must be overwritten since it
                # currently correspond of a change that was taken care
                # of by the last persist.
                #
                # However this means we have lost the timestamp of the
                # first change that wasn't part of the persist.
                # So we use the timestamp of the last change instead
                # (which is valid if there was a single change, and a
                # good enough approximation otherwise).
                session.first_change_or_truncate_since_persist_timestamp = (
                    session.last_change_or_truncate_timestamp
                )
            # Clear manual persist request if it has been fully fulfilled
            if (
                session.persist_requested_by_participant_up_to is not None
                and session.persist_requested_by_participant_up_to <= pending.persist_time
            ):
                session.persist_requested_by_participant_up_to = None
            session.pending_persist = None
            assert session.last_persisted_timestamp < pending.persist_time
            session.last_persisted_timestamp = pending.persist_time
            broadcasted_event = EditicsServerEventParsecPersisted(
                persistTime=pending.persist_time,
                author=(participant.device_id, participant.index),
            )
            for other in session.participants.values():
                other.send_event(broadcasted_event)
            return None

        case "notReady":
            participant.persist_affinity = PersistAffinity.PreviousNotReady
            # Just need to clear the assignment: the persist monitor will
            # then re-assign the persist operation to someone else during
            # its next cycle.
            session.pending_persist = None
            logger.info(
                "Persist assignee not ready",
                session=session.document_session_id,
                participant=participant.participant_session_id,
                details=event.details,
            )
            return None
