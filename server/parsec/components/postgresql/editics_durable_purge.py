# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec._parsec import OrganizationID, VlobID
from parsec.components.editics.types import EditicsDocumentSessionKey
from parsec.components.postgresql import AsyncpgConnection
from parsec.components.postgresql.utils import Q
from parsec.editics_protocol import EditicsTimestampMs

_q_refresh_sessions_heartbeat = Q("""
UPDATE editics_session
SET participants_heartbeat = $now_ms
FROM
    UNNEST(
        $organization_ids::VARCHAR[],
        $realm_ids::UUID[],
        $document_ids::UUID[]
    ) AS live (organization_id, realm_id, document_id)
INNER JOIN organization ON live.organization_id = organization.organization_id
INNER JOIN realm ON organization._id = realm.organization AND live.realm_id = realm.realm_id
WHERE
    editics_session.realm = realm._id
    AND editics_session.document_id = live.document_id
""")

_q_durable_purge_sessions = Q("""
WITH deleted AS (
    DELETE FROM editics_session
    WHERE
        (
            participants_heartbeat IS NULL
            OR participants_heartbeat < $heartbeat_cutoff_ms
        )
        AND (
            first_change_or_truncate_since_persist_timestamp IS NULL
            OR last_activity_at < $stalled_cutoff_ms
        )
    RETURNING realm, document_id
)

SELECT
    organization.organization_id,
    realm.realm_id,
    deleted.document_id
FROM deleted
INNER JOIN realm ON deleted.realm = realm._id
INNER JOIN organization ON realm.organization = organization._id
""")


async def editics_durable_purge(
    conn: AsyncpgConnection,
    live_keys: list[EditicsDocumentSessionKey],
    now_ms: EditicsTimestampMs,
    heartbeat_cutoff_ms: EditicsTimestampMs,
    stalled_cutoff_ms: EditicsTimestampMs,
) -> list[EditicsDocumentSessionKey]:
    """Refresh live heartbeats and purge eligible sessions in one transaction."""
    if live_keys:
        await conn.execute(
            *_q_refresh_sessions_heartbeat(
                organization_ids=[k[0].str for k in live_keys],
                realm_ids=[k[1] for k in live_keys],
                document_ids=[k[2] for k in live_keys],
                now_ms=now_ms,
            )
        )

    rows = await conn.fetch(
        *_q_durable_purge_sessions(
            heartbeat_cutoff_ms=heartbeat_cutoff_ms,
            stalled_cutoff_ms=stalled_cutoff_ms,
        )
    )
    return [
        (
            OrganizationID(row["organization_id"]),
            VlobID.from_hex(row["realm_id"]),
            VlobID.from_hex(row["document_id"]),
        )
        for row in rows
    ]
