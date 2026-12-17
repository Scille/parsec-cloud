# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

"""
The editics protocol schemas is defined here, basically:
- Editics protocol is based on the OnlyOffice protocol (typically removing unneeded
  field and adding encryption to sensitive ones).
- The main exposed classes are `EditicsClientEvent` and `EditicsServerEvent`.
- Commands with the `parsec` prefix are new ones specific for our needs (e.g.
  `parsecInitialContentUploaded`).

See [RFC 1030](../../docs/rfcs/1030-collaborative-editics.md).
"""

from __future__ import annotations

from typing import Annotated, Literal, NotRequired, TypedDict
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    NonNegativeInt,
    PositiveInt,
    Strict,
    TypeAdapter,
)

from parsec._parsec import ApiVersion, DeviceID
from parsec.types import Base64BytesField

# Editics protocol API is independent from the RPC API, and hence has its own
# versioning.
#
# Note this schema has as similar backward compatibility policy than RPC API:
# - Server reject unknown event type
# - Client ignore unknown event type
# - Server and client reject event containing an invalid field
# - Server and client ignore unknown field. There is an for the fields that are
#   in practice relayed verbatim from/to the OnlyOffice protocol (as updating
#   OnlyOffice may change them, and silently drop unknown field would load to
#   subtle corruptions...).
#
# The goal here is to keep compatibility as long as a change add a new logic
# instead of modifying an existing one, however deeper changes (e.g. format change
# in the OnlyOffice protocol being relayed verbatim) still requires breaking compat.
#
# Changelog:
# - v1.0 (Parsec 3.12+): initial version
EDITICS_API_VERSION = ApiVersion(version=1, revision=0)


type EditicsParticipantIndex = Annotated[PositiveInt, Strict()]
"""
Equivalent to the `indexUser` in OnlyOffice protocol: 1-based, monotonic per
edition session, assigned by order of join and never re-used.

OnlyOffice client uses this index to generate IDs that are guaranteed to never
clash with other clients: everything (e.g. paragraph, table) created collaboratively
gets an ID like "3_42" (where 3 is the editor's `indexUser`).
"""


# Don't type this as UUID to avoid serialization mixing between `UUID.__str__` and `UUID.hex`
type EditicsParticipantSessionID = Annotated[str, AfterValidator(lambda v: UUID(v).hex)]
"""
Random UUID controlled by the client identifying its *participant session*
(it must be known before the SSE connection is created, and survives transport
disconnections so the connection can be restored).

This is a purely transport-level concept (the equivalent of the socket.io
`sessionId` used by the real OnlyOffice server), the identity of the participants
in the event payloads is carried by `EditicsParticipantIdentity` instead.
"""


type EditicsParticipantIdentity = tuple[DeviceID, EditicsParticipantIndex]
"""
OnlyOffice client builds its own identity as composite ID `<user id><indexUser>`
and compares it against the `user` fields of the locks/changes/cursors/messages
it receives.

So we have to follow a similar pattern here (instead of just using
`EditicsParticipantSessionID` for everything :/ ) by providing device ID + index
that the client combines to rebuild the composite ID.
"""


type EditicsTimestampMs = Annotated[NonNegativeInt, Strict()]
"""
In editics, timestamps use the number of milliseconds since epoch.
"""


type EditicsRegionLockID = str
"""
Key identifying a region lock in the lock table, see `EditicsBlock`.
"""


class EditicsExcelRangeOrObjectID(TypedDict):
    """
    Locked cell range, 0-based and inclusive on both ends.

    This schema relays verbatim data from/to the OnlyOffice protocol, and hence
    doesn't allow unknown field.
    """

    __pydantic_config__ = {"extra": "forbid"}  # pyright: ignore[reportGeneralTypeIssues]  # noqa: RUF012

    c1: int
    r1: int
    c2: int
    r2: int


class EditicsExcelBlock(TypedDict):
    """Spreadsheet editor's block descriptor (keyed by its `guid`).

    The server only interprets `sheetId`/`type`/`subType`/`rangeOrObjectId` to
    recalculate the locked ranges on structural changes.

    `rangeOrObjectId` has no single type in the OnlyOffice protocol: it carries
    a cell range for range locks (`type` 1), but an object/sheet identifier for
    the other lock kinds (e.g. an image/comment id, a lock name such as
    `headerFooterEdit`, or the sheet id). OnlyOffice also uses `-1` and JSON
    `null` as sentinels (e.g. for named ranges and workbook-wide changes), and
    omits the field entirely when it has no identifier to provide (e.g. when
    adding a new named range). Similarly `sheetId` is usually a sheet id string,
    but can be `-1` for named ranges and `null` for workbook-wide locks.

    This schema relays verbatim data from/to the OnlyOffice protocol, and hence
    doesn't allow unknown field.
    """

    __pydantic_config__ = {"extra": "forbid"}  # pyright: ignore[reportGeneralTypeIssues]  # noqa: RUF012

    guid: EditicsRegionLockID
    sheetId: str | int | None
    # 1=range lock, other values are the structural change markers themselves.
    type: int
    subType: int | None
    rangeOrObjectId: NotRequired[EditicsExcelRangeOrObjectID | str | int | None]


class EditicsPresentationObjectBlock(TypedDict):
    """
    Presentation lock on an object (keyed by its `guid`).

    This schema relays verbatim data from/to the OnlyOffice protocol, and hence
    doesn't allow unknown field.
    """

    __pydantic_config__ = {"extra": "forbid"}  # pyright: ignore[reportGeneralTypeIssues]  # noqa: RUF012

    guid: EditicsRegionLockID
    type: int
    slideId: str
    objId: str


class EditicsPresentationValBlock(TypedDict):
    """Presentation lock on a slide or a presentation-wide property.

    OnlyOffice identifies those blocks by a single `val` field (instead of the
    `slideId`/`objId` pair used for object locks).

    This schema relays verbatim data from/to the OnlyOffice protocol, and hence
    doesn't allow unknown field.
    """

    __pydantic_config__ = {"extra": "forbid"}  # pyright: ignore[reportGeneralTypeIssues]  # noqa: RUF012

    guid: EditicsRegionLockID
    type: int
    val: str


class EditicsPresentationValObjectBlock(TypedDict):
    """Presentation lock on the document properties.

    OnlyOffice sends both `val` and `objId` for those blocks.

    This schema relays verbatim data from/to the OnlyOffice protocol, and hence
    doesn't allow unknown field.
    """

    __pydantic_config__ = {"extra": "forbid"}  # pyright: ignore[reportGeneralTypeIssues]  # noqa: RUF012

    guid: EditicsRegionLockID
    type: int
    val: str
    objId: str


type EditicsPresentationBlock = (
    EditicsPresentationObjectBlock | EditicsPresentationValBlock | EditicsPresentationValObjectBlock
)
"""
Presentation editor's block descriptor (keyed by its `guid`).

Depending on what is locked, OnlyOffice uses one of three shapes: an object
identified by `slideId` + `objId`, a slide or presentation-wide property
identified by `val`, or the document properties carrying both `val` and
`objId`.

This schema relays verbatim data from/to the OnlyOffice protocol, and hence
doesn't allow unknown field.
"""


class EditicsPdfObjectBlock(TypedDict):
    """
    PDF editor's lock on an object (keyed by its `guid`).

    This schema relays verbatim data from/to the OnlyOffice protocol, and hence
    doesn't allow unknown field.
    """

    __pydantic_config__ = {"extra": "forbid"}  # pyright: ignore[reportGeneralTypeIssues]  # noqa: RUF012

    guid: EditicsRegionLockID
    type: int
    pageId: str
    objId: str


class EditicsPdfPageOrDocumentBlock(TypedDict):
    """PDF editor's lock on a page (`type` 2) or the whole document (`type` 3).

    Both shapes carry only the locked object's id.

    This schema relays verbatim data from/to the OnlyOffice protocol, and hence
    doesn't allow unknown field.
    """

    __pydantic_config__ = {"extra": "forbid"}  # pyright: ignore[reportGeneralTypeIssues]  # noqa: RUF012

    guid: EditicsRegionLockID
    type: int
    objId: str


type EditicsPdfBlock = EditicsPdfObjectBlock | EditicsPdfPageOrDocumentBlock
"""
PDF editor's block descriptor (keyed by its `guid`).

OnlyOffice uses `pageId` + `objId` for locks on an object (annotations, form
fields, drawings), and only `objId` for locks on a page or the whole document
(e.g. page merge).

This schema relays verbatim data from/to the OnlyOffice protocol, and hence
doesn't allow unknown field.
"""


type EditicsBlock = (
    EditicsRegionLockID | EditicsExcelBlock | EditicsPresentationBlock | EditicsPdfBlock
)
"""
Descriptor of the region to lock, as sent by the client.

Its shape depends on the editor type:
- document editor: the block id itself, i.e. the lock table key,
- spreadsheet editor: `EditicsExcelBlock`,
- presentation editor: `EditicsPresentationBlock`,
- PDF editor: `EditicsPdfBlock`.

For the dict shapes, the lock table key is the block's `guid` (see
`EditicsRegionLockID`). The server stores and re-broadcasts the descriptor
verbatim to the other participants' OnlyOffice editors (it only interprets
some of the excel block fields to recalculate the locked ranges), hence the
dict shapes strictly reject the unknown fields: a field added by a newer
OnlyOffice editor version is loudly rejected instead of being silently
stripped (which would corrupt the descriptor received by the other editors).
"""


type EditicsBase64Ciphertext = Base64BytesField
type EditicsKeyIndex = Annotated[NonNegativeInt, Strict()]
type EditicsEncryptedContent = tuple[EditicsKeyIndex, EditicsBase64Ciphertext]
"""
Format: `(<Workspace key index>, <base64(ciphertext)>)`
"""


class EditicsParticipantEntry(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    indexUser: EditicsParticipantIndex
    deviceId: DeviceID
    view: bool


# --- Spreadsheet structural changes -----------------------------------------


class EditicsExcelRecalcIndexElement(BaseModel):
    """
    One OnlyOffice spreadsheet recalc record (`CRecalcIndexElement` wire shape),
    as carried by the `indexCols`/`indexRows` keys of the OnlyOffice
    `excelAdditionalInfo` blob.

    This schema relays verbatim data from/to the OnlyOffice protocol, and hence
    doesn't allow unknown field.
    """

    # TODO: `serialize_by_alias=True` no longer needed once upgraded to Pydantic v3
    model_config = {"extra": "forbid", "serialize_by_alias": True}

    # 1=insert, 2=remove
    recalc_type: Literal[1, 2] = Field(alias="_recalcType")
    # 0-based index of the first inserted/deleted column (or row).
    position: Annotated[NonNegativeInt, Strict()] = Field(alias="_position")
    # Consecutive positions changed (always 1 in practice, since the OnlyOffice
    # editor expands bigger changes into N adjacent elements).
    count: Annotated[PositiveInt, Strict()] = Field(alias="_count")
    # True for the save-index markers a client re-emits to acknowledge the
    # structural changes it just applied (i.e. coming from other users' changes
    # it hasn't applied yet): not new geometry changes, the server skips them.
    is_save_index: bool = Field(alias="m_bIsSaveIndex")


class EditicsExcelSheetRecalcIndex(BaseModel):
    """
    The recalc records of a single spreadsheet sheet, as carried by the
    `indexCols`/`indexRows` keys of the OnlyOffice `excelAdditionalInfo` blob
    (keyed by the sheet id, see `EditicsExcelRecalcIndex`).

    This schema relays verbatim data from/to the OnlyOffice protocol, and hence
    doesn't allow unknown field.
    """

    # TODO: `serialize_by_alias=True` no longer needed once upgraded to Pydantic v3
    model_config = {"extra": "forbid", "serialize_by_alias": True}

    elements: list[EditicsExcelRecalcIndexElement] = Field(alias="_arrElements")


# Sheet ID (OnlyOffice carries it as a JSON object key, e.g. `"6"`) -> its recalc records.
type EditicsExcelRecalcIndex = dict[str, EditicsExcelSheetRecalcIndex]


# --- Client -> server events -------------------------------------------------


class EditicsClientEventAuthReconnect(BaseModel):
    participantSessionId: EditicsParticipantSessionID
    # Last save (i.e. document modification or undo) timestamp the client knows
    # about. The server rejects reconnection if this is not up to date.
    # Set to `None` if the client has not received any save yet.
    lastOtherSaveTime: EditicsTimestampMs | None


class EditicsClientEventAuth(BaseModel):
    type: Literal["auth"] = "auth"
    # The client already has a participant ID and want to restore its session, or
    # `null` for a fresh join.
    # This is the same value the transport already carries (the participant ID
    # in the listen/send routes URL), but the transport *identifies* the connection
    # while this field is the client's *statement of intent*: the server only
    # restores a participant's session when the client explicitly says so, and
    # echoing the ID lets it validate the client's bookkeeping.
    reconnect: EditicsClientEventAuthReconnect | None
    mode: Literal["view", "edit"]


class EditicsClientEventAuthChangesAck(BaseModel):
    type: Literal["authChangesAck"] = "authChangesAck"


class EditicsClientEventGetMessages(BaseModel):
    type: Literal["getMessages"] = "getMessages"


class EditicsClientEventMessage(BaseModel):
    type: Literal["message"] = "message"
    encryptedMessage: EditicsEncryptedContent


class EditicsClientEventCursor(BaseModel):
    type: Literal["cursor"] = "cursor"
    encryptedCursor: EditicsEncryptedContent


class EditicsClientEventGetLock(BaseModel):
    type: Literal["getLock"] = "getLock"
    block: list[EditicsBlock]


class EditicsClientEventIsSaveLock(BaseModel):
    type: Literal["isSaveLock"] = "isSaveLock"
    # Notes:
    # - `syncChangesIndex == 0` means the client has just joined
    #   the session and hasn't loaded any changes, and hence is never
    #   considered desynchronized.
    # - `syncChangesIndex` may stay the same in case of undo + new changes,
    #   however undo is only used in single-editor mode (in co-editors a
    #   change undoing the previous change is used instead). So there
    #   is no risk of having the server miss desynchronization this way.
    syncChangesIndex: int


class EditicsClientEventSaveChanges(BaseModel):
    type: Literal["saveChanges"] = "saveChanges"
    encryptedChanges: list[EditicsEncryptedContent]
    startSaveChanges: bool
    endSaveChanges: bool
    # Undo support (Only honored when `startSaveChanges=true`):
    # - `None` = no truncate
    # - <int> = absolute index, the server deletes all stored changes with index >= deleteIndex.
    deleteIndex: Annotated[NonNegativeInt, Strict()] | None
    # In OnlyOffice protocol, the `excelAdditionalInfo` (despite its name) is
    # carried by all the editor types.
    # - The spreadsheet editor only sends it when there is something to carry:
    #   the `indexCols`/`indexRows` lock-shift info when columns/rows were
    #   inserted (the receivers use it to recalculate their locked ranges),
    #   and the `CursorInfo` cursor keys only when it has a document position.
    #   So a save can carry lock-shift info without any cursor part, and vice versa.
    # - The word/presentation editors always carry the cursor keys (and never the
    #   lock-shift info), with `CursorInfo` null when the editor is not in
    #   fast co-editing mode or has no document position.
    #
    # So here we split this into three fields:
    # - `excelAdditionalInfoIndex[Cols|Rows]` that contains the spreadsheet-specific infos.
    # - `encryptedCursorAdditionalInfo` that contains the cursor info use by all editors.
    excelAdditionalInfoIndexCols: EditicsExcelRecalcIndex | None
    excelAdditionalInfoIndexRows: EditicsExcelRecalcIndex | None
    encryptedCursorAdditionalInfo: EditicsEncryptedContent | None
    # Release this user's region locks after the save.
    releaseLocks: bool


class EditicsClientEventUnSaveLock(BaseModel):
    type: Literal["unSaveLock"] = "unSaveLock"


class EditicsClientEventUnLockDocument(BaseModel):
    type: Literal["unLockDocument"] = "unLockDocument"
    isSave: bool
    unlock: bool
    deleteIndex: Annotated[NonNegativeInt, Strict()] | None
    releaseLocks: bool


class EditicsClientEventClose(BaseModel):
    type: Literal["close"] = "close"


class EditicsClientEventParsecRequestPersist(BaseModel):
    """
    The end-user explicitly ask for the session's document state to be persisted
    into the workspace file.

    This should lead the server to select an editor participant and send a
    `parsecAssignPersist` event.
    """

    type: Literal["parsecRequestPersist"] = "parsecRequestPersist"


class EditicsClientEventParsecPersistOutcome(BaseModel):
    """
    The assignee reports how it handled a `parsecAssignPersist`:
    - On success, the server broadcasts a `parsecPersisted` to all participants.
    - On `notReady`, the server should select a new editor and send it a
      `parsecAssignPersist` event.

    Any other failure (e.g. the workspace file has been deleted or has become
    confined, the synchronization failed due to role change or bug...) is not
    reported: the assignee is expected to leave the document session instead (by
    sending a `close` client event), and the server re-elects another editor when
    it notices the departure.
    """

    type: Literal["parsecPersistOutcome"] = "parsecPersistOutcome"
    # Echoes the `persistTime` of the assignment being reported on, so the
    # server can match the outcome to the assignment (the late outcome of a
    # re-elected assignee is simply ignored).
    persistTime: EditicsTimestampMs
    # - `success`:  written & synced
    # - `notReady`:  the assignee cannot run the persist (e.g. its document is
    #                still loading), but its session is otherwise fine
    outcome: Literal[
        "success",
        "notReady",
    ]
    # Free-form details for logging only (never displayed to the end users).
    details: str | None = None


EditicsClientEvent = Annotated[
    EditicsClientEventAuth
    | EditicsClientEventAuthChangesAck
    | EditicsClientEventMessage
    | EditicsClientEventGetMessages
    | EditicsClientEventCursor
    | EditicsClientEventGetLock
    | EditicsClientEventIsSaveLock
    | EditicsClientEventSaveChanges
    | EditicsClientEventUnSaveLock
    | EditicsClientEventUnLockDocument
    | EditicsClientEventClose
    | EditicsClientEventParsecRequestPersist
    | EditicsClientEventParsecPersistOutcome,
    Field(discriminator="type"),
]
EditicsClientEventAdapter = TypeAdapter(EditicsClientEvent)


# --- Server -> client events -------------------------------------------------


class LockRecord(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    time: EditicsTimestampMs
    holder: EditicsParticipantIdentity
    # Schema-validated descriptor relayed to the other participants.
    block: EditicsBlock


class MessageRecord(BaseModel):
    model_config = {"arbitrary_types_allowed": True}
    time: EditicsTimestampMs  # Server timestamp
    author: EditicsParticipantIdentity
    encryptedMessage: EditicsEncryptedContent


class EditicsServerEventAuth(BaseModel):
    type: Literal["auth"] = "auth"
    participants: list[EditicsParticipantEntry]
    participantSessionId: EditicsParticipantSessionID
    participantIndexUser: EditicsParticipantIndex
    participantSessionTimeConnect: EditicsTimestampMs
    # When the document edition session has been started
    openedAt: EditicsTimestampMs
    # Region locks currently held, so the newcomer knows which regions are
    # taken (OnlyOffice carries the lock table in its `auth` event).
    locks: list[LockRecord]
    # Chat history, so the newcomer gets the past conversation (the OnlyOffice
    # server carries it in its `auth` event; the client only renders the field
    # when non-empty, like for the `message` event).
    messages: list[MessageRecord]
    # Whether this connection already has an original content uploaded by an
    # editor: `false` means the participant must run x2t locally, (and upload
    # the result if it is an editor).
    initialContentUploaded: bool
    # Equivalent to the `persistTime` value of the last `parsecPersisted` event
    # (as a joining participant has likely missed it).
    lastPersistedTime: EditicsTimestampMs


class EditicsServerEventConnectState(BaseModel):
    type: Literal["connectState"] = "connectState"
    # Monotonic ms timestamp of this participant-set update.
    participantsTimestamp: EditicsTimestampMs
    participants: list[EditicsParticipantEntry]
    # True only in the broadcast announcing a non-viewer newcomer parked behind
    # the auth lock (i.e. that received a `waitAuth` event from the server).
    # The OnlyOffice client only uses this flag for error logging: the actual
    # auth lock release with `unLockDocument{unlock:true}` is triggered based on
    # the `participants` field (i.e. switches from single to multiple editors).
    waitAuth: bool


class EditicsServerEventAuthChanges(BaseModel):
    type: Literal["authChanges"] = "authChanges"
    changes: list[AuthChangeRecord]


class AuthChangeRecord(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    # 1-based and monotonic.
    index: Annotated[PositiveInt, Strict()]
    author: EditicsParticipantIdentity
    # Server timestamp of the change.
    time: EditicsTimestampMs
    encryptedChange: EditicsEncryptedContent


class EditicsServerEventWaitAuth(BaseModel):
    type: Literal["waitAuth"] = "waitAuth"
    authLockedBy: EditicsParticipantEntry


class EditicsServerEventMessage(BaseModel):
    type: Literal["message"] = "message"
    messages: list[MessageRecord]


class EditicsServerEventCursor(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    type: Literal["cursor"] = "cursor"
    # Note the OnlyOffice `eventCursor` carries a list of messages, but it is
    # in practice always a single element, so the editics protocol flattens it to
    # a single cursor movement (as it simplifies both server and client code).
    time: EditicsTimestampMs
    author: EditicsParticipantIdentity
    encryptedCursor: EditicsEncryptedContent


class EditicsServerEventGetLock(BaseModel):
    type: Literal["getLock"] = "getLock"
    locks: dict[str, LockRecord]


class ReleaseLockRecord(BaseModel):
    model_config = {"arbitrary_types_allowed": True}
    block: EditicsBlock  # schema-validated descriptor relayed to participants
    holder: EditicsParticipantIdentity
    time: EditicsTimestampMs
    # Always null here (OnlyOffice shape; present for consistency with
    # `saveChanges`'s `locks` field).
    changes: None


class EditicsServerEventReleaseLock(BaseModel):
    type: Literal["releaseLock"] = "releaseLock"
    locks: list[ReleaseLockRecord]


class EditicsServerEventSaveLock(BaseModel):
    type: Literal["saveLock"] = "saveLock"
    # This field is named `saveLock` in OnlyOffice protocol, but this is confusing:
    # - `false` means the save lock is granted (i.e. we may now send our `saveChanges`)
    # - `true` means it is held by somebody else.
    lockedBySomebodyElse: bool


class SaveChangeRecord(BaseModel):
    model_config = {"arbitrary_types_allowed": True}
    time: EditicsTimestampMs
    encryptedChange: EditicsEncryptedContent


class EditicsServerEventSaveChanges(BaseModel):
    type: Literal["saveChanges"] = "saveChanges"
    author: EditicsParticipantIdentity
    # One record per change fragment across all chunks of this save.
    changes: list[SaveChangeRecord]
    # Timestamp of the session's most recent change or history truncation.
    # Depending on the save operation, this represents either:
    # - Changes: timestamp shared by all fragments in this save.
    # - Truncation: timestamp of the truncation when `deleteIndex` cleared
    #   the history without providing any fragments.
    # Just as `unSaveLock` and `savePartChanges` replies allow the saver to
    # track this timestamp, this value lets receivers continue tracking
    # the session's latest change-or-truncate time.
    time: EditicsTimestampMs
    # New save point after this save
    changesIndex: Annotated[NonNegativeInt, Strict()]
    # Always-advancing total
    syncChangesIndex: Annotated[NonNegativeInt, Strict()]
    # Mirrors the originator's flag
    endSaveChanges: bool
    # Locks released by the originator in this save (only when its
    # `releaseLocks` was true). Same shape as `releaseLock` records.
    locks: list[ReleaseLockRecord]
    # In OnlyOffice protocol, the `excelAdditionalInfo` (despite its name) is
    # carried by all the editor types.
    # - The spreadsheet editor only sends it when there is something to carry:
    #   the `indexCols`/`indexRows` lock-shift info when columns/rows were
    #   inserted (the receivers use it to recalculate their locked ranges),
    #   and the `CursorInfo` cursor keys only when it has a document position.
    #   So a save can carry lock-shift info without any cursor part, and vice versa.
    # - The word/presentation editors always carry the cursor keys (and never the
    #   lock-shift info), with `CursorInfo` null when the editor is not in
    #   fast co-editing mode or has no document position.
    #
    # So here we split this into three fields:
    # - `excelAdditionalInfoIndex[Cols|Rows]` that contains the spreadsheet-specific infos.
    # - `encryptedCursorAdditionalInfo` that contains the cursor info use by all editors.
    excelAdditionalInfoIndexCols: EditicsExcelRecalcIndex | None
    excelAdditionalInfoIndexRows: EditicsExcelRecalcIndex | None
    encryptedCursorAdditionalInfo: EditicsEncryptedContent | None


class EditicsServerEventSavePartChanges(BaseModel):
    type: Literal["savePartChanges"] = "savePartChanges"
    changesIndex: int  # -1 except first non-truncating chunk
    syncChangesIndex: int  # always-advancing total
    # The timestamp of the session's most recent change or history truncation.
    # Depending on the chunk, this includes:
    # - Changes: the modifications included in this chunk.
    # - Truncation: the history truncation, if this is the first chunk of a
    #   truncating save.
    # Just like the `unSaveLock` reply, this allows the saver to track the
    # session's latest modification even mid-save. This is required in case the
    # save gets canceled, because:
    # - The final `unSaveLock` reply (which would normally transmit the new
    #   timestamp) is never sent.
    # - Any undo operation is not canceled, as the server applies it immediately
    #   without delay (undo is optional and only allowed in the first
    #   `saveChange`, where `startSaveChanges=true`).
    time: EditicsTimestampMs


class EditicsServerEventUnSaveLock(BaseModel):
    type: Literal["unSaveLock"] = "unSaveLock"
    # Save point established by the completed save, or None when there is
    # none (i.e. the save was canceled - `unLockDocument{isSave:true}` - or
    # the reply acknowledges an `unLockDocument{deleteIndex}` truncation).
    index: Annotated[NonNegativeInt, Strict()] | None
    # Timestamp of the session's last change or history truncation (hence
    # including the change/truncation of the save this reply completes, and
    # the one of the truncation when this is a truncation acknowledgement):
    # unlike the `saveChanges` broadcast, the reply also lets the saver track
    # when its *own* changes and undo mutate the session.
    # None only for a pure cancellation: a canceled save mutates nothing, so
    # any stored change kept the timestamp echoed when it was stored.
    time: EditicsTimestampMs | None
    # The change count of the current history, or None on cancellation.
    syncChangesIndex: Annotated[NonNegativeInt, Strict()] | None


class EditicsServerEventDisconnectReason(BaseModel):
    """
    The server kicks the participant out and closes its connection.
    """

    type: Literal["disconnectReason"] = "disconnectReason"
    # OnlyOffice protocol codes:
    # - 4004: ACCESS_DENIED_CODE, reason='access deny'
    # - 4001: SHUTDOWN_CODE, reason='server shutdown'
    # - 4002: SESSION_IDLE_CODE, reason='idle session expires'
    # - 4003: SESSION_ABSOLUTE_CODE, reason='absolute session expires'
    # - 4005: JWT_EXPIRED_CODE, reason='token: <reason>'
    # - 4006: JWT_ERROR_CODE, reason='token: <reason>'
    #
    # We currently only use 4004 to reject viewer try to send an editor event.
    code: Literal[4004]
    description: str

    @classmethod
    def access_denied(cls, description: str | None = None) -> EditicsServerEventDisconnectReason:
        return cls(
            code=4004,
            description=description or "access deny",
        )


class EditicsServerEventDrop(BaseModel):
    """
    Inform the client its editing session has been terminated by an external action
    (typically the user's realm role has been revoked).

    Note `drop` and `disconnectReason` look similar but are not interchangeable:
    - `drop` is a command ("you're out, close your side"). The server rely on the client
      to acknowledge this and close the connection itself by sending a `close` event.
    - `disconnectReason` is a notification ("the transport is about to die server-side, here's why").
    """

    type: Literal["drop"] = "drop"
    description: str


class EditicsServerEventWarning(BaseModel):
    """
    Send a warning message to the client to be displayed to the end user.
    """

    type: Literal["warning"] = "warning"
    # e.g. `-200`: FORCED_VIEW_MODE, `-201`: FILE_NOT_ASSEMBLED
    code: int
    message: str


class EditicsServerEventError(BaseModel):
    type: Literal["error"] = "error"
    # e.g. code=4010, description="Restore error. Document modified."
    code: int
    description: str


class EditicsServerEventParsecInitialContentUploaded(BaseModel):
    """
    The session's original content just became available: participants
    that opened the document from their own local x2t conversion must
    reload the document with the session's content.

    Only ever broadcast to the connected viewers (an editor is either the
    uploader, or will get `alreadyUploaded: true` from its own upload
    attempt).

    This editics event has no OnlyOffice counterpart: upon receive, the host-page
    is expected to reload a fresh OnlyOffice editor page.
    """

    type: Literal["parsecInitialContentUploaded"] = "parsecInitialContentUploaded"


type EditicsServerEventParsecAssignPersistReason = Literal[
    # Server's internal auto-save logic
    "autoSave",
    # `parsecRequestPersist` has been issued
    "participantRequest",
]


class EditicsServerEventParsecAssignPersist(BaseModel):
    """
    The server assigns this participant the responsibility of persisting
    the session's document state into the workspace file.

    Only ever pushed on the assignee's SSE stream, never returned as an HTTP
    reply (same invariant as the `auth` event): the SSE stream is FIFO, so the
    assignee is guaranteed to have received every event broadcast before this
    one, and its export therefore covers at least the session state as of
    `persistTime` (i.e. every change and history truncation with a timestamp
    smaller than it), provided it is caught up (see `lastChangeTime`).

    The assignee must reply with a `parsecPersistOutcome` (be it success or
    failure) in a timely manner; the server re-elects another editor if it
    doesn't (the late outcome of a re-elected assignee is then matched through
    `persistTime` and ignored).
    """

    type: Literal["parsecAssignPersist"] = "parsecAssignPersist"
    # Monotonic server timestamp identifying this assignment: it must be
    # embedded as-is in the `FileContentOrigin::Editics` of the manifest
    # version produced by the persist, and echoed in the outcome.
    persistTime: EditicsTimestampMs
    # Timestamp of the session's last change or history truncation at
    # assignment time: lets the assignee sanity-check it is caught up before
    # exporting (a stale export would poison the workspace file, given the
    # editics-originated manifests always win the merge) and bail out instead
    # of persisting a stale document.
    lastChangeTime: EditicsTimestampMs
    reason: EditicsServerEventParsecAssignPersistReason


class EditicsServerEventParsecPersisted(BaseModel):
    """
    Broadcast to all the connected participants (the assignee included): the
    session's document state has been persisted into the workspace file.
    """

    type: Literal["parsecPersisted"] = "parsecPersisted"
    author: EditicsParticipantIdentity
    # Identifies the completed assignment (matches the `persistTime` of the
    # `parsecAssignPersist` it answers): the persisted document covers *at least*
    # the session state as of this timestamp (i.e. every change and history
    # truncation with a timestamp smaller than it).
    #
    # A receiving client may switch its save indicator to "saved" if it has
    # integrated every session event up to this timestamp and has no changes
    # of its own not yet flushed to the session, otherwise it stays "unsaved"
    # (it has live changes not yet in the file).
    #
    # Note the persisted document may cover more than the session state: the
    # assignee's export also embeds its own editor state (including changes
    # not yet flushed to the session). In such case the workspace file is
    # transiently *ahead* of the session, and the server triggers a new persist
    # round once those changes are flushed that ends up in a noop.
    persistTime: EditicsTimestampMs


EditicsServerEvent = Annotated[
    EditicsServerEventAuth
    | EditicsServerEventConnectState
    | EditicsServerEventAuthChanges
    | EditicsServerEventWaitAuth
    | EditicsServerEventMessage
    | EditicsServerEventCursor
    | EditicsServerEventGetLock
    | EditicsServerEventReleaseLock
    | EditicsServerEventSaveLock
    | EditicsServerEventSaveChanges
    | EditicsServerEventSavePartChanges
    | EditicsServerEventUnSaveLock
    | EditicsServerEventDisconnectReason
    | EditicsServerEventDrop
    | EditicsServerEventWarning
    | EditicsServerEventError
    | EditicsServerEventParsecInitialContentUploaded
    | EditicsServerEventParsecAssignPersist
    | EditicsServerEventParsecPersisted,
    Field(discriminator="type"),
]
EditicsServerEventAdapter = TypeAdapter(EditicsServerEvent)
