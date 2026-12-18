# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import cast

from parsec.components.editics.types import (
    EditicsDocumentSessionKey,
    EditicsFetchInitialContentBadOutcome,
)
from parsec.components.postgresql import AsyncpgConnection, AsyncpgPool
from parsec.components.postgresql.utils import Q

_q_get_initial_content_parts_meta = Q("""
SELECT
    editics_session.initial_content_key_index,
    ARRAY_AGG(
        editics_initial_content_part._id
        ORDER BY editics_initial_content_part.part_index ASC
    ) AS part_ids
FROM editics_session
INNER JOIN realm ON editics_session.realm = realm._id
INNER JOIN organization ON realm.organization = organization._id
INNER JOIN editics_initial_content_part
    ON editics_session._id = editics_initial_content_part.editics_session
WHERE
    organization.organization_id = $organization_id
    AND realm.realm_id = $realm_id
    AND editics_session.document_id = $document_id
GROUP BY editics_session._id
""")

_q_get_initial_content_part_content = Q("""
SELECT content
FROM editics_initial_content_part
WHERE _id = $part_internal_id
""")


async def _get_initial_content_parts_meta(
    conn: AsyncpgConnection,
    key: EditicsDocumentSessionKey,
) -> tuple[int, list[int]] | None:
    organization_id, realm_id, document_id = key
    row = await conn.fetchrow(
        *_q_get_initial_content_parts_meta(
            organization_id=organization_id.str,
            realm_id=realm_id,
            document_id=document_id,
        )
    )
    if row is None:
        return None
    return (row["initial_content_key_index"], row["part_ids"])


async def _get_initial_content_part_content(
    conn: AsyncpgConnection,
    part_internal_id: int,
) -> bytes | None:
    return await conn.fetchval(
        *_q_get_initial_content_part_content(part_internal_id=part_internal_id)
    )


async def editics_fetch_initial_content(
    pool: AsyncpgPool,
    key: EditicsDocumentSessionKey,
) -> tuple[int, AsyncIterator[bytes]] | EditicsFetchInitialContentBadOutcome:
    async with pool.acquire() as conn:
        conn = cast(AsyncpgConnection, conn)
        meta = await _get_initial_content_parts_meta(conn, key)
    if meta is None:
        return EditicsFetchInitialContentBadOutcome.NOT_UPLOADED

    key_index, part_ids = meta

    async def _stream_parts() -> AsyncIterator[bytes]:
        for part_id in part_ids:
            async with pool.acquire() as conn:
                conn = cast(AsyncpgConnection, conn)
                content = await _get_initial_content_part_content(conn, part_id)
            if content is None:
                break
            yield content
            del content

    return (key_index, _stream_parts())
