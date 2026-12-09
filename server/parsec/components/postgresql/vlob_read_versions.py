# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec._parsec import (
    DateTime,
    DeviceID,
    OrganizationID,
    VlobID,
)
from parsec.components.postgresql import AsyncpgConnection
from parsec.components.postgresql.utils import (
    Q,
    q_device,
)
from parsec.components.vlob import (
    VlobReadAsUserBadOutcome,
    VlobReadResult,
)

_q_read_fetch_base_data = Q(
    """
WITH my_organization AS (
    SELECT
        _id,
        (_expired_on IS NOT NULL AND _expired_on <= $now) AS is_expired
    FROM organization
    WHERE
        organization_id = $organization_id
        -- Only consider bootstrapped organizations
        AND root_verify_key IS NOT NULL
    LIMIT 1
),

my_device AS (
    SELECT
        _id,
        user_
    FROM device
    WHERE
        organization = (SELECT my_organization._id FROM my_organization)
        AND device_id = $device_id
    LIMIT 1
),

my_user AS (
    SELECT
        _id,
        (revoked_on IS NOT NULL) AS revoked
    FROM user_
    WHERE _id = (SELECT my_device.user_ FROM my_device)
    LIMIT 1
),

my_realm AS (
    SELECT
        _id,
        status
    FROM realm
    WHERE
        realm_id = $realm_id
        AND organization = (SELECT my_organization._id FROM my_organization)
    LIMIT 1
)

SELECT
    (SELECT _id FROM my_organization) AS organization_internal_id,
    (SELECT is_expired FROM my_organization) AS organization_is_expired,
    (SELECT _id FROM my_device) AS device_internal_id,
    (SELECT revoked FROM my_user) AS user_is_revoked,
    (
        SELECT last_timestamp
        FROM common_topic
        WHERE organization = (SELECT my_organization._id FROM my_organization)
        LIMIT 1
    ) AS last_common_certificate_timestamp,
    (SELECT _id FROM my_realm) AS realm_internal_id,
    (SELECT status FROM my_realm) AS realm_status,
    (
        SELECT last_timestamp
        FROM realm_topic
        WHERE
            realm = (SELECT my_realm._id FROM my_realm)
        LIMIT 1
    ) AS last_realm_certificate_timestamp,
    COALESCE(
        (
            SELECT role IS NOT NULL
            FROM realm_user_role
            WHERE
                user_ = (SELECT my_user._id FROM my_user)
                AND realm = (SELECT my_realm._id FROM my_realm)
            ORDER BY certified_on DESC
            LIMIT 1
        ),
        FALSE
    ) AS user_can_read
"""
)

# Note this request unnest two parallel arrays ($vlob_ids and $versions)
# and join against vlob_atom in a single query.
# Using UNNEST (which turns array into rows) lets PostgreSQL match exact
# (vlob_id, version) pairs using the (realm, vlob_id, version) index
# without returning unwanted cross-product matches.
_q_get_vlobs_at_versions = Q(
    f"""
SELECT
    vlob_atom.vlob_id,
    vlob_atom.key_index,
    vlob_atom.version,
    vlob_atom.created_on,
    vlob_atom.blob,
    {q_device(select="device_id", _id="vlob_atom.author")} AS author  -- noqa: LT14
FROM UNNEST($vlob_ids::UUID[], $versions::INT[]) AS req (vlob_id, version)
INNER JOIN vlob_atom
    ON
        vlob_atom.realm = $realm_internal_id
        AND req.vlob_id = vlob_atom.vlob_id
        AND req.version = vlob_atom.version
"""
)


async def vlob_read_versions(
    conn: AsyncpgConnection,
    now: DateTime,
    organization_id: OrganizationID,
    author: DeviceID,
    realm_id: VlobID,
    items: list[tuple[VlobID, int]],
) -> VlobReadResult | VlobReadAsUserBadOutcome:
    row = await conn.fetchrow(
        *_q_read_fetch_base_data(
            organization_id=organization_id.str,
            device_id=author,
            realm_id=realm_id,
            now=now,
        )
    )
    assert row is not None

    # 1.1) Check organization

    match row["organization_internal_id"]:
        case int():
            pass
        case None:
            return VlobReadAsUserBadOutcome.ORGANIZATION_NOT_FOUND
        case _:
            assert False, row

    match row["organization_is_expired"]:
        case False:
            pass
        case True:
            return VlobReadAsUserBadOutcome.ORGANIZATION_EXPIRED
        case _:
            assert False, row

    # 1.2) Check device & user

    match row["device_internal_id"]:
        case int():
            pass
        case None:
            return VlobReadAsUserBadOutcome.AUTHOR_NOT_FOUND
        case _:
            assert False, row

    match row["user_is_revoked"]:
        case False:
            pass
        case True:
            return VlobReadAsUserBadOutcome.AUTHOR_REVOKED
        case _:
            assert False, row

    # 1.3) Check topics

    match row["last_common_certificate_timestamp"]:
        case DateTime() as last_common_certificate_timestamp:
            pass
        case _:
            assert False, row

    match row["last_realm_certificate_timestamp"]:
        case DateTime() as last_realm_certificate_timestamp:
            pass
        case None:
            return VlobReadAsUserBadOutcome.REALM_NOT_FOUND
        case _:
            assert False, row

    # 1.4) Check realm access
    # (Note since realm topic exists, then the realm also exist !)

    match row["realm_internal_id"]:
        case int() as realm_internal_id:
            pass
        case _:
            assert False, row

    match row["realm_status"]:
        case "AVAILABLE" | "ARCHIVED_OR_DELETION_PLANNED":
            pass
        case "DELETED":
            return VlobReadAsUserBadOutcome.REALM_DELETED
        case _:
            assert False, row

    match row["user_can_read"]:
        case True:
            pass
        case False:
            return VlobReadAsUserBadOutcome.AUTHOR_NOT_ALLOWED
        case _:
            assert False, row

    # 2) Checks are good, we can retrieve the vlobs

    # Filter out invalid versions before performing any request
    valid_items = [(vlob_id, vlob_version) for vlob_id, vlob_version in items if vlob_version >= 1]
    if not valid_items:
        return VlobReadResult(
            items=[],
            needed_common_certificate_timestamp=last_common_certificate_timestamp,
            needed_realm_certificate_timestamp=last_realm_certificate_timestamp,
        )

    vlob_ids, versions = zip(*valid_items)
    rows = await conn.fetch(
        *_q_get_vlobs_at_versions(
            realm_internal_id=realm_internal_id,
            vlob_ids=list(vlob_ids),
            versions=list(versions),
        )
    )

    # Note that vlobs and versions are retrieved in a single SQL request above and sorted here
    # to preserve the (expected) original order in `vlobs`.
    rows_by_key = {(VlobID.from_hex(row["vlob_id"]), row["version"]): row for row in rows}
    output = []
    for vlob_id, vlob_version in valid_items:
        # Duplicate IDs in `items` list (if any) are included in the response
        # as vlob_read_versions always behaved like that
        row = rows_by_key.get((vlob_id, vlob_version))
        # Missing items can be skipped (caller can assume is missing if not included in VlobReadResult items)
        if row is None:
            continue
        output.append(
            (
                vlob_id,
                row["key_index"],
                DeviceID.from_hex(row["author"]),
                row["version"],
                row["created_on"],
                row["blob"],
            )
        )

    return VlobReadResult(
        items=output,
        needed_common_certificate_timestamp=last_common_certificate_timestamp,
        needed_realm_certificate_timestamp=last_realm_certificate_timestamp,
    )
