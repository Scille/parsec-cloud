# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

import time
from dataclasses import dataclass, field
from uuid import UUID, uuid4

import anyio

from parsec.editics_protocol import (
    EditicsParticipantSessionID,
    EditicsRegionLockID,
    EditicsTimestampMs,
    LockRecord,
)

from .durable import DurableDocumentSession
from .participant_session import ParticipantSession
from .types import ChatMessage, PendingPersist, StoredChange


# Isolate now timestamp generation as it is mocked in the tests.
def _editics_now() -> EditicsTimestampMs:
    return time.time_ns() // 1000000


@dataclass(slots=True)
class EditicsDocumentSession:
    """
    In-memory state of a *document session*: the server-side collaborative
    edition of a given document, restored from durable storage when needed.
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
    # Whether the initial content has been uploaded by the first editor of the
    # session (the content parts themselves live in durable storage so they
    # can be streamed without holding the whole document in memory).
    initial_content_uploaded: bool = False
    # Serializes concurrent initial content uploads on this session without
    # blocking other events (such as viewers joining) during large uploads.
    _initial_content_upload_lock: anyio.Lock = field(default_factory=anyio.Lock, repr=False)
    # Last time the session had a connected participant (used by the durable
    # purge monitor to evict abandoned in-memory sessions).
    last_connected_at: EditicsTimestampMs = field(init=False)  # Initialized in `__post_init__`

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
    #   event), or SSE disconnect.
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
    # This is initialized to the Editics document session creation timestamp
    # (i.e. `created_at`) since the session is not concerned with the prior state
    # of the document.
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
        self.last_connected_at = self.created_at

    @classmethod
    def from_durable(
        cls, durable_document_session: DurableDocumentSession
    ) -> EditicsDocumentSession:
        session = cls()
        session.created_at = durable_document_session.created_at
        session.initial_content_uploaded = True
        session.changes = durable_document_session.changes
        session.next_participant_index = (
            max((c.author_index for c in durable_document_session.changes), default=0) + 1
        )
        session.last_change_or_truncate_timestamp = (
            durable_document_session.last_change_or_truncate_timestamp
        )
        session.first_change_or_truncate_since_persist_timestamp = (
            durable_document_session.first_change_or_truncate_since_persist_timestamp
        )
        session.last_persisted_timestamp = durable_document_session.last_persisted_timestamp
        session.last_now = max(
            durable_document_session.created_at,
            durable_document_session.last_change_or_truncate_timestamp,
            durable_document_session.last_persisted_timestamp,
        )
        session.last_connected_at = _editics_now()
        return session
