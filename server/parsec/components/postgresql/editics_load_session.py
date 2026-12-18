# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec._parsec import DeviceID
from parsec.components.editics.durable import DurableDocumentSession
from parsec.components.editics.types import EditicsDocumentSessionKey, StoredChange
from parsec.components.postgresql import AsyncpgConnection
from parsec.components.postgresql.utils import Q
from parsec.editics_protocol import EditicsTimestampMs

_q_load_session = Q("""
UPDATE editics_session
SET participants_heartbeat = $now_ms
FROM realm
INNER JOIN organization ON realm.organization = organization._id
WHERE
    editics_session.realm = realm._id
    AND organization.organization_id = $organization_id
    AND realm.realm_id = $realm_id
    AND editics_session.document_id = $document_id
RETURNING
    editics_session._id,
    editics_session.created_at,
    editics_session.last_change_or_truncate_timestamp,
    editics_session.first_change_or_truncate_since_persist_timestamp,
    editics_session.last_persisted_timestamp
""")

_q_load_session_changes = Q("""
SELECT
    timestamp,
    author_device_id,
    author_index,
    key_index,
    ciphertext
FROM editics_change
WHERE editics_session = $editics_session_internal_id
ORDER BY change_index ASC
""")


async def editics_load_session(
    conn: AsyncpgConnection,
    key: EditicsDocumentSessionKey,
    now_ms: EditicsTimestampMs,
) -> DurableDocumentSession | None:
    organization_id, realm_id, document_id = key
    row = await conn.fetchrow(
        *_q_load_session(
            organization_id=organization_id.str,
            realm_id=realm_id,
            document_id=document_id,
            now_ms=now_ms,
        )
    )
    if row is None:
        return None

    change_rows = await conn.fetch(*_q_load_session_changes(editics_session_internal_id=row["_id"]))
    changes = [
        StoredChange(
            timestamp=change_row["timestamp"],
            author_device_id=DeviceID.from_hex(change_row["author_device_id"]),
            author_index=change_row["author_index"],
            encrypted_change=(change_row["key_index"], change_row["ciphertext"]),
        )
        for change_row in change_rows
    ]
    return DurableDocumentSession(
        created_at=row["created_at"],
        last_change_or_truncate_timestamp=row["last_change_or_truncate_timestamp"],
        first_change_or_truncate_since_persist_timestamp=row[
            "first_change_or_truncate_since_persist_timestamp"
        ],
        last_persisted_timestamp=row["last_persisted_timestamp"],
        changes=changes,
    )
