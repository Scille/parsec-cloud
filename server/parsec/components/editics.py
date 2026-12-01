# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import auto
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
    EditicsClientEventParsecRequestWorkspacePersist,
    EditicsClientEventParsecWorkspacePersistOutcome,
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
    EditicsServerEventParsecAssignWorkspacePersist,
    EditicsServerEventParsecAssignWorkspacePersistReason,
    EditicsServerEventParsecInitialContentUploaded,
    EditicsServerEventParsecWorkspacePersisted,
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


@dataclass(slots=True)
class ChatMessage:
    timestamp: EditicsTimestampMs
    author_device_id: DeviceID
    author_index: EditicsParticipantIndex
    encrypted_message: tuple[int, bytes]


# The workspace persist is (re)assigned at most this many times before the
# current round is given up on: a new round is then started by the next
# trigger (a user request, or a participant join/leave), which also caps how
# much a buggy/malicious assignee can make the server churn through the
# established editors.
MAX_WORKSPACE_PERSIST_ASSIGNMENT_ATTEMPTS = 3


@dataclass(slots=True)
class PendingWorkspacePersist:
    """
    The workspace persist currently assigned to an editor, see the
    `parsec*WorkspacePersist*` events.
    """

    # Monotonic server timestamp identifying the current assignment: this is
    # what the assignee must embed in the `FileManifestOrigin::Editics` of
    # the persisted manifest version, and echo in its outcome.
    persist_time: EditicsTimestampMs
    # Session change count at assignment time.
    changes_index: int
    # Why the persist round was started (re-elections keep the original
    # reason): one of the `parsecAssignWorkspacePersist`'s `reason` values.
    reason: EditicsServerEventParsecAssignWorkspacePersistReason
    # How many assignments (including re-elections) this round already used.
    attempts: int
    # The participant session the assignment currently targets.
    assignee: EditicsParticipantSessionID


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

    # The document session is the single source of truth for the document's
    # content: the `parsec*WorkspacePersist*` events let the server decide
    # *who* persists the document state into the workspace file, so the
    # editors don't concurrently export redundant (and manifest-conflicting)
    # versions of the document.

    # Change count of the current history known to be persisted into the
    # workspace file (0 at session creation: the session's initial content
    # comes from the file itself, so the baseline is persisted by definition).
    persisted_changes_index: int = 0
    # Set when an undo truncated the history since the last persist: the
    # persisted document may then contain changes the current session state
    # doesn't have anymore, so a new persist is needed no matter the change
    # counts (which went backward with the truncation).
    history_truncated_since_persist: bool = False
    # The persist currently assigned to an editor, if any: a single persist is
    # ever in-flight, further triggers are subsumed until it settles (see
    # `_start_workspace_persist`).
    pending_workspace_persist: PendingWorkspacePersist | None = None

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
        now_ms = time.time_ns() // 1000000
        self.last_now = max(now_ms, self.last_now + 1)
        return self.last_now

    def __post_init__(self):
        self.created_at = self.monotonic_now()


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
        if "rangeOrObjectId" in block:  # EditicsExcelBlock
            return {
                "guid": block["guid"],
                "sheetId": block["sheetId"],
                "type": block["type"],
                "subType": block["subType"],
                "rangeOrObjectId": {
                    "c1": (rr := block["rangeOrObjectId"])["c1"],
                    "r1": rr["r1"],
                    "c2": rr["c2"],
                    "r2": rr["r2"],
                },
            }
        else:  # EditicsPresentationBlock
            return {
                "guid": block["guid"],
                "type": block["type"],
                "slideId": block["slideId"],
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
                # Mutating the block in place is safe: `_lock_table_snapshot`
                # deep-clones the lock table when embedding it in a `getLock`
                # event, so queued events never share the live blocks.
                # Note the shift is applied record by record (in list order):
                # each record describes a single geometry change, applied on
                # top of the previous ones.
                range_or_object_id = block["rangeOrObjectId"]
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


def _established_editors(session: EditicsDocumentSession) -> list[ParticipantSession]:
    """
    The participants that can be assigned a workspace persist: they have a
    live connection, completed their handshake, and are editors (a viewer
    cannot write the workspace file).
    """
    return [
        participant
        for participant in session.participants.values()
        if (
            participant.connected
            and (authed := participant.authed) is not None
            and not authed.view
            and not authed.parked
        )
    ]


def _session_needs_workspace_persist(session: EditicsDocumentSession) -> bool:
    """
    Whether the session has changes not persisted into the workspace file.

    The change count comparison happens within the current history: an undo
    truncating the history is tracked separately by
    `history_truncated_since_persist` (the counts going backward would
    otherwise make a stale persisted document look clean).
    """
    return (
        session.history_truncated_since_persist
        or len(session.changes) > session.persisted_changes_index
    )


def _elect_workspace_persist_assignee(
    session: EditicsDocumentSession,
    preferred: ParticipantSession | None,
) -> ParticipantSession | None:
    """
    Pick the editor to assign a workspace persist to.

    The `preferred` participant is used if it is an established editor
    (typically the requester, so a user-initiated save resolves as fast as a
    local one), then the author of the last change (the participant most
    likely to hold the freshest document state), then any established editor.
    """
    candidates = _established_editors(session)
    if not candidates:
        return None
    if preferred is not None:
        for candidate in candidates:
            if candidate.participant_session_id == preferred.participant_session_id:
                return candidate
    if session.changes:
        last_change_author_index = session.changes[-1].author_index
        for candidate in candidates:
            if candidate.index == last_change_author_index:
                return candidate
    return candidates[0]


def _assign_workspace_persist(
    session: EditicsDocumentSession,
    assignee: ParticipantSession,
    reason: EditicsServerEventParsecAssignWorkspacePersistReason,
    attempts: int,
) -> None:
    """
    Assign (or re-assign) the workspace persist to `assignee`, and send it the
    `parsecAssignWorkspacePersist` server event.

    Note the assign event is only ever pushed on the assignee's SSE stream:
    the stream is FIFO, so the assignee is guaranteed to have applied every
    event broadcast before it (its export then covers at least the changes
    [1..changesIndex]).
    """
    persist_time = session.monotonic_now()
    changes_index = len(session.changes)
    session.pending_workspace_persist = PendingWorkspacePersist(
        persist_time=persist_time,
        changes_index=changes_index,
        reason=reason,
        attempts=attempts,
        assignee=assignee.participant_session_id,
    )
    assignee.send_event(
        EditicsServerEventParsecAssignWorkspacePersist(
            persistTime=persist_time,
            changesIndex=changes_index,
            reason=reason,
        )
    )


def _start_workspace_persist(
    session: EditicsDocumentSession,
    reason: EditicsServerEventParsecAssignWorkspacePersistReason,
    preferred: ParticipantSession | None = None,
) -> None:
    """
    Start a new workspace persist round: elect an editor and assign it the
    persist.

    A persist is already in-flight: the trigger is subsumed (the upcoming
    `parsecWorkspacePersisted` broadcast covers it).

    The automated triggers (`catchUp`, `participantLeft`, and the future
    `autoSave`) only care about unpersisted changes; a `userRequest` always
    goes through: the requester's save indicator resolves on the completion
    broadcast, and the export is idempotent.

    No established editor can be elected (e.g. only viewers remain): nothing
    to do, the session stays marked as needing a persist and the next trigger
    (typically an editor joining) will start a round.
    """
    if session.pending_workspace_persist is not None:
        return
    if reason != "userRequest" and not _session_needs_workspace_persist(session):
        return
    assignee = _elect_workspace_persist_assignee(session, preferred)
    if assignee is None:
        return
    _assign_workspace_persist(session, assignee, reason, attempts=1)


def _retry_workspace_persist(
    session: EditicsDocumentSession,
    pending: PendingWorkspacePersist,
) -> None:
    """
    Re-elect an editor and assign it the persist of an unfinished round (e.g.
    the previous assignee left the session, or reported a failure another
    editor may recover from).
    """
    if pending.attempts >= MAX_WORKSPACE_PERSIST_ASSIGNMENT_ATTEMPTS:
        logger.warning(
            "Giving up the workspace persist round after %d assignments",
            attempts=pending.attempts,
            reason=pending.reason,
        )
        return
    assignee = _elect_workspace_persist_assignee(session, None)
    if assignee is None:
        # No editor left to assign: the session stays marked as needing a
        # persist, the next trigger (a participant join) will start a round.
        return
    _assign_workspace_persist(session, assignee, pending.reason, attempts=pending.attempts + 1)


def _maybe_start_catch_up_workspace_persist(
    session: EditicsDocumentSession,
    newcomer: ParticipantSession,
) -> None:
    """
    A newly-established editor is the only chance to persist the changes
    left behind by the previous editors (e.g. the last one crashed before
    persisting): assign it the persist right away.

    Only when it is the *only* established editor: an active session's
    changes are persisted through the other triggers, so there is no point
    being chatty on every join.
    """
    if session.pending_workspace_persist is not None:
        return
    established_editors_ids = [
        participant.participant_session_id for participant in _established_editors(session)
    ]
    if established_editors_ids != [newcomer.participant_session_id]:
        return
    if not _session_needs_workspace_persist(session):
        return
    _assign_workspace_persist(session, newcomer, "catchUp", attempts=1)


def _handle_workspace_persist_outcome(
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    event: EditicsClientEventParsecWorkspacePersistOutcome,
) -> None:
    """
    Handle the assignee's report on its `parsecAssignWorkspacePersist`.

    The outcome is untrusted reporting (a lying assignee can at worst leave
    the workspace file stale: the session content itself is untouched): an
    outcome not matching the current assignment (e.g. the late report of a
    re-elected assignee, or one from a participant that was never assigned
    anything) is ignored, and a `success` claiming an out-of-bounds
    `coveredChangesIndex` is clamped.
    """
    pending = session.pending_workspace_persist
    if (
        pending is None
        or pending.persist_time != event.persistTime
        or pending.assignee != participant.participant_session_id
    ):
        logger.info(
            "Ignoring a mismatched workspace persist outcome",
            participant=participant.participant_session_id,
            persist_time=event.persistTime,
            outcome=event.outcome,
        )
        return

    if event.outcome == "success":
        covered_changes_index = event.coveredChangesIndex
        if covered_changes_index is None:
            # Malformed success: treat it as a failure the other editors are
            # unlikely to reproduce, but still give the round another chance.
            logger.warning(
                "The workspace persist outcome is a success without a covered change index",
                participant=participant.participant_session_id,
            )
            session.pending_workspace_persist = None
            _retry_workspace_persist(session, pending)
            return
        covered_changes_index = min(covered_changes_index, len(session.changes))
        session.persisted_changes_index = covered_changes_index
        session.history_truncated_since_persist = False
        session.pending_workspace_persist = None
        broadcasted_event = EditicsServerEventParsecWorkspacePersisted(
            persistTime=pending.persist_time,
            author=(participant.device_id, participant.index),
            coveredChangesIndex=covered_changes_index,
        )
        for other in session.participants.values():
            other.send_event(broadcasted_event)
        return

    # A failure: the session stays marked as needing a persist (the
    # bookkeeping is left untouched), only the assignment is voided.
    session.pending_workspace_persist = None
    match event.outcome:
        # Failures another editor may recover from: retry the round on
        # another editor (bounded, see `MAX_WORKSPACE_PERSIST_ASSIGNMENT_ATTEMPTS`).
        case "desynchronized" | "notReady" | "notAllowed":
            logger.info(
                "The workspace persist assignment failed, re-electing another editor",
                participant=participant.participant_session_id,
                outcome=event.outcome,
                details=event.details,
            )
            _retry_workspace_persist(session, pending)
        # Failures expected to be reproduced by any other editor (the entry
        # is confined, or the persist itself is broken...): no point retrying,
        # the next trigger (a user request, a participant join/leave) will
        # start a round when relevant.
        case "syncFailed" | "confined" | "internalError":
            logger.info(
                "The workspace persist assignment failed",
                participant=participant.participant_session_id,
                outcome=event.outcome,
                details=event.details,
            )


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
            if not other_authed.view:
                _maybe_start_catch_up_workspace_persist(session, other)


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

    # The leaver may be the current workspace persist assignee: void the
    # assignment (any outcome it may still send later is then mismatched
    # through `persistTime`/`assignee` and ignored) and hand the persist to
    # another editor.
    pending_workspace_persist = session.pending_workspace_persist
    if pending_workspace_persist is not None and pending_workspace_persist.assignee == leaver_id:
        session.pending_workspace_persist = None
        _retry_workspace_persist(session, pending_workspace_persist)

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

    # An editor left while the session still has changes not persisted into
    # the workspace file: ensure someone persists them (the leaver cannot
    # anymore). A graceful leave typically follows a persist, so this mostly
    # covers crashes and transport drops. Note `_start_workspace_persist`
    # takes care of the no-op cases (nothing to persist, or a persist already
    # in-flight, e.g. the re-election above).
    if participant.authed is not None and not participant.authed.view:
        _start_workspace_persist(session, "participantLeft")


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
    def __init__(self, config: BackendConfig, event_bus: EventBus) -> None:
        self._config = config
        self._event_bus = event_bus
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
                | EditicsClientEventParsecRequestWorkspacePersist
                | EditicsClientEventParsecWorkspacePersistOutcome,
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
                        # A fresh editor joining as the only established one may
                        # have to catch up the persist of changes left behind by
                        # the previous editors (no-op in the common cases, see
                        # `_maybe_start_catch_up_workspace_persist`).
                        if not participant_view:
                            _maybe_start_catch_up_workspace_persist(session, participant)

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
                        # Ditto the `saveChanges` handling: a truncated history
                        # invalidates the persisted change counts.
                        session.history_truncated_since_persist = True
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
                # lock and acknowledge with the cancellation sentinel values
                # (i.e. `None`, where the OnlyOffice protocol uses `-1`).
                if event.isSave and session.save_lock_holder == participant.participant_session_id:
                    session.save_lock_holder = None
                    reply = EditicsServerEventUnSaveLock(
                        index=None, time=None, syncChangesIndex=None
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
                if delete_index is not None:
                    if delete_index < len(session.changes):
                        del session.changes[delete_index:]
                        # The history was truncated: the persisted document may
                        # contain changes the current session state doesn't have
                        # anymore, so a new persist is needed no matter the
                        # change counts (which went backward with the
                        # truncation, see `_session_needs_workspace_persist`).
                        session.history_truncated_since_persist = True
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
                    # with its new save point.
                    if session.save_lock_holder == participant.participant_session_id:
                        session.save_lock_holder = None
                    return EditicsServerEventUnSaveLock(
                        index=changes_index,
                        time=changes_time,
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
                    )

            case EditicsClientEventUnSaveLock():
                # Cancel the in-progress save: release the save lock and reply
                # with the cancellation sentinel values.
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

            case EditicsClientEventParsecRequestWorkspacePersist():
                # The end-user asked for the document to be persisted into the
                # workspace: start a persist round, preferring the requester as
                # the assignee (so the common case resolves as fast as a local
                # save).
                _start_workspace_persist(session, "userRequest", preferred=participant)
                # No HTTP reply: the requester learns of the completion through
                # the `parsecWorkspacePersisted` broadcast (or locally, if it
                # ends up being the assignee).
                return None

            case EditicsClientEventParsecWorkspacePersistOutcome():
                _handle_workspace_persist_outcome(session, participant, event)
                return None
