# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec._parsec import (
    DateTime,
    DeviceID,
    OrganizationID,
    RealmArchivingCertificate,
    RealmArchivingConfiguration,
    RealmRole,
    VerifyKey,
)
from parsec.ballpark import RequireGreaterTimestamp, TimestampOutOfBallpark
from parsec.components.postgresql import AsyncpgConnection
from parsec.components.postgresql.events import send_signal
from parsec.components.postgresql.queries import (
    AuthAndLockCommonOnlyBadOutcome,
    AuthAndLockCommonOnlyData,
    LockRealmWriteRealmBadOutcome,
    LockRealmWriteRealmData,
    auth_and_lock_common_read,
    lock_realm_write,
)
from parsec.components.postgresql.utils import (
    Q,
)
from parsec.components.realm import (
    RealmUpdateArchivingStoreBadOutcome,
    RealmUpdateArchivingValidateBadOutcome,
    realm_update_archiving_validate,
)
from parsec.events import EventRealmCertificate

_q_get_org_realm_minimum_archiving_period_before_deletion = Q("""
SELECT organization.realm_minimum_archiving_period_before_deletion
FROM organization
WHERE organization._id = $organization_internal_id
""")


_q_insert_realm_archiving = Q("""
WITH new_archiving AS (
    INSERT INTO
        realm_archiving (
            realm,
            configuration,
            deletion_date,
            certificate,
            certified_by,
            certified_on
        )
    VALUES (
        $realm_internal_id,
        $configuration,
        $deletion_date,
        $certificate,
        $certified_by,
        $certified_on
    )
),

update_realm AS (
    UPDATE realm
    SET status = $status
    WHERE _id = $realm_internal_id
),

update_realm_topic AS (
    UPDATE realm_topic
    SET last_timestamp = $certified_on
    WHERE
        realm = $realm_internal_id
        -- Sanity check
        AND last_timestamp < $certified_on
    RETURNING TRUE
)

SELECT COALESCE((SELECT * FROM update_realm_topic), FALSE) AS update_realm_topic_ok
""")


async def realm_update_archiving(
    conn: AsyncpgConnection,
    now: DateTime,
    organization_id: OrganizationID,
    author: DeviceID,
    author_verify_key: VerifyKey,
    realm_archiving_certificate: bytes,
) -> (
    RealmArchivingCertificate
    | RealmUpdateArchivingValidateBadOutcome
    | TimestampOutOfBallpark
    | RealmUpdateArchivingStoreBadOutcome
    | RequireGreaterTimestamp
):
    match await auth_and_lock_common_read(conn, now, organization_id, author):
        case AuthAndLockCommonOnlyData() as db_common:
            pass
        case AuthAndLockCommonOnlyBadOutcome.ORGANIZATION_NOT_FOUND:
            return RealmUpdateArchivingStoreBadOutcome.ORGANIZATION_NOT_FOUND
        case AuthAndLockCommonOnlyBadOutcome.ORGANIZATION_EXPIRED:
            return RealmUpdateArchivingStoreBadOutcome.ORGANIZATION_EXPIRED
        case AuthAndLockCommonOnlyBadOutcome.AUTHOR_NOT_FOUND:
            return RealmUpdateArchivingStoreBadOutcome.AUTHOR_NOT_FOUND
        case AuthAndLockCommonOnlyBadOutcome.AUTHOR_REVOKED:
            return RealmUpdateArchivingStoreBadOutcome.AUTHOR_REVOKED

    match realm_update_archiving_validate(
        now=now,
        expected_author=author,
        author_verify_key=author_verify_key,
        realm_archiving_certificate=realm_archiving_certificate,
    ):
        case RealmArchivingCertificate() as certif:
            pass
        case error:
            return error

    match await lock_realm_write(
        conn,
        db_common.organization_internal_id,
        db_common.user_internal_id,
        certif.realm_id,
    ):
        case LockRealmWriteRealmData() as db_realm:
            if db_realm.realm_user_current_role != RealmRole.OWNER:
                return RealmUpdateArchivingStoreBadOutcome.AUTHOR_NOT_ALLOWED
        case LockRealmWriteRealmBadOutcome.REALM_NOT_FOUND:
            return RealmUpdateArchivingStoreBadOutcome.REALM_NOT_FOUND
        case LockRealmWriteRealmBadOutcome.REALM_DELETED:
            return RealmUpdateArchivingStoreBadOutcome.REALM_DELETED
        case LockRealmWriteRealmBadOutcome.USER_NOT_IN_REALM:
            return RealmUpdateArchivingStoreBadOutcome.AUTHOR_NOT_ALLOWED

    row = await conn.fetchrow(
        *_q_get_org_realm_minimum_archiving_period_before_deletion(
            organization_internal_id=db_common.organization_internal_id,
        )
    )
    assert row is not None

    match row["realm_minimum_archiving_period_before_deletion"]:
        case int() as realm_minimum_archiving_period_before_deletion:
            pass
        case _:
            assert False, row

    # Check minimum archiving period for DeletionPlanned configuration
    min_deletion_date = certif.timestamp.add(seconds=realm_minimum_archiving_period_before_deletion)
    if (
        certif.configuration.deletion_date is not None
        and certif.configuration.deletion_date < min_deletion_date
    ):
        return RealmUpdateArchivingStoreBadOutcome.ARCHIVING_PERIOD_TOO_SHORT

    # Ensure we are not breaking causality by adding a newer timestamp.

    last_certificate = max(
        db_common.last_common_certificate_timestamp,
        db_realm.last_realm_certificate_timestamp,
    )
    if last_certificate >= certif.timestamp:
        return RequireGreaterTimestamp(strictly_greater_than=last_certificate)

    # All checks are good, now we do the actual insertion

    if certif.configuration == RealmArchivingConfiguration.AVAILABLE:
        configuration_str = "AVAILABLE"
        deletion_date = None
        status = "AVAILABLE"
        signal_kind = "OTHER"
    elif certif.configuration == RealmArchivingConfiguration.ARCHIVED:
        configuration_str = "ARCHIVED"
        deletion_date = None
        status = "ARCHIVED_OR_DELETION_PLANNED"
        signal_kind = "ARCHIVED"
    else:
        configuration_str = "DELETION_PLANNED"
        deletion_date = certif.configuration.deletion_date
        assert deletion_date is not None
        status = "ARCHIVED_OR_DELETION_PLANNED"
        signal_kind = "ARCHIVED"

    update_realm_topic_ok = await conn.fetchval(
        *_q_insert_realm_archiving(
            realm_internal_id=db_realm.realm_internal_id,
            configuration=configuration_str,
            deletion_date=deletion_date,
            status=status,
            certificate=realm_archiving_certificate,
            certified_by=db_common.device_internal_id,
            certified_on=certif.timestamp,
        )
    )
    match update_realm_topic_ok:
        case True:
            pass
        case unknown:
            assert False, unknown

    await send_signal(
        conn,
        EventRealmCertificate(
            organization_id=organization_id,
            timestamp=certif.timestamp,
            realm_id=certif.realm_id,
            user_id=db_common.user_id,
            kind=signal_kind,
        ),
    )

    return certif
