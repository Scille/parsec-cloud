# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec.components.editics.types import EditicsDocumentSessionKey, StoredChange
from parsec.components.postgresql import AsyncpgConnection
from parsec.components.postgresql.utils import Q
from parsec.editics_protocol import EditicsTimestampMs

_q_update_session_on_changes = Q("""
UPDATE editics_session
SET
    last_change_or_truncate_timestamp = $last_change_or_truncate_timestamp,
    first_change_or_truncate_since_persist_timestamp = $first_change_or_truncate_since_persist_timestamp,
    last_activity_at = $now_ms,
    participants_heartbeat = $now_ms
FROM realm
INNER JOIN organization ON realm.organization = organization._id
WHERE
    editics_session.realm = realm._id
    AND organization.organization_id = $organization_id
    AND realm.realm_id = $realm_id
    AND editics_session.document_id = $document_id
RETURNING editics_session._id
""")

_q_truncate_changes = Q("""
DELETE FROM editics_change
WHERE
    editics_session = $editics_session_internal_id
    AND change_index >= $delete_index
""")

_q_insert_change = Q("""
INSERT INTO editics_change (
    editics_session,
    change_index,
    timestamp,
    author_device_id,
    author_index,
    key_index,
    ciphertext
)
VALUES (
    $editics_session_internal_id,
    $change_index,
    $timestamp,
    $author_device_id,
    $author_index,
    $key_index,
    $ciphertext
)
""")


async def editics_save_changes(
    conn: AsyncpgConnection,
    key: EditicsDocumentSessionKey,
    delete_index: int | None,
    start_index: int,
    new_changes: list[StoredChange],
    last_change_or_truncate_timestamp: EditicsTimestampMs,
    first_change_or_truncate_since_persist_timestamp: EditicsTimestampMs | None,
    now_ms: EditicsTimestampMs,
) -> None:
    organization_id, realm_id, document_id = key
    session_internal_id = await conn.fetchval(
        *_q_update_session_on_changes(
            organization_id=organization_id.str,
            realm_id=realm_id,
            document_id=document_id,
            last_change_or_truncate_timestamp=last_change_or_truncate_timestamp,
            first_change_or_truncate_since_persist_timestamp=(
                first_change_or_truncate_since_persist_timestamp
            ),
            now_ms=now_ms,
        )
    )
    assert session_internal_id is not None

    if delete_index is not None:
        await conn.execute(
            *_q_truncate_changes(
                editics_session_internal_id=session_internal_id,
                delete_index=delete_index,
            )
        )

    if new_changes:
        await conn.executemany(
            _q_insert_change.sql,
            (
                _q_insert_change.arg_only(
                    editics_session_internal_id=session_internal_id,
                    change_index=start_index + idx,
                    timestamp=change.timestamp,
                    author_device_id=change.author_device_id,
                    author_index=change.author_index,
                    key_index=change.encrypted_change[0],
                    ciphertext=change.encrypted_change[1],
                )
                for idx, change in enumerate(new_changes)
            ),
        )
