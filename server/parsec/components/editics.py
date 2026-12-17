# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

import time
from collections.abc import AsyncGenerator, AsyncIterator, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from enum import IntEnum, auto
from uuid import UUID, uuid4

import anyio
from anyio import BrokenResourceError, ClosedResourceError, WouldBlock
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream

from parsec._parsec import (
    DeviceID,
    OrganizationID,
    RealmRole,
    UserID,
    VlobID,
    editics_compute_sharding_index,
)
from parsec.components.auth import EditicsAuthInfo
from parsec.components.events import EventBus
from parsec.config import BackendConfig
from parsec.editics_protocol import (
    AuthChangeRecord,
    EditicsBlock,
    EditicsClientEvent,
    EditicsClientEventAuth,
    EditicsClientEventAuthChangesAck,
    EditicsClientEventClose,
    EditicsClientEventCursor,
    EditicsClientEventGetLock,
    EditicsClientEventGetMessages,
    EditicsClientEventIsSaveLock,
    EditicsClientEventMessage,
    EditicsClientEventParsecPersistOutcome,
    EditicsClientEventParsecRequestPersist,
    EditicsClientEventSaveChanges,
    EditicsClientEventUnLockDocument,
    EditicsClientEventUnSaveLock,
    EditicsEncryptedContent,
    EditicsExcelRecalcIndex,
    EditicsKeyIndex,
    EditicsParticipantEntry,
    EditicsParticipantIdentity,
    EditicsParticipantIndex,
    EditicsParticipantSessionID,
    EditicsRegionLockID,
    EditicsServerEvent,
    EditicsServerEventAuth,
    EditicsServerEventAuthChanges,
    EditicsServerEventConnectState,
    EditicsServerEventCursor,
    EditicsServerEventDisconnectReason,
    EditicsServerEventError,
    EditicsServerEventGetLock,
    EditicsServerEventMessage,
    EditicsServerEventParsecAssignPersist,
    EditicsServerEventParsecAssignPersistReason,
    EditicsServerEventParsecInitialContentUploaded,
    EditicsServerEventParsecPersisted,
    EditicsServerEventReleaseLock,
    EditicsServerEventSaveChanges,
    EditicsServerEventSaveLock,
    EditicsServerEventSavePartChanges,
    EditicsServerEventUnSaveLock,
    EditicsServerEventWaitAuth,
    EditicsTimestampMs,
    LockRecord,
    MessageRecord,
    ReleaseLockRecord,
    SaveChangeRecord,
)
from parsec.events import (
    Event,
    EventOrganizationExpired,
    EventRealmCertificate,
    EventUserRevokedOrFrozen,
)
from parsec.logging import get_logger
from parsec.types import BadOutcomeEnum

logger = get_logger()

PER_PARTICIPANT_MAX_BUFFER_EVENTS = 100
type EditicsParticipantSessionEventStream = MemoryObjectReceiveStream[EditicsServerEvent]

PERSIST_MONITOR_SLEEP_SECONDS: float = 1.0


# Isolate now timestamp generation as it is mocked in the tests.
def _editics_now() -> EditicsTimestampMs:
    return time.time_ns() // 1000000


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


@dataclass(slots=True)
class EditicsDocumentSession:
    """
    In-memory state of a *document session*: the server-side collaborative
    edition of a given document, torn down once all participant sessions
    have left.
    """

    last_now: EditicsTimestampMs = 0

    # When the document session has been started
    created_at: EditicsTimestampMs = field(init=False)  # Initialized in `__post_init__`
    document_session_id: UUID = field(default_factory=uuid4)
    next_participant_index: int = 1  # Monotonic
    participants: dict[EditicsParticipantSessionID, ParticipantSession] = field(
        default_factory=dict
    )
    chat_messages: list[ChatMessage] = field(default_factory=list)
    # Ordered change history, can be truncated from a given index on undo (i.e.
    # `saveChanges` event carrying a `deleteIndex`).
    changes: list[StoredChange] = field(default_factory=list)
    # The initial content uploaded by the first editor of the session:
    # the converted document (bin + medias) encrypted with the workspace key.
    # Format: (<Key index>, <parts ciphertexts>), first part being the document bin.
    encrypted_initial_content: tuple[EditicsKeyIndex, list[bytes]] | None = None

    # Document session has three kind of locks:
    #
    # - Auth lock: the single-editor vs co-editing gate.
    #   The first non-viewer takes it; the second non-viewer to join gets parked
    #   with a `waitAuth` event until the holder sends `unLockDocument{unlock:true}`.
    #   Note a weird behavior (mimicking OnlyOffice server): subsequent editors
    #   connecting don't get parked (i.e. they receive a `auth` event even if lock
    #   is still held). This is okay since the auth release is already supposed to
    #   be under way.
    #
    # - Save lock: A single mutex for who's currently mid-saveChanges.
    #   Taken on `isSaveLock`/`saveChanges`, released on
    #   `endSaveChanges:true`/`unSaveLock`/`unLockDocument{isSave:true}`.
    #   Clients are denied (i.e. `saveLock{lockedBySomebodyElse:true}`) while
    #   another participant holds it or while their `syncChangesIndex` is stale.
    #
    # - Region locks: The cell/paragraph locking. It lock a "block" which shape
    #   depends on the editor (e.g. Word: paragraph/block ID, Excel: range of
    #   cells/columns).
    #   Locking is mostly optimistic (client send edit without prior locking) but
    #   can also be done explicitly by `getLock`.
    #   Release comes from explict events (i.e. `saveChanges{releaseLocks:true}` or
    #  `unLockDocument{releaseLocks:true}`), voluntary close (i.e. `close` client
    #  event), or SSE disconnect.
    #
    # Viewers are never allowed to take locks.
    auth_lock_holder: EditicsParticipantSessionID | None = None
    save_lock_holder: EditicsParticipantSessionID | None = None
    region_locks: dict[EditicsRegionLockID, LockRecord] = field(default_factory=dict)

    # The document session is the single source of truth for the document's content: the
    # `parsec*Persist*` events let the server decide *who* persists the document state into the
    # workspace file, so the editors don't concurrently export redundant (and manifest-conflicting)
    # versions of the document.

    # Timestamp of the last change or history truncation (i.e. undo) handled in the session: the
    # persist logic relies on it to let the changes settle before an auto-save round and to
    # determine what a completed persist round covers.
    last_change_or_truncate_timestamp: EditicsTimestampMs = 0
    # Timestamp of the first change or history truncation not yet covered by a
    # completed persist round (`None`: the workspace file is known to contain
    # the whole session state, the initial content baseline being persisted by
    # definition). This is what drives the auto-save hard limit: the
    # `editics_persist_max_wait` timeout measures the age of the oldest
    # *unpersisted* change, not the time since the last persist, so a lone
    # modification arriving long after the last persist still gets the
    # `editics_persist_min_wait` settling window.
    first_change_or_truncate_since_persist_timestamp: EditicsTimestampMs | None = None
    # We store here the last change/truncate timestamp when a participant
    # requests a persist.
    persist_requested_by_participant_up_to: EditicsTimestampMs | None = None
    # Persist operation currently assigned to an editor participant.
    # At most one persist operation per document session is allowed at any given time.
    pending_persist: PendingPersist | None = None
    # `persistTime` of the last completed persist round.
    # This is initialized the Editics document session creation timestamp (i.e.
    # `created_at`) since the session is not concerned with the prior state of
    # the document.
    # TODO: This should be modified when the changes are persisted in PostgreSQL.
    last_persisted_timestamp: EditicsTimestampMs = field(
        init=False
    )  # Initialized in `__post_init__`

    def monotonic_now(self) -> EditicsTimestampMs:
        """
        Monotonic timestamp as milliseconds since epoch.

        Monotonic is notably needed to detect if a reconnecting participant has
        missed a change.

        Note we cannot just use `self.changes[-1].time` for this since undo may
        remove a change (in which case we could end up with a different change
        having the same timestamp...).
        """
        # In OnlyOffice, change timestamp is in milliseconds but has a granularity up to
        # the second (to "avoid issues with MySQL datetime rounding" according to the code).
        # We don't have this issue here and stay with a millisecond precision (since it
        # makes concurrent changes with the same timestamp much less likely).
        now_ms = _editics_now()
        self.last_now = max(now_ms, self.last_now + 1)
        return self.last_now

    def __post_init__(self):
        self.last_persisted_timestamp = self.created_at = self.monotonic_now()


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


def _block_key(block: EditicsBlock) -> EditicsRegionLockID:
    """
    Key identifying a region lock's block, see `EditicsRegionLockID`.
    """
    return block if isinstance(block, str) else block["guid"]


def _lock_table_snapshot(session: EditicsDocumentSession) -> dict[EditicsRegionLockID, LockRecord]:
    """
    Snapshot of the lock table to embed in a `getLock` server event.

    The event is serialized lazily (when the SSE route yields it), so it must
    not reference the live `session.region_locks` to avoid concurrency issues.
    """

    def _copy_block(block: EditicsBlock) -> EditicsBlock:
        if isinstance(block, str):
            return block
        if "sheetId" in block:  # EditicsExcelBlock
            if "rangeOrObjectId" not in block:
                return {
                    "guid": block["guid"],
                    "sheetId": block["sheetId"],
                    "type": block["type"],
                    "subType": block["subType"],
                }
            range_or_object_id = block["rangeOrObjectId"]
            return {
                "guid": block["guid"],
                "sheetId": block["sheetId"],
                "type": block["type"],
                "subType": block["subType"],
                "rangeOrObjectId": (
                    {
                        "c1": range_or_object_id["c1"],
                        "r1": range_or_object_id["r1"],
                        "c2": range_or_object_id["c2"],
                        "r2": range_or_object_id["r2"],
                    }
                    if isinstance(range_or_object_id, dict)
                    else range_or_object_id
                ),
            }
        elif "val" in block:  # EditicsPresentationValBlock / EditicsPresentationValObjectBlock
            if "objId" in block:
                return {
                    "guid": block["guid"],
                    "type": block["type"],
                    "val": block["val"],
                    "objId": block["objId"],
                }
            return {
                "guid": block["guid"],
                "type": block["type"],
                "val": block["val"],
            }
        elif "slideId" in block:  # EditicsPresentationObjectBlock
            return {
                "guid": block["guid"],
                "type": block["type"],
                "slideId": block["slideId"],
                "objId": block["objId"],
            }
        elif "pageId" in block:  # EditicsPdfObjectBlock
            return {
                "guid": block["guid"],
                "type": block["type"],
                "pageId": block["pageId"],
                "objId": block["objId"],
            }
        else:  # EditicsPdfPageOrDocumentBlock
            return {
                "guid": block["guid"],
                "type": block["type"],
                "objId": block["objId"],
            }

    return {
        k: LockRecord(
            time=v.time,
            holder=v.holder,
            block=_copy_block(v.block),
        )
        for k, v in session.region_locks.items()
    }


# OnlyOffice lock element types (`c_oAscLockTypeElem`): only the range locks
# are subject to the lock recalculation, and the structural column/row locks
# (`c_oAscLockTypeElemSubType`: InsertColumns=2 / InsertRows=4) are the
# geometry-change markers themselves, so they are left as-is.
_LOCK_RECALC_RANGE_TYPE = 1
_LOCK_RECALC_SKIP_SUB_TYPES = (2, 4)  # InsertColumns, InsertRows


def _recalculate_locks(
    session: EditicsDocumentSession,
    saver_identity: EditicsParticipantIdentity,
    index_cols: EditicsExcelRecalcIndex | None,
    index_rows: EditicsExcelRecalcIndex | None,
) -> None:
    """Recalculate the stored locked ranges of the other participants after a
    spreadsheet structural change, per the OnlyOffice server's
    `_recalcLockArray` (see the `saveChanges` handling).

    The recalc records (see `EditicsExcelRecalcIndexElement`) carry the
    inserted/deleted columns and rows per sheet: an insert record at position
    `P` with count `N` shifts the coordinates at or after `P` by `+N`, a
    remove record by `-N` (a coordinate inside the removed range stops at the
    position just before it). The records flagged as save-index markers are
    skipped: they are the markers a client re-emits to acknowledge the
    structural changes it just applied, not new geometry changes.

    Only the range locks are shifted (the structural column/row locks are the
    change markers themselves, and the other editors' blocks are not
    coordinates), and only those held by the other participants (the saver's
    own locks are about to be released, or kept by its client which knows the
    new geometry).
    """
    for axes, changes in ((("c1", "c2"), index_cols), (("r1", "r2"), index_rows)):
        if changes is None:
            continue
        for sheet_id, sheet_changes in changes.items():
            real_changes = [change for change in sheet_changes.elements if not change.is_save_index]
            if not real_changes:
                continue
            for lock in session.region_locks.values():
                block = lock.block
                # Only the spreadsheet editor's blocks carry coordinates, the
                # other editors' blocks are not range locks.
                if (
                    not isinstance(block, dict)
                    or "rangeOrObjectId" not in block
                    or block.get("type") != _LOCK_RECALC_RANGE_TYPE
                    or block.get("subType") in _LOCK_RECALC_SKIP_SUB_TYPES
                    or block.get("sheetId") != sheet_id
                    or lock.holder == saver_identity
                ):
                    continue
                # Non-range locks (e.g. an image or header/footer lock) have no
                # coordinates to shift, even though they are also Excel blocks.
                range_or_object_id = block["rangeOrObjectId"]
                if not isinstance(range_or_object_id, dict):
                    continue
                # Mutating the block in place is safe: `_lock_table_snapshot`
                # deep-clones the lock table when embedding it in a `getLock`
                # event, so queued events never share the live blocks.
                # Note the shift is applied record by record (in list order):
                # each record describes a single geometry change, applied on
                # top of the previous ones.
                for change in real_changes:
                    if change.recalc_type == 1:  # Insert (`RecalcIndexAdd`)
                        for axis in axes:
                            if range_or_object_id[axis] >= change.position:
                                range_or_object_id[axis] += change.count
                    else:  # Delete (`RecalcIndexRemove`)
                        # The deleted range is `[position, position + count - 1]`:
                        # - a coordinate past it shifts left by `count`,
                        # - a coordinate inside it collapses onto `position - 1`
                        #   (matching the OnlyOffice server's `_addRecalcIndex`
                        #   + `getLockMe2` pipeline, which applies `count`
                        #   single-step `-1` shifts while `coord >= position`,
                        #   i.e. `max(position - 1, coord - count)`. Note this
                        #   can yield -1 when the first column/row is deleted),
                        # - a coordinate before it is left untouched.
                        for axis in axes:
                            if range_or_object_id[axis] >= change.position:
                                range_or_object_id[axis] = max(
                                    change.position - 1, range_or_object_id[axis] - change.count
                                )


def _release_participant_locks(
    session: EditicsDocumentSession, participant: ParticipantSession
) -> list[ReleaseLockRecord]:
    """
    Remove all the region locks held by `participant`, as records ready to
    be embedded in a `saveChanges` broadcast or a standalone `releaseLock`
    event.
    """
    released: list[ReleaseLockRecord] = []
    for lock_id, lock in list(session.region_locks.items()):
        if lock.holder == (participant.device_id, participant.index):
            released.append(
                ReleaseLockRecord(
                    block=lock.block,
                    holder=(participant.device_id, participant.index),
                    time=session.monotonic_now(),
                    changes=None,
                )
            )
            del session.region_locks[lock_id]
    return released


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


def _handle_participant_departure(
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
    released_locks = _release_participant_locks(session, participant)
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


class EditicsComponent:
    def __init__(
        self,
        config: BackendConfig,
        event_bus: EventBus,
        persist_monitor_task_group: anyio.abc.TaskGroup,
    ) -> None:
        self._config = config
        self._event_bus = event_bus
        # Task group used to run the persist monitor in the background
        self._persist_monitor_task_group = persist_monitor_task_group
        # Sessions key is (organization ID, realm ID, document ID)
        self._document_sessions: dict[
            tuple[OrganizationID, VlobID, VlobID], EditicsDocumentSession
        ] = {}
        # Editics document sessions are dispatched across the editics server
        # instances using a sharding algorithm:
        # - Each editics server instance must have the same configuration (so all
        #   servers must be updated&restarted whenever the configuration changes).
        # - Servers are ordered in a list, then we run:
        #
        #         server_index = hash(orgID + realmID + docID) % len(servers)
        #
        # Note the URL list must be sorted the same way as the one provided to
        # the clients in `events_listen`'s `OrganizationConfig` event, since both
        # the client and the server run the sharding algorithm on it.
        self._server_sharding_netlocs = tuple(
            netloc.lower()  # Netloc is case-insensitive
            for (_, netloc) in sorted(
                (addr.to_http_url(), addr.netloc) for addr in config.editics_server_addrs
            )
        )
        self._event_bus.connect(self._on_event)
        # Note we don't have a `__del__` to disconnect from the event bus: the lifetime
        # of this component is basically equivalent of the one of the event bus anyway

        self._persist_monitor_task_group.start_soon(self._persist_monitor)

    @classmethod
    @asynccontextmanager
    async def run(
        cls, config: BackendConfig, event_bus: EventBus
    ) -> AsyncGenerator[EditicsComponent]:
        """
        Editics component needs an async context manager since it runs a task (i.e.
        the "persist monitor") in the background dedicated to periodically poll
        each document edition session in order to decide when to trigger a persist
        operation.
        """
        async with anyio.create_task_group() as tg:
            yield cls(config, event_bus, tg)
            tg.cancel()

    async def _persist_monitor(self) -> None:
        # Persist monitor runs forever and poll each session regularly to determine when
        # (and by whom!) should a persist operation be run for any given document session.
        while True:
            now_ms = await self._persist_monitor_sleep()

            for session in self._document_sessions.values():
                # Persist operation is already under way
                if session.pending_persist:
                    if (
                        now_ms - session.pending_persist.persist_time
                    ) < self._config.editics_persist_attempt_timeout:
                        continue
                    else:
                        # Persist operation is too old, consider the assigned participant has failed
                        for participant in session.participants.values():
                            if (
                                participant.participant_session_id
                                == session.pending_persist.assignee
                            ):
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
                    ) > self._config.editics_persist_min_wait
                    max_wait_reached = (
                        now_ms - first_change_ts
                    ) > self._config.editics_persist_max_wait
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

    # Isolate the sleep and now timestamp generation as they are mocked in the tests.
    async def _persist_monitor_sleep(self) -> EditicsTimestampMs:
        await anyio.sleep(PERSIST_MONITOR_SLEEP_SECONDS)
        return _editics_now()

    def _on_event(self, event: Event) -> None:
        match event:
            case EventOrganizationExpired():
                for (organization_id, _, _), session in self._document_sessions.items():
                    if organization_id != event.organization_id:
                        continue
                    for participant in session.participants.values():
                        participant.access_denied_close_sse()

            case EventUserRevokedOrFrozen():
                for (organization_id, _, _), session in self._document_sessions.items():
                    if organization_id != event.organization_id:
                        continue
                    for participant in session.participants.values():
                        if participant.user_id != event.user_id:
                            continue
                        participant.access_denied_close_sse()

            case EventRealmCertificate():
                for (organization_id, realm_id, _), session in self._document_sessions.items():
                    if organization_id != event.organization_id or realm_id != event.realm_id:
                        continue

                    # Special case for archived event since it impacts everyone
                    # in the realm
                    if event.kind == "ARCHIVED":
                        for participant in session.participants.values():
                            participant.access_denied_close_sse()
                        continue

                    for participant in session.participants.values():
                        if participant.user_id != event.user_id:
                            continue
                        # Since the participant realm role is originally checked
                        # during `auth`, we have two possibility here:
                        # - The auth already occurred: we have to check that the new
                        #   realm role is compatible with the view/edit mode being used.
                        # - The auth hasn't occurred yet: this is an unlikely corner case
                        #   since auth is supposed to occur right after SSE is established.
                        #   So we just close the connection as it is the simplest way
                        #   to avoid weird concurrent bug due to a auth coroutine probably
                        #   racing with us right now.
                        if participant.authed is not None:
                            match event.kind:
                                case "UNSHARE":
                                    pass
                                case ("SHARE", new_realm_role):
                                    if participant.authed.view:
                                        if new_realm_role.can_read:
                                            continue
                                    else:  # Editor mode
                                        if new_realm_role.can_read and new_realm_role.can_write:
                                            continue
                                case "OTHER":
                                    continue
                        # ParticipantSession's new role is not longer enough
                        participant.access_denied_close_sse()

            case _:
                pass

    def get_sharding_netloc_for_document(
        self, organization_id: OrganizationID, realm_id: VlobID, document_id: VlobID
    ) -> str | None:
        """
        Return the netloc (e.g. `editics0.parsec.cloud`) of the editics server
        instance hosting this document session.
        `None` if editics is disabled (and hence no server instance hosts it).
        """
        match len(self._server_sharding_netlocs):
            case 0:  # Editics disabled
                return None
            case 1:  # Single editics server: no sharding
                return self._server_sharding_netlocs[0]
            case server_urls_count:  # Multiple editics servers: run the sharding algorithm
                return self._server_sharding_netlocs[
                    editics_compute_sharding_index(
                        server_urls_count, organization_id, realm_id, document_id
                    )
                ]

    def _get_or_create_session(
        self,
        key: tuple[OrganizationID, VlobID, VlobID],
    ) -> EditicsDocumentSession:
        try:
            return self._document_sessions[key]
        except KeyError:
            session = self._document_sessions[key] = EditicsDocumentSession()
            return session

    def _get_or_insert_participant(
        self,
        user_id: UserID,
        device_id: DeviceID,
        participant_session_id: EditicsParticipantSessionID,
        session: EditicsDocumentSession,
    ) -> ParticipantSession | None:
        """
        Return `None` if the participant exists but is related to another device
        (i.e. impersonation attempt ?)
        """
        participant = session.participants.get(participant_session_id)
        if participant is not None:
            if participant.device_id == device_id:
                return participant
            else:
                return None

        participant_index = session.next_participant_index
        session.next_participant_index += 1
        participant = session.participants[participant_session_id] = ParticipantSession(
            user_id=user_id,
            device_id=device_id,
            index=participant_index,
            participant_session_id=participant_session_id,
            created_at=session.monotonic_now(),
        )

        return participant

    async def upload_initial_content(
        self,
        auth_info: EditicsAuthInfo,
        document_id: VlobID,
        participant_session_id: EditicsParticipantSessionID,
        key_index: int,
        parts: AsyncIterator[bytes | memoryview[int]],
    ) -> EditicsUploadInitialContentBadOutcome | None:
        if not auth_info.realm_role.can_write:
            return EditicsUploadInitialContentBadOutcome.NOT_ALLOWED

        session_key = (auth_info.organization_id, auth_info.realm_id, document_id)
        session = self._get_or_create_session(session_key)
        if session.encrypted_initial_content is not None:
            return EditicsUploadInitialContentBadOutcome.ALREADY_UPLOADED

        participant = self._get_or_insert_participant(
            auth_info.user_id,
            auth_info.device_id,
            participant_session_id,
            session,
        )
        if participant is None:
            return EditicsUploadInitialContentBadOutcome.PARTICIPANT_DEVICE_MISMATCH

        # TODO: The stream will be used when we will store the parts in PostgreSQL
        ciphertext = [bytes(part) async for part in parts]
        if not ciphertext:
            return EditicsUploadInitialContentBadOutcome.NO_PART_PROVIDED

        session.encrypted_initial_content = (key_index, ciphertext)
        # Notify only the viewers since the connected editors are either the
        # one that have done the upload, or ones that are trying to do a
        # concurrent upload (and will get the info from `alreadyUploaded: true`
        # in the server response).
        broadcasted_event = EditicsServerEventParsecInitialContentUploaded()
        for other in session.participants.values():
            if (
                other.participant_session_id == participant_session_id
                or other.authed is None
                or not other.authed.view
                or not other.connected
            ):
                continue
            other.send_event(broadcasted_event)

    async def fetch_initial_content(
        self,
        auth_info: EditicsAuthInfo,
        document_id: VlobID,
    ) -> tuple[int, AsyncIterator[bytes]] | EditicsFetchInitialContentBadOutcome:
        session_key = (auth_info.organization_id, auth_info.realm_id, document_id)
        session = self._get_or_create_session(session_key)
        if session.encrypted_initial_content is None:
            return EditicsFetchInitialContentBadOutcome.NOT_UPLOADED

        key_index, parts = session.encrypted_initial_content

        async def _stream_parts() -> AsyncIterator[bytes]:
            for part in parts:
                yield part

        return (key_index, _stream_parts())

    @contextmanager
    def participant_listen(
        self,
        auth_info: EditicsAuthInfo,
        document_id: VlobID,
        participant_session_id: EditicsParticipantSessionID,
    ) -> Generator[EditicsParticipantSessionEventStream | EditicsParticipantListenBadOutcome]:
        session_key = (auth_info.organization_id, auth_info.realm_id, document_id)
        session = self._get_or_create_session(session_key)
        participant = self._get_or_insert_participant(
            auth_info.user_id,
            auth_info.device_id,
            participant_session_id,
            session,
        )
        if participant is None:
            yield EditicsParticipantListenBadOutcome.PARTICIPANT_DEVICE_MISMATCH
            return

        # A participant can only have a single SSE connection, we consider any
        # previous one to be a zombie that we can close.
        if participant.sse_channel_sender is not None:
            participant.sse_channel_sender.close()

        sse_channel_sender, channel_receiver = anyio.create_memory_object_stream[
            EditicsServerEvent
        ](max_buffer_size=PER_PARTICIPANT_MAX_BUFFER_EVENTS)
        participant.sse_channel_sender = sse_channel_sender

        try:
            yield channel_receiver
        finally:
            sse_channel_sender.close()
            # New listen request replaces the previous one, so make sure we are
            # not overwriting the channel of a newer listen!
            if participant.sse_channel_sender is sse_channel_sender:
                participant.sse_channel_sender = None
                # The SSE connection dropped (i.e. the transport-level connection
                # was lost): handle the participant's departure.
                self._handle_participant_disconnected(session, participant)
            # else: this is a zombie connection that has been replaced by a
            # newer listen for the same participant. Its teardown must *not*
            # run the departure handling: the participant is still connected
            # through the newer channel, so releasing its locks and its auth
            # lock here would silently evict a live participant.

    def _handle_participant_disconnected(
        self,
        session: EditicsDocumentSession,
        participant: ParticipantSession,
    ) -> None:
        """
        Handle the participant's SSE connection dropping (i.e. the
        transport-level connection was lost, like a websocket dying without a
        close frame).

        The participant is *not* destroyed: it stays in the session (hidden from
        the participants lists) so the connection can be restored with an `auth`
        client event carrying reconnection info.

        TODO: a timeout should eventually destroy the participants that don't
        come back (it must be long enough to never fire during the tests, which
        replay the records without their original timing).
        """
        # The participant may have already left the session (e.g. it sent a
        # `close` client event before closing its SSE connection).
        if session.participants.get(participant.participant_session_id) is not participant:
            return
        # The participant hasn't send a `close` client event, this is the not-gracious
        # case so we give the client a less reliable affinity considering its connection
        # is likely unstable.
        participant.persist_affinity = PersistAffinity.PreviousNotReady
        _handle_participant_departure(session, participant, notify_lock_release=False)

    async def participant_send(
        self,
        auth_info: EditicsAuthInfo,
        document_id: VlobID,
        participant_session_id: EditicsParticipantSessionID,
        event: EditicsClientEvent,
    ) -> EditicsServerEvent | EditicsParticipantSendBadOutcome | None:
        session_key = (auth_info.organization_id, auth_info.realm_id, document_id)
        session = self._get_or_create_session(session_key)
        participant = self._get_or_insert_participant(
            auth_info.user_id,
            auth_info.device_id,
            participant_session_id,
            session,
        )
        if participant is None:
            # ParticipantSession exists but is related to another device (i.e. impersonation attempt ?)
            return EditicsParticipantSendBadOutcome.PARTICIPANT_DEVICE_MISMATCH

        # Special case for participant creation, achieved by the first `auth`
        if not participant.authed and not isinstance(event, EditicsClientEventAuth):
            return EditicsParticipantSendBadOutcome.PARTICIPANT_NOT_AUTH

        # The first connecting editor must upload the initial content as soon as
        # its `auth` is done.
        if (
            session.encrypted_initial_content is None
            and (participant_authed := participant.authed) is not None
            and not participant_authed.view
            # `auth` while participant is already authenticated is for reconnection
            and not isinstance(
                event,
                (
                    EditicsClientEventAuth,
                    EditicsClientEventClose,
                ),
            )
        ):
            return EditicsParticipantSendBadOutcome.INITIAL_CONTENT_MISSING

        # Viewers are not allowed to send editor-only events...
        if (
            (participant_authed := participant.authed) is not None
            and participant_authed.view
            and isinstance(
                event,
                EditicsClientEventGetLock
                | EditicsClientEventSaveChanges
                | EditicsClientEventIsSaveLock
                | EditicsClientEventUnSaveLock
                | EditicsClientEventUnLockDocument
                | EditicsClientEventParsecRequestPersist
                | EditicsClientEventParsecPersistOutcome,
            )
        ):
            # ...and get their SSE connection kicked out for this!
            disconnect_reason_event = participant.access_denied_close_sse(
                send_disconnect_reason_event=False
            )
            return disconnect_reason_event

        match event:
            case EditicsClientEventAuth():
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
                if participant.authed is not None and event.reconnect is not None:
                    if event.reconnect.participantSessionId != participant_session_id:
                        return EditicsParticipantSendBadOutcome.PARTICIPANT_SESSION_ID_MISMATCH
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
                        lock_table_event = EditicsServerEventGetLock(
                            locks=_lock_table_snapshot(session)
                        )
                        for other in session.participants.values():
                            other_authed = other.authed
                            if (
                                other.participant_session_id != participant.participant_session_id
                                and (other_authed is None or other_authed.view)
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
                    if (
                        other_participant.participant_session_id
                        == participant.participant_session_id
                    ):
                        continue
                    other_participant.send_event(broadcasted_event)

                return rpc_reply

            case EditicsClientEventGetMessages():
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

            case EditicsClientEventMessage():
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
                    if (
                        other_participant.participant_session_id
                        == participant.participant_session_id
                    ):
                        continue
                    other_participant.send_event(broadcasted_event)
                return broadcasted_event

            case EditicsClientEventUnLockDocument():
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
                        del session.changes[event.deleteIndex :]
                        # Ditto the `saveChanges` handling: the truncation
                        # mutated the session state, so the timestamps the
                        # persist logic relies on are bumped.
                        truncation_time = session.monotonic_now()
                        session.last_change_or_truncate_timestamp = truncation_time
                        if session.first_change_or_truncate_since_persist_timestamp is None:
                            session.first_change_or_truncate_since_persist_timestamp = (
                                truncation_time
                            )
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
                save_canceled = (
                    event.isSave and session.save_lock_holder == participant.participant_session_id
                )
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
                    released_locks = _release_participant_locks(session, participant)
                    if released_locks:
                        broadcasted_event = EditicsServerEventReleaseLock(locks=released_locks)
                        for other_participant in session.participants.values():
                            other_participant.send_event(broadcasted_event)
                # Note there is no holder check: the client sends
                # `unLockDocument{unlock:true}` when it switches to co-editing
                # mode (see the auth lock logic in the `auth` handling), which
                # may happen even though nobody holds the auth lock, in which case
                # this is a no-op, like for the OnlyOffice server's fencing-token
                # check. Conversely, the client may send it after the lock was
                # already released (e.g. a save was in progress when it switched
                # to co-editing mode), while participants are still queued waiting
                # for their `auth`.
                if event.unlock:
                    _release_auth_lock(session)
                return reply

            case EditicsClientEventGetLock():
                # Region locks: try to acquire the requested blocks for the
                # requester (the blocks already held, possibly by the requester
                # itself, are left as-is), then reply with the resulting lock
                # table. The other participants are broadcasted the same table
                # so they learn about the new locks.
                for block in event.block:
                    lock_id = _block_key(block)
                    if lock_id not in session.region_locks:
                        session.region_locks[lock_id] = LockRecord(
                            time=session.monotonic_now(),
                            holder=(participant.device_id, participant.index),
                            block=block,
                        )
                reply = EditicsServerEventGetLock(locks=_lock_table_snapshot(session))
                # The OnlyOffice server broadcasts the lock table to the
                # non-viewer connections only (its `getLock` publish excludes
                # the viewers).
                for other_participant in session.participants.values():
                    other_authed = other_participant.authed
                    if (
                        other_participant.participant_session_id
                        == participant.participant_session_id
                        or other_authed is None
                        or other_authed.view
                    ):
                        continue
                    other_participant.send_event(reply)
                return reply

            case EditicsClientEventAuthChangesAck():
                # The newcomer acknowledges the changes backlog (delivered as a
                # single chunk in step 1, so there is nothing to track here).
                return None

            case EditicsClientEventClose():
                # Voluntary leave (unlike `unLockDocument` which keeps the connection
                # alive): the participant is removed from the session and the locks it
                # holds are released.
                #
                # Note the leaving participant's SSE channel is left as-is: the client
                # closes it right after the `close` (and it could not receive events
                # anymore anyway, given broadcasts only target the participants present
                # in the session).

                del session.participants[participant_session_id]
                # No need to update `participant.persist_affinity` here: the whole
                # `participant` object is going to be destroyed anyway

                # Voluntary leave: the region locks are released *with* a
                # `releaseLock` broadcast to the other participants (unlike a
                # disconnect).
                _handle_participant_departure(session, participant, notify_lock_release=True)

                # The session only lives through its participants: destroy it once the
                # last one is gone (a future participant would recreate it from scratch
                # anyway, given a participant always loads the document from the vlob
                # and never from the session).
                if not session.participants:
                    del self._document_sessions[session_key]

                # Fire-and-forget: nothing left to reply to the leaving client.
                return None

            case EditicsClientEventIsSaveLock():
                # Try to take the save lock.
                # Lock is denied as long as the client's `syncChangesIndex` is
                # desynchronized.
                # Notes:
                # - `syncChangesIndex == 0` means the client has just joined
                #   the session and hasn't loaded any changes, and hence is never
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

            case EditicsClientEventSaveChanges():
                # No modification is allowed before an editor has uploaded the
                # initial content.
                # This should occurs though since an editor client is expected
                # to do the upload before actually starting the OnlyOffice editor.
                if session.encrypted_initial_content is None:
                    logger.warning(
                        "Discarding `saveChanges` event: no initial content in the session"
                    )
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
                    logger.warning(
                        "Discarding `saveChanges` event: save lock held by another participant"
                    )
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
                history_truncated = False
                if delete_index is not None:
                    if delete_index < len(session.changes):
                        del session.changes[delete_index:]
                        history_truncated = True
                    elif delete_index > len(session.changes):
                        # Same defensive handling as `unLockDocument`: a
                        # `deleteIndex` equal to the current change count is a
                        # silent no-op (nothing to destroy), only an index ABOVE
                        # it is a client bookkeeping error.
                        logger.warning(
                            f"Client event `saveChanges`'s `deleteIndex={delete_index}` "
                            f"is incompatible with server's session changes count `{len(session.changes)}`"
                        )

                # Store the new changes (one entry per change fragment, i.e.
                # OnlyOffice `puckerIndex += len(encryptedChanges)`)
                start_index = len(session.changes)
                changes_time = session.monotonic_now()
                session.changes.extend(
                    StoredChange(
                        timestamp=changes_time,
                        author_device_id=participant.device_id,
                        author_index=participant.index,
                        encrypted_change=encrypted_change,
                    )
                    for encrypted_change in event.encryptedChanges
                )
                # The save mutated the session state (changes stored and/or history truncated): bump
                # the timestamps the persist logic relies on. Note `changes_time` is drawn after the
                # truncation, so it is strictly greater than any earlier change/truncation timestamp.
                if history_truncated or event.encryptedChanges:
                    session.last_change_or_truncate_timestamp = changes_time
                    if session.first_change_or_truncate_since_persist_timestamp is None:
                        session.first_change_or_truncate_since_persist_timestamp = changes_time
                # Save point for the saver (OnlyOffice semantics: only the first
                # chunk of a non-truncating save establishes a new save point).
                # `None` when no new save point is established (intermediate
                # chunk or truncating save), where OnlyOffice uses `-1`.
                changes_index = (
                    start_index if delete_index is None and event.startSaveChanges else None
                )

                # `releaseLocks` asks to release the region locks held by the
                # saver after the save: the released blocks are carried in the
                # broadcast so the other participants update their lock table.
                released_locks = (
                    _release_participant_locks(session, participant) if event.releaseLocks else []
                )

                # A spreadsheet structural change (columns/rows inserted or
                # deleted) shifts the geometry: like the OnlyOffice server, the
                # stored locked ranges of the OTHER participants are
                # recalculated so they follow the shifted cells.
                # This is a no-op for the saves without structural change info
                # (`_recalculate_locks` skips the `None` axes).
                if event.endSaveChanges:
                    _recalculate_locks(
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
                    if (
                        other_participant.participant_session_id
                        == participant.participant_session_id
                    ):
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

            case EditicsClientEventUnSaveLock():
                # Cancel the in-progress save: release the save lock and reply
                # with the cancellation reply (i.e. all fields `None`, matching
                # the OnlyOffice protocol's `-1` cancel sentinels: a canceled
                # save mutates nothing, so there is no state update to report).
                if session.save_lock_holder == participant.participant_session_id:
                    session.save_lock_holder = None
                return EditicsServerEventUnSaveLock(index=None, time=None, syncChangesIndex=None)

            case EditicsClientEventCursor():
                # Cursor messages are ephemeral (i.e. not part of the session
                # history like chat messages) and are only broadcasted to the
                # other participants.
                broadcasted_event = EditicsServerEventCursor(
                    time=session.monotonic_now(),
                    author=(participant.device_id, participant.index),
                    encryptedCursor=event.encryptedCursor,
                )
                for other_participant in session.participants.values():
                    if (
                        other_participant.participant_session_id
                        == participant.participant_session_id
                    ):
                        continue
                    other_participant.send_event(broadcasted_event)
                return None

            case EditicsClientEventParsecRequestPersist():
                # Do nothing if the document session is already fully persisted, as
                # this is likely due to a concurrent persist operation occurring
                # after the persist request was send.
                if session.first_change_or_truncate_since_persist_timestamp is not None:
                    session.persist_requested_by_participant_up_to = (
                        session.last_change_or_truncate_timestamp
                    )
                # No HTTP reply: the requester learns of the completion through
                # the `parsecPersisted` broadcast (or locally, if it
                # ends up being the assignee).
                return None

            case EditicsClientEventParsecPersistOutcome():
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
                            and session.persist_requested_by_participant_up_to
                            <= pending.persist_time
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
