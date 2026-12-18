# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec.components.editics.types import EditicsDocumentSessionKey
from parsec.components.postgresql import AsyncpgConnection
from parsec.components.postgresql.utils import Q

_q_mark_session_no_participants = Q("""
UPDATE editics_session
SET participants_heartbeat = NULL
FROM realm
INNER JOIN organization ON realm.organization = organization._id
WHERE
    editics_session.realm = realm._id
    AND organization.organization_id = $organization_id
    AND realm.realm_id = $realm_id
    AND editics_session.document_id = $document_id
""")


async def editics_mark_no_participants(
    conn: AsyncpgConnection,
    key: EditicsDocumentSessionKey,
) -> None:
    organization_id, realm_id, document_id = key
    await conn.execute(
        *_q_mark_session_no_participants(
            organization_id=organization_id.str,
            realm_id=realm_id,
            document_id=document_id,
        )
    )
