# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from collections.abc import AsyncIterator

from parsec.components.editics.types import (
    EditicsDocumentSessionKey,
    EditicsUploadInitialContentBadOutcome,
)
from parsec.components.postgresql import AsyncpgConnection
from parsec.components.postgresql.utils import Q, q_realm_internal_id
from parsec.editics_protocol import EditicsTimestampMs

_q_insert_session = Q(f"""
INSERT INTO editics_session (
    realm,
    document_id,
    created_at,
    initial_content_key_index,
    last_change_or_truncate_timestamp,
    first_change_or_truncate_since_persist_timestamp,
    last_persisted_timestamp,
    last_activity_at,
    participants_heartbeat
)
VALUES (
    {q_realm_internal_id(organization_id="$organization_id", realm_id="$realm_id")},  -- noqa: LT05,LT14
    $document_id,
    $created_at,
    $initial_content_key_index,
    0,
    NULL,
    $last_persisted_timestamp,
    $now_ms,
    $now_ms
)
ON CONFLICT (realm, document_id) DO NOTHING
RETURNING _id
""")

_q_insert_initial_content_part = Q("""
INSERT INTO editics_initial_content_part (
    editics_session,
    part_index,
    content
)
VALUES (
    $editics_session_internal_id,
    $part_index,
    $content
)
""")


async def editics_upload_initial_content(
    conn: AsyncpgConnection,
    key: EditicsDocumentSessionKey,
    created_at: EditicsTimestampMs,
    last_persisted_timestamp: EditicsTimestampMs,
    now_ms: EditicsTimestampMs,
    key_index: int,
    parts: AsyncIterator[bytes | memoryview[int]],
) -> EditicsUploadInitialContentBadOutcome | None:
    organization_id, realm_id, document_id = key
    session_internal_id = await conn.fetchval(
        *_q_insert_session(
            organization_id=organization_id.str,
            realm_id=realm_id,
            document_id=document_id,
            created_at=created_at,
            initial_content_key_index=key_index,
            last_persisted_timestamp=last_persisted_timestamp,
            now_ms=now_ms,
        )
    )
    if session_internal_id is None:
        return EditicsUploadInitialContentBadOutcome.ALREADY_UPLOADED

    part_index = 0
    async for part in parts:
        await conn.execute(
            *_q_insert_initial_content_part(
                editics_session_internal_id=session_internal_id,
                part_index=part_index,
                content=bytes(part),
            )
        )
        del part
        part_index += 1

    if part_index == 0:
        return EditicsUploadInitialContentBadOutcome.NO_PART_PROVIDED

    return None
