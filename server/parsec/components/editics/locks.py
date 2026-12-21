# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec.editics_protocol import (
    EditicsBlock,
    EditicsClientEventGetLock,
    EditicsExcelRecalcIndex,
    EditicsParticipantIdentity,
    EditicsRegionLockID,
    EditicsServerEventGetLock,
    LockRecord,
    ReleaseLockRecord,
)

from .document_session import EditicsDocumentSession
from .participant_session import ParticipantSession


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


def recalculate_locks(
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


def release_participant_locks(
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


def handle_get_lock(
    session: EditicsDocumentSession,
    participant: ParticipantSession,
    event: EditicsClientEventGetLock,
) -> EditicsServerEventGetLock:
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
            other_participant.participant_session_id == participant.participant_session_id
            or other_authed is None
            or other_authed.view
        ):
            continue
        other_participant.send_event(reply)
    return reply
