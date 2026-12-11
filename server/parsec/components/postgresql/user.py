# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from typing import override

from parsec._parsec import (
    DateTime,
    DeviceCertificate,
    DeviceID,
    EmailAddress,
    OrganizationID,
    RevokedUserCertificate,
    UserCertificate,
    UserID,
    UserProfile,
    UserUpdateCertificate,
    VerifyKey,
    VlobID,
)
from parsec.ballpark import RequireGreaterTimestamp, TimestampOutOfBallpark
from parsec.components.postgresql import AsyncpgConnection, AsyncpgPool
from parsec.components.postgresql.user_accept_tos import user_accept_tos
from parsec.components.postgresql.user_create_device import user_create_device
from parsec.components.postgresql.user_create_user import user_create_user
from parsec.components.postgresql.user_dump_current_users import user_dump_current_users
from parsec.components.postgresql.user_freeze_user import user_freeze_user
from parsec.components.postgresql.user_get_certificates import user_get_certificates
from parsec.components.postgresql.user_get_user_info import (
    user_get_user_info,
)
from parsec.components.postgresql.user_list_active_users import user_list_active_users
from parsec.components.postgresql.user_list_frozen_users import user_list_frozen_users
from parsec.components.postgresql.user_revoke_user import user_revoke_user
from parsec.components.postgresql.user_update_user import user_update_user
from parsec.components.postgresql.utils import (
    Q,
    no_transaction,
    q_organization_internal_id,
    transaction,
)
from parsec.components.realm import CertificateBasedActionIdempotentOutcome
from parsec.components.user import (
    BaseUserComponent,
    CertificatesBundle,
    CheckDeviceBadOutcome,
    GetProfileForUserUserBadOutcome,
    UserAcceptTosBadOutcome,
    UserCreateDeviceStoreBadOutcome,
    UserCreateDeviceValidateBadOutcome,
    UserCreateUserStoreBadOutcome,
    UserCreateUserValidateBadOutcome,
    UserDump,
    UserFreezeUserBadOutcome,
    UserGetCertificatesAsUserBadOutcome,
    UserInfo,
    UserListActiveUsersBadOutcome,
    UserListFrozenUsersBadOutcome,
    UserRevokeUserStoreBadOutcome,
    UserRevokeUserValidateBadOutcome,
    UserUpdateUserStoreBadOutcome,
    UserUpdateUserValidateBadOutcome,
)
from parsec.webhooks import WebhooksComponent

_q_get_device = Q(
    f"""
SELECT
    user_.user_id,
    device.verify_key
FROM device
INNER JOIN user_ ON device.user_ = user_._id
WHERE
    device.organization = {q_organization_internal_id("$organization_id")}  -- noqa: LT05,LT14
    AND device.device_id = $device_id
"""
)

_q_get_profile_for_user = Q(
    f"""
SELECT
    revoked_on,
    COALESCE(current_profile, initial_profile) AS profile
FROM user_
WHERE
    organization = {q_organization_internal_id("$organization_id")}  -- noqa: LT05,LT14
    AND user_id = $user_id
"""
)


def _make_q_lock_common_topic(for_update: bool = False, for_share=False) -> Q:
    assert for_update ^ for_share
    share_or_update = "SHARE" if for_share else "UPDATE"
    return Q(f"""
SELECT common_topic.last_timestamp
FROM common_topic
INNER JOIN organization ON common_topic.organization = organization._id
WHERE organization.organization_id = $organization_id
FOR {share_or_update}
""")


_q_check_common_topic = _make_q_lock_common_topic(for_share=True)


class PGUserComponent(BaseUserComponent):
    def __init__(self, pool: AsyncpgPool, webhooks: WebhooksComponent) -> None:
        super().__init__(webhooks)
        self.pool = pool

    # TODO: Remove me once `server/parsec/components/postgresql/invite.py` no longer depends on it
    async def _check_common_topic(
        self, conn: AsyncpgConnection, organization_id: OrganizationID
    ) -> DateTime:
        common_timestamp = await conn.fetchval(
            *_q_check_common_topic(organization_id=organization_id.str)
        )
        if common_timestamp is None:
            common_timestamp = DateTime.from_timestamp_micros(0)
        return common_timestamp

    # TODO: Remove me once `server/parsec/components/postgresql/invite.py` no longer depends on it
    async def _check_device(
        self,
        conn: AsyncpgConnection,
        organization_id: OrganizationID,
        device_id: DeviceID,
    ) -> tuple[UserID, UserProfile, DateTime] | CheckDeviceBadOutcome:
        common_timestamp = await self._check_common_topic(conn, organization_id)
        d_row = await conn.fetchrow(
            *_q_get_device(organization_id=organization_id.str, device_id=device_id)
        )
        if not d_row:
            return CheckDeviceBadOutcome.DEVICE_NOT_FOUND
        user_id = UserID.from_hex(d_row["user_id"])
        u_row = await conn.fetchrow(
            *_q_get_profile_for_user(organization_id=organization_id.str, user_id=user_id)
        )
        if not u_row:
            return CheckDeviceBadOutcome.USER_NOT_FOUND
        if u_row["revoked_on"] is not None:
            return CheckDeviceBadOutcome.USER_REVOKED
        return (
            user_id,
            UserProfile.from_str(u_row["profile"]),
            common_timestamp,
        )

    # TODO: Remove me once `server/parsec/components/postgresql/invite.py` no longer depends on it
    async def _get_profile_for_user(
        self,
        conn: AsyncpgConnection,
        organization_id: OrganizationID,
        user_id: UserID,
        check_common_topic: bool = True,
    ) -> UserProfile | GetProfileForUserUserBadOutcome:
        if check_common_topic:
            await self._check_common_topic(conn, organization_id)
        u_row = await conn.fetchrow(
            *_q_get_profile_for_user(organization_id=organization_id.str, user_id=user_id)
        )
        if not u_row:
            return GetProfileForUserUserBadOutcome.USER_NOT_FOUND
        if u_row["revoked_on"] is not None:
            return GetProfileForUserUserBadOutcome.USER_REVOKED
        return UserProfile.from_str(u_row["profile"])

    @override
    @transaction
    async def create_user(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        organization_id: OrganizationID,
        author: DeviceID,
        author_verify_key: VerifyKey,
        user_certificate: bytes,
        redacted_user_certificate: bytes,
        device_certificate: bytes,
        redacted_device_certificate: bytes,
    ) -> (
        tuple[UserCertificate, DeviceCertificate]
        | UserCreateUserValidateBadOutcome
        | UserCreateUserStoreBadOutcome
        | TimestampOutOfBallpark
        | RequireGreaterTimestamp
    ):
        return await user_create_user(
            conn,
            now,
            organization_id,
            author,
            author_verify_key,
            user_certificate,
            redacted_user_certificate,
            device_certificate,
            redacted_device_certificate,
        )

    @override
    @transaction
    async def create_device(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        organization_id: OrganizationID,
        author: DeviceID,
        author_verify_key: VerifyKey,
        device_certificate: bytes,
        redacted_device_certificate: bytes,
    ) -> (
        DeviceCertificate
        | UserCreateDeviceValidateBadOutcome
        | UserCreateDeviceStoreBadOutcome
        | TimestampOutOfBallpark
        | RequireGreaterTimestamp
    ):
        return await user_create_device(
            conn,
            now,
            organization_id,
            author,
            author_verify_key,
            device_certificate,
            redacted_device_certificate,
        )

    @override
    @transaction
    async def update_user(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        organization_id: OrganizationID,
        author: DeviceID,
        author_verify_key: VerifyKey,
        user_update_certificate: bytes,
    ) -> (
        tuple[UserUpdateCertificate, UserProfile]
        | UserUpdateUserValidateBadOutcome
        | UserUpdateUserStoreBadOutcome
        | TimestampOutOfBallpark
        | RequireGreaterTimestamp
    ):
        return await user_update_user(
            conn,
            now,
            organization_id,
            author,
            author_verify_key,
            user_update_certificate,
        )

    # TODO: Remove me once `server/parsec/components/postgresql/invite.py` no longer depends on it
    async def _get_user_info(
        self, conn: AsyncpgConnection, organization_id: OrganizationID, user_id: UserID
    ) -> UserInfo | None:
        return await user_get_user_info(conn, organization_id, user_id)

    @override
    @no_transaction
    async def list_active_users(
        self, conn: AsyncpgConnection, organization_id: OrganizationID
    ) -> list[UserInfo] | UserListActiveUsersBadOutcome:
        return await user_list_active_users(conn, organization_id)

    @override
    @no_transaction
    async def list_frozen_users(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        organization_id: OrganizationID,
        device_id: DeviceID,
    ) -> list[UserID] | UserListFrozenUsersBadOutcome:
        return await user_list_frozen_users(conn, now, organization_id, device_id)

    @override
    @no_transaction
    async def get_certificates(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        organization_id: OrganizationID,
        author: DeviceID,
        common_after: DateTime | None,
        sequester_after: DateTime | None,
        shamir_recovery_after: DateTime | None,
        realm_after: dict[VlobID, DateTime],
    ) -> CertificatesBundle | UserGetCertificatesAsUserBadOutcome:
        return await user_get_certificates(
            conn,
            now,
            organization_id,
            author,
            common_after,
            sequester_after,
            shamir_recovery_after,
            realm_after,
        )

    @override
    @transaction
    async def revoke_user(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        organization_id: OrganizationID,
        author: DeviceID,
        author_verify_key: VerifyKey,
        revoked_user_certificate: bytes,
    ) -> (
        tuple[RevokedUserCertificate, UserProfile]
        | CertificateBasedActionIdempotentOutcome
        | UserRevokeUserValidateBadOutcome
        | UserRevokeUserStoreBadOutcome
        | TimestampOutOfBallpark
        | RequireGreaterTimestamp
    ):
        return await user_revoke_user(
            conn,
            now,
            organization_id,
            author,
            author_verify_key,
            revoked_user_certificate,
        )

    @override
    @transaction
    async def freeze_user(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        organization_id: OrganizationID,
        user_id: UserID | None,
        user_email: EmailAddress | None,
        frozen: bool,
    ) -> UserInfo | UserFreezeUserBadOutcome:
        return await user_freeze_user(conn, now, organization_id, user_id, user_email, frozen)

    @override
    @no_transaction
    async def dump_current_users(
        self, conn: AsyncpgConnection, organization_id: OrganizationID
    ) -> dict[UserID, UserDump]:
        return await user_dump_current_users(conn, organization_id)

    @override
    @transaction
    async def accept_tos(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        organization_id: OrganizationID,
        author: DeviceID,
        tos_updated_on: DateTime,
    ) -> UserAcceptTosBadOutcome | None:
        return await user_accept_tos(
            conn,
            now,
            organization_id,
            author,
            tos_updated_on,
        )
