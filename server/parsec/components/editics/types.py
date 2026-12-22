# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, auto

from anyio.streams.memory import MemoryObjectReceiveStream

from parsec._parsec import DeviceID, OrganizationID, VlobID
from parsec.editics_protocol import (
    EditicsEncryptedContent,
    EditicsParticipantIndex,
    EditicsParticipantSessionID,
    EditicsServerEvent,
    EditicsServerEventParsecAssignPersistReason,
    EditicsTimestampMs,
)
from parsec.types import BadOutcomeEnum

type EditicsParticipantSessionEventStream = MemoryObjectReceiveStream[EditicsServerEvent]
type EditicsDocumentSessionKey = tuple[OrganizationID, VlobID, VlobID]


# Persist operation consist of having the server asking one of the editor
# participant to overwrite the file in the workspace with the modified document
# from its editor, and synchronizing the workspace to that the change is available
# to everyone.
# For any given document session, at most a single persist operation can be pending
# at any given time.
#
# The persist logic is eventually consistent, relying on the session's monotonic
# timestamps instead of the change indices (which an undo may move backward):
# - The session state only ever moves forward in time:
#   `last_change_or_truncate_timestamp` is bumped whenever a change or an undo
#   mutates the session state, and never goes backward (even when the undo
#   truncates the change history).
# - The persist monitor assigns a persist operation with a fresh `persistTime`
#   (i.e. strictly greater than every change/truncation timestamp before it):
#   the SSE stream being FIFO, the assignee is guaranteed to have received every
#   event predating the assignment, so its export covers at least the session
#   state as of `persistTime` (provided it is caught up, which it sanity-checks
#   using the assignment's `lastChangeTime`).
# - On a successful outcome, the session state as of the assignment's
#   `persistTime` is considered persisted into the workspace file: any change or
#   undo having occurred since then (i.e. with a greater timestamp) keeps the
#   session marked as needing a new persist round, so the workspace file
#   converges to the session state once the changes stop.
@dataclass(slots=True)
class PendingPersist:
    # Monotonic server timestamp identifying the current assignment: this is
    # what the assignee must embed in the `FileContentOrigin::Editics` of
    # the persisted manifest version, and echo in its outcome.
    persist_time: EditicsTimestampMs
    reason: EditicsServerEventParsecAssignPersistReason
    assignee: EditicsParticipantSessionID


# We keep track of how successful a participant was in its previous persist
# operations, this way we can keep assigning successful participants and avoid
# unreliable ones.
class PersistAffinity(IntEnum):
    # The participant has failed (i.e. timeout occurred) in the latest persist operation
    LatestFailure = -3
    # The participant has failed (i.e. timeout occurred) in a previous persist operation
    PreviousFailure = -2
    # The participant was not ready for a previous persist operation
    PreviousNotReady = -1
    # The participant has never done any persist operation
    Unknown = 0
    # The participant has succeeded in a previous persist operation
    PreviousSuccess = 1
    # The participant is the one that did the last persist operation
    LatestSuccess = 2


@dataclass(slots=True)
class ChatMessage:
    timestamp: EditicsTimestampMs
    author_device_id: DeviceID
    author_index: EditicsParticipantIndex
    encrypted_message: tuple[int, bytes]


@dataclass(slots=True)
class StoredChange:
    timestamp: EditicsTimestampMs
    author_device_id: DeviceID
    author_index: EditicsParticipantIndex
    encrypted_change: EditicsEncryptedContent


class EditicsUploadInitialContentBadOutcome(BadOutcomeEnum):
    NOT_ALLOWED = auto()
    PARTICIPANT_DEVICE_MISMATCH = auto()
    ALREADY_UPLOADED = auto()
    # First part is mandatory since it contains the `/Editor.bin`
    NO_PART_PROVIDED = auto()


class EditicsFetchInitialContentBadOutcome(BadOutcomeEnum):
    NOT_UPLOADED = auto()


class EditicsParticipantListenBadOutcome(BadOutcomeEnum):
    PARTICIPANT_DEVICE_MISMATCH = auto()


class EditicsParticipantSendBadOutcome(BadOutcomeEnum):
    # First client event must be `auth`.
    PARTICIPANT_NOT_AUTH = auto()
    # Once `auth` server event is received, the first editor knows he must upload
    # the initial content before anything else.
    INITIAL_CONTENT_MISSING = auto()
    # Subsequent `auth` are reconnection, and a device cannot do impersonation
    # by reconnecting with a participant session ID related to another device!
    PARTICIPANT_DEVICE_MISMATCH = auto()
    # A reconnecting participant cannot change the mode it originally joined with.
    PARTICIPANT_MODE_MISMATCH = auto()
    # The participant session ID mismatches between the transport (i.e. `psid`
    # parameter in the listen/send URL route) and the `reconnect` field in `auth`
    # client event.
    # This is not supposed to happen and indicates a buggy client.
    PARTICIPANT_SESSION_ID_MISMATCH = auto()
    # ParticipantSession has READER role and tries to edit
    READER_MUST_BE_VIEWER = auto()


type EditicsParticipantSendResult = EditicsServerEvent | EditicsParticipantSendBadOutcome | None
