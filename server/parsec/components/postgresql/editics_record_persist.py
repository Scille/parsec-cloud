# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec.components.editics.types import EditicsDocumentSessionKey
from parsec.components.postgresql import AsyncpgConnection
from parsec.components.postgresql.utils import Q
from parsec.editics_protocol import EditicsTimestampMs

_q_update_session_on_persist = Q("""
UPDATE editics_session
SET
    last_persisted_timestamp = $last_persisted_timestamp,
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
""")


async def editics_record_persist(
    conn: AsyncpgConnection,
    key: EditicsDocumentSessionKey,
    last_persisted_timestamp: EditicsTimestampMs,
    first_change_or_truncate_since_persist_timestamp: EditicsTimestampMs | None,
    now_ms: EditicsTimestampMs,
) -> None:
    organization_id, realm_id, document_id = key
    await conn.execute(
        *_q_update_session_on_persist(
            organization_id=organization_id.str,
            realm_id=realm_id,
            document_id=document_id,
            last_persisted_timestamp=last_persisted_timestamp,
            first_change_or_truncate_since_persist_timestamp=(
                first_change_or_truncate_since_persist_timestamp
            ),
            now_ms=now_ms,
        )
    )
