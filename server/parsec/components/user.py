# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import auto

from parsec._parsec import (
    DateTime,
    DeviceCertificate,
    DeviceID,
    EmailAddress,
    HumanHandle,
    OrganizationID,
    RevokedUserCertificate,
    UserCertificate,
    UserID,
    UserProfile,
    UserUpdateCertificate,
    VerifyKey,
    VlobID,
    authenticated_cmds,
    tos_cmds,
)
from parsec.api import api
from parsec.ballpark import (
    RequireGreaterTimestamp,
    TimestampOutOfBallpark,
    timestamps_in_the_ballpark,
)
from parsec.client_context import AuthenticatedClientContext
from parsec.components.realm import CertificateBasedActionIdempotentOutcome
from parsec.types import BadOutcomeEnum
from parsec.webhooks import WebhooksComponent


@dataclass(slots=True)
class CertificatesBundle:
    common: list[bytes]
    sequester: list[bytes]
    shamir_recovery: list[bytes]
    realm: dict[VlobID, list[bytes]]


@dataclass(slots=True)
class UserDump:
    user_id: UserID
    human_handle: HumanHandle
    created_on: DateTime
    revoked_on: DateTime | None
    # Initial profile + subsequent profile updates, ordered oldest to newest.
    profile_history: list[tuple[DateTime, UserProfile]]
    devices: list[DeviceID]
    frozen: bool

    @property
    def current_profile(self) -> UserProfile:
        return self.profile_history[-1][1]

    @property
    def initial_profile(self) -> UserProfile:
        return self.profile_history[0][1]

    @property
    def subsequent_profile_updates(self) -> Iterable[tuple[DateTime, UserProfile]]:
        yield from self.profile_history[1:]


@dataclass(slots=True)
class UserInfo:
    user_id: UserID
    human_handle: HumanHandle
    frozen: bool


class UserCreateUserValidateBadOutcome(BadOutcomeEnum):
    INVALID_CERTIFICATE = auto()
    TIMESTAMP_MISMATCH = auto()
    USER_ID_MISMATCH = auto()
    INVALID_REDACTED = auto()
    REDACTED_MISMATCH = auto()


def user_create_user_validate(
    now: DateTime,
    expected_author: DeviceID | None,
    author_verify_key: VerifyKey,
    user_certificate: bytes,
    device_certificate: bytes,
    redacted_user_certificate: bytes,
    redacted_device_certificate: bytes,
) -> (
    tuple[UserCertificate, DeviceCertificate]
    | TimestampOutOfBallpark
    | UserCreateUserValidateBadOutcome
):
    try:
        d_data = DeviceCertificate.verify_and_load(
            device_certificate,
            author_verify_key=author_verify_key,
            expected_author=expected_author,
        )
        u_data = UserCertificate.verify_and_load(
            user_certificate,
            author_verify_key=author_verify_key,
            expected_author=expected_author,
        )
        ru_data = UserCertificate.verify_and_load(
            redacted_user_certificate,
            author_verify_key=author_verify_key,
            expected_author=expected_author,
        )
        rd_data = DeviceCertificate.verify_and_load(
            redacted_device_certificate,
            author_verify_key=author_verify_key,
            expected_author=expected_author,
        )

    except ValueError:
        return UserCreateUserValidateBadOutcome.INVALID_CERTIFICATE

    if u_data.timestamp != d_data.timestamp:
        return UserCreateUserValidateBadOutcome.TIMESTAMP_MISMATCH

    match timestamps_in_the_ballpark(u_data.timestamp, now):
        case TimestampOutOfBallpark() as error:
            return error
        case _:
            pass

    if u_data.user_id != d_data.user_id:
        return UserCreateUserValidateBadOutcome.USER_ID_MISMATCH

    if not ru_data.is_redacted:
        return UserCreateUserValidateBadOutcome.INVALID_REDACTED

    if not rd_data.is_redacted:
        return UserCreateUserValidateBadOutcome.INVALID_REDACTED

    if not u_data.redacted_compare(ru_data):
        return UserCreateUserValidateBadOutcome.REDACTED_MISMATCH

    if not d_data.redacted_compare(rd_data):
        return UserCreateUserValidateBadOutcome.REDACTED_MISMATCH

    return u_data, d_data


class UserCreateDeviceValidateBadOutcome(BadOutcomeEnum):
    INVALID_CERTIFICATE = auto()
    USER_ID_MISMATCH = auto()
    INVALID_REDACTED = auto()
    REDACTED_MISMATCH = auto()


def user_create_device_validate(
    now: DateTime,
    expected_author_user_id: UserID,
    expected_author_device_id: DeviceID,
    author_verify_key: VerifyKey,
    device_certificate: bytes,
    redacted_device_certificate: bytes,
) -> DeviceCertificate | TimestampOutOfBallpark | UserCreateDeviceValidateBadOutcome:
    try:
        data = DeviceCertificate.verify_and_load(
            device_certificate,
            author_verify_key=author_verify_key,
            expected_author=expected_author_device_id,
        )

        redacted_data = DeviceCertificate.verify_and_load(
            redacted_device_certificate,
            author_verify_key=author_verify_key,
            expected_author=expected_author_device_id,
        )

    except ValueError:
        return UserCreateDeviceValidateBadOutcome.INVALID_CERTIFICATE

    match timestamps_in_the_ballpark(data.timestamp, now):
        case TimestampOutOfBallpark() as error:
            return error
        case _:
            pass

    if data.user_id != expected_author_user_id:
        return UserCreateDeviceValidateBadOutcome.USER_ID_MISMATCH

    if not redacted_data.is_redacted:
        return UserCreateDeviceValidateBadOutcome.INVALID_REDACTED

    if not data.redacted_compare(redacted_data):
        return UserCreateDeviceValidateBadOutcome.REDACTED_MISMATCH

    return data


class UserRevokeUserValidateBadOutcome(BadOutcomeEnum):
    INVALID_CERTIFICATE = auto()
    INVALID_USER_PROFILE = auto()
    CANNOT_SELF_REVOKE = auto()


def user_revoke_user_validate(
    now: DateTime,
    expected_author_user_id: UserID,
    expected_author_device_id: DeviceID,
    author_verify_key: VerifyKey,
    revoked_user_certificate: bytes,
) -> RevokedUserCertificate | TimestampOutOfBallpark | UserRevokeUserValidateBadOutcome:
    try:
        data = RevokedUserCertificate.verify_and_load(
            signed=revoked_user_certificate,
            author_verify_key=author_verify_key,
            expected_author=expected_author_device_id,
        )

    except ValueError:
        return UserRevokeUserValidateBadOutcome.INVALID_CERTIFICATE

    match timestamps_in_the_ballpark(data.timestamp, now):
        case TimestampOutOfBallpark() as error:
            return error
        case _:
            pass

    if expected_author_user_id == data.user_id:
        return UserRevokeUserValidateBadOutcome.CANNOT_SELF_REVOKE

    return data


class UserUpdateUserValidateBadOutcome(BadOutcomeEnum):
    INVALID_CERTIFICATE = auto()
    INVALID_USER_PROFILE = auto()
    CANNOT_SELF_REVOKE = auto()


def user_update_user_validate(
    now: DateTime,
    expected_author_user_id: UserID,
    expected_author_device_id: DeviceID,
    author_verify_key: VerifyKey,
    user_update_certificate: bytes,
) -> UserUpdateCertificate | TimestampOutOfBallpark | UserUpdateUserValidateBadOutcome:
    try:
        data = UserUpdateCertificate.verify_and_load(
            signed=user_update_certificate,
            author_verify_key=author_verify_key,
            expected_author=expected_author_device_id,
        )

    except ValueError:
        return UserUpdateUserValidateBadOutcome.INVALID_CERTIFICATE

    match timestamps_in_the_ballpark(data.timestamp, now):
        case TimestampOutOfBallpark() as error:
            return error
        case _:
            pass

    if expected_author_user_id == data.user_id:
        return UserUpdateUserValidateBadOutcome.CANNOT_SELF_REVOKE

    return data


class UserCreateUserStoreBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    ORGANIZATION_EXPIRED = auto()
    AUTHOR_NOT_FOUND = auto()
    AUTHOR_REVOKED = auto()
    AUTHOR_NOT_ALLOWED = auto()
    ACTIVE_USERS_LIMIT_REACHED = auto()
    USER_ALREADY_EXISTS = auto()
    HUMAN_HANDLE_ALREADY_TAKEN = auto()


class UserCreateDeviceStoreBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    ORGANIZATION_EXPIRED = auto()
    AUTHOR_NOT_FOUND = auto()
    AUTHOR_REVOKED = auto()
    DEVICE_ALREADY_EXISTS = auto()


class UserRevokeUserStoreBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    ORGANIZATION_EXPIRED = auto()
    AUTHOR_NOT_FOUND = auto()
    AUTHOR_REVOKED = auto()
    AUTHOR_NOT_ALLOWED = auto()
    USER_NOT_FOUND = auto()


class UserUpdateUserStoreBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    ORGANIZATION_EXPIRED = auto()
    AUTHOR_NOT_FOUND = auto()
    AUTHOR_REVOKED = auto()
    AUTHOR_NOT_ALLOWED = auto()
    USER_NOT_FOUND = auto()
    USER_REVOKED = auto()
    USER_NO_CHANGES = auto()


class UserGetCertificatesAsUserBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    ORGANIZATION_EXPIRED = auto()
    AUTHOR_NOT_FOUND = auto()
    AUTHOR_REVOKED = auto()


class UserGetActiveDeviceVerifyKeyBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    ORGANIZATION_EXPIRED = auto()
    DEVICE_NOT_FOUND = auto()
    USER_REVOKED = auto()


class CheckDeviceBadOutcome(BadOutcomeEnum):
    USER_REVOKED = auto()
    USER_NOT_FOUND = auto()
    DEVICE_NOT_FOUND = auto()


class GetProfileForUserUserBadOutcome(BadOutcomeEnum):
    USER_REVOKED = auto()
    USER_NOT_FOUND = auto()


class CheckUserForAuthenticationBadOutcome(BadOutcomeEnum):
    USER_REVOKED = auto()
    USER_NOT_FOUND = auto()
    DEVICE_NOT_FOUND = auto()
    USER_FROZEN = auto()


class UserListActiveUsersBadOutcome(BadOutcomeEnum):
    # Note we don't care the organization is expired here, this is because this
    # command is used by the administration.
    ORGANIZATION_NOT_FOUND = auto()


class UserFreezeUserBadOutcome(BadOutcomeEnum):
    # Note we don't care the organization is expired here, this is because this
    # command is used by the administration.
    ORGANIZATION_NOT_FOUND = auto()
    USER_NOT_FOUND = auto()
    USER_REVOKED = auto()
    BOTH_USER_ID_AND_EMAIL = auto()
    NO_USER_ID_NOR_EMAIL = auto()


class UserAcceptTosBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    ORGANIZATION_EXPIRED = auto()
    AUTHOR_NOT_FOUND = auto()
    AUTHOR_REVOKED = auto()
    NO_TOS = auto()
    TOS_MISMATCH = auto()


class UserListFrozenUsersBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    AUTHOR_NOT_ALLOWED = auto()
    AUTHOR_NOT_FOUND = auto()
    ORGANIZATION_EXPIRED = auto()
    AUTHOR_REVOKED = auto()


class BaseUserComponent:
    def __init__(self, webhooks: WebhooksComponent) -> None:
        self.webhooks = webhooks

    #
    # Public methods
    #

    async def create_user(
        self,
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
        raise NotImplementedError

    async def create_device(
        self,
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
        raise NotImplementedError

    async def revoke_user(
        self,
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
        raise NotImplementedError

    async def update_user(
        self,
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
        raise NotImplementedError

    async def get_certificates(
        self,
        now: DateTime,
        organization_id: OrganizationID,
        author: DeviceID,
        common_after: DateTime | None,
        sequester_after: DateTime | None,
        shamir_recovery_after: DateTime | None,
        realm_after: dict[VlobID, DateTime],
    ) -> CertificatesBundle | UserGetCertificatesAsUserBadOutcome:
        raise NotImplementedError

    async def get_active_device_verify_key(
        self, now: DateTime, organization_id: OrganizationID, device_id: DeviceID
    ) -> VerifyKey | UserGetActiveDeviceVerifyKeyBadOutcome:
        raise NotImplementedError

    async def dump_current_users(self, organization_id: OrganizationID) -> dict[UserID, UserDump]:
        raise NotImplementedError

    async def list_active_users(
        self, organization_id: OrganizationID
    ) -> list[UserInfo] | UserListActiveUsersBadOutcome:
        raise NotImplementedError

    async def freeze_user(
        self,
        now: DateTime,
        organization_id: OrganizationID,
        user_id: UserID | None,
        user_email: EmailAddress | None,
        frozen: bool,
    ) -> UserInfo | UserFreezeUserBadOutcome:
        raise NotImplementedError

    async def accept_tos(
        self,
        now: DateTime,
        organization_id: OrganizationID,
        author: DeviceID,
        tos_updated_on: DateTime,
    ) -> UserAcceptTosBadOutcome | None:
        raise NotImplementedError

    async def list_frozen_users(
        self, now: DateTime, organization_id: OrganizationID, device_id: DeviceID
    ) -> list[UserID] | UserListFrozenUsersBadOutcome:
        raise NotImplementedError

    #
    # API commands
    #

    @api
    async def api_certificate_get(
        self,
        client_ctx: AuthenticatedClientContext,
        req: authenticated_cmds.latest.certificate_get.Req,
    ) -> authenticated_cmds.latest.certificate_get.Rep:
        outcome = await self.get_certificates(
            now=DateTime.now(),
            organization_id=client_ctx.organization_id,
            author=client_ctx.device_id,
            common_after=req.common_after,
            sequester_after=req.sequester_after,
            shamir_recovery_after=req.shamir_recovery_after,
            realm_after=req.realm_after,
        )
        match outcome:
            case CertificatesBundle() as certificates:
                return authenticated_cmds.latest.certificate_get.RepOk(
                    common_certificates=certificates.common,
                    sequester_certificates=certificates.sequester,
                    shamir_recovery_certificates=certificates.shamir_recovery,
                    realm_certificates=certificates.realm,
                )
            case UserGetCertificatesAsUserBadOutcome.ORGANIZATION_NOT_FOUND:
                client_ctx.organization_not_found_abort()
            case UserGetCertificatesAsUserBadOutcome.ORGANIZATION_EXPIRED:
                client_ctx.organization_expired_abort()
            case UserGetCertificatesAsUserBadOutcome.AUTHOR_NOT_FOUND:
                client_ctx.author_not_found_abort()
            case UserGetCertificatesAsUserBadOutcome.AUTHOR_REVOKED:
                client_ctx.author_revoked_abort()

    @api
    async def api_user_create(
        self, client_ctx: AuthenticatedClientContext, req: authenticated_cmds.latest.user_create.Req
    ) -> authenticated_cmds.latest.user_create.Rep:
        now = DateTime.now()
        outcome = await self.create_user(
            now=now,
            organization_id=client_ctx.organization_id,
            author=client_ctx.device_id,
            author_verify_key=client_ctx.device_verify_key,
            user_certificate=req.user_certificate,
            redacted_user_certificate=req.redacted_user_certificate,
            device_certificate=req.device_certificate,
            redacted_device_certificate=req.redacted_device_certificate,
        )
        match outcome:
            case (UserCertificate() as user_certif, _):
                await self.webhooks.on_user_created(
                    now, client_ctx.organization_id, user_certif.profile
                )
                return authenticated_cmds.latest.user_create.RepOk()
            case UserCreateUserStoreBadOutcome.HUMAN_HANDLE_ALREADY_TAKEN:
                return authenticated_cmds.latest.user_create.RepHumanHandleAlreadyTaken()
            case UserCreateUserStoreBadOutcome.USER_ALREADY_EXISTS:
                return authenticated_cmds.latest.user_create.RepUserAlreadyExists()
            case UserCreateUserStoreBadOutcome.ACTIVE_USERS_LIMIT_REACHED:
                return authenticated_cmds.latest.user_create.RepActiveUsersLimitReached()
            case UserCreateUserStoreBadOutcome.AUTHOR_NOT_ALLOWED:
                return authenticated_cmds.latest.user_create.RepAuthorNotAllowed()
            case UserCreateUserValidateBadOutcome():
                return authenticated_cmds.latest.user_create.RepInvalidCertificate()
            case TimestampOutOfBallpark() as error:
                return authenticated_cmds.latest.user_create.RepTimestampOutOfBallpark(
                    server_timestamp=error.server_timestamp,
                    client_timestamp=error.client_timestamp,
                    ballpark_client_early_offset=error.ballpark_client_early_offset,
                    ballpark_client_late_offset=error.ballpark_client_late_offset,
                )
            case RequireGreaterTimestamp() as error:
                return authenticated_cmds.latest.user_create.RepRequireGreaterTimestamp(
                    strictly_greater_than=error.strictly_greater_than
                )
            case UserCreateUserStoreBadOutcome.ORGANIZATION_NOT_FOUND:
                client_ctx.organization_not_found_abort()
            case UserCreateUserStoreBadOutcome.ORGANIZATION_EXPIRED:
                client_ctx.organization_expired_abort()
            case UserCreateUserStoreBadOutcome.AUTHOR_NOT_FOUND:
                client_ctx.author_not_found_abort()
            case UserCreateUserStoreBadOutcome.AUTHOR_REVOKED:
                client_ctx.author_revoked_abort()

    @api
    async def api_device_create(
        self,
        client_ctx: AuthenticatedClientContext,
        req: authenticated_cmds.latest.device_create.Req,
    ) -> authenticated_cmds.latest.device_create.Rep:
        outcome = await self.create_device(
            now=DateTime.now(),
            organization_id=client_ctx.organization_id,
            author=client_ctx.device_id,
            author_verify_key=client_ctx.device_verify_key,
            device_certificate=req.device_certificate,
            redacted_device_certificate=req.redacted_device_certificate,
        )
        match outcome:
            case DeviceCertificate():
                return authenticated_cmds.latest.device_create.RepOk()
            case UserCreateDeviceStoreBadOutcome.DEVICE_ALREADY_EXISTS:
                return authenticated_cmds.latest.device_create.RepDeviceAlreadyExists()
            case UserCreateDeviceValidateBadOutcome():
                return authenticated_cmds.latest.device_create.RepInvalidCertificate()
            case TimestampOutOfBallpark() as error:
                return authenticated_cmds.latest.device_create.RepTimestampOutOfBallpark(
                    server_timestamp=error.server_timestamp,
                    client_timestamp=error.client_timestamp,
                    ballpark_client_early_offset=error.ballpark_client_early_offset,
                    ballpark_client_late_offset=error.ballpark_client_late_offset,
                )
            case RequireGreaterTimestamp() as error:
                return authenticated_cmds.latest.device_create.RepRequireGreaterTimestamp(
                    strictly_greater_than=error.strictly_greater_than
                )
            case UserCreateDeviceStoreBadOutcome.ORGANIZATION_NOT_FOUND:
                client_ctx.organization_not_found_abort()
            case UserCreateDeviceStoreBadOutcome.ORGANIZATION_EXPIRED:
                client_ctx.organization_expired_abort()
            case UserCreateDeviceStoreBadOutcome.AUTHOR_NOT_FOUND:
                client_ctx.author_not_found_abort()
            case UserCreateDeviceStoreBadOutcome.AUTHOR_REVOKED:
                client_ctx.author_revoked_abort()

    @api
    async def api_user_update(
        self, client_ctx: AuthenticatedClientContext, req: authenticated_cmds.latest.user_update.Req
    ) -> authenticated_cmds.latest.user_update.Rep:
        now = DateTime.now()
        outcome = await self.update_user(
            now,
            organization_id=client_ctx.organization_id,
            author=client_ctx.device_id,
            author_verify_key=client_ctx.device_verify_key,
            user_update_certificate=req.user_update_certificate,
        )
        match outcome:
            case (UserUpdateCertificate() as user_cert, UserProfile() as previous_profile):
                await self.webhooks.on_user_profile_updated(
                    now,
                    client_ctx.organization_id,
                    previous_profile=previous_profile,
                    new_profile=user_cert.new_profile,
                )
                return authenticated_cmds.latest.user_update.RepOk()
            case UserUpdateUserStoreBadOutcome.USER_NOT_FOUND:
                return authenticated_cmds.latest.user_update.RepUserNotFound()
            case UserUpdateUserStoreBadOutcome.USER_REVOKED:
                return authenticated_cmds.latest.user_update.RepUserRevoked()
            case UserUpdateUserStoreBadOutcome.USER_NO_CHANGES:
                return authenticated_cmds.latest.user_update.RepUserNoChanges()
            case UserUpdateUserStoreBadOutcome.AUTHOR_NOT_ALLOWED:
                return authenticated_cmds.latest.user_update.RepAuthorNotAllowed()
            case UserUpdateUserValidateBadOutcome():
                return authenticated_cmds.latest.user_update.RepInvalidCertificate()
            case TimestampOutOfBallpark() as error:
                return authenticated_cmds.latest.user_update.RepTimestampOutOfBallpark(
                    server_timestamp=error.server_timestamp,
                    client_timestamp=error.client_timestamp,
                    ballpark_client_early_offset=error.ballpark_client_early_offset,
                    ballpark_client_late_offset=error.ballpark_client_late_offset,
                )
            case RequireGreaterTimestamp() as error:
                return authenticated_cmds.latest.user_update.RepRequireGreaterTimestamp(
                    strictly_greater_than=error.strictly_greater_than
                )
            case UserUpdateUserStoreBadOutcome.ORGANIZATION_NOT_FOUND:
                client_ctx.organization_not_found_abort()
            case UserUpdateUserStoreBadOutcome.ORGANIZATION_EXPIRED:
                client_ctx.organization_expired_abort()
            case UserUpdateUserStoreBadOutcome.AUTHOR_NOT_FOUND:
                client_ctx.author_not_found_abort()
            case UserUpdateUserStoreBadOutcome.AUTHOR_REVOKED:
                client_ctx.author_revoked_abort()

    @api
    async def api_user_revoke(
        self, client_ctx: AuthenticatedClientContext, req: authenticated_cmds.latest.user_revoke.Req
    ) -> authenticated_cmds.latest.user_revoke.Rep:
        now = DateTime.now()
        outcome = await self.revoke_user(
            now=now,
            organization_id=client_ctx.organization_id,
            author=client_ctx.device_id,
            author_verify_key=client_ctx.device_verify_key,
            revoked_user_certificate=req.revoked_user_certificate,
        )
        match outcome:
            case (RevokedUserCertificate(), UserProfile() as revoked_user_profile):
                await self.webhooks.on_user_revoked(
                    now, client_ctx.organization_id, revoked_user_profile
                )
                return authenticated_cmds.latest.user_revoke.RepOk()
            case CertificateBasedActionIdempotentOutcome() as error:
                return authenticated_cmds.latest.user_revoke.RepUserAlreadyRevoked(
                    last_common_certificate_timestamp=error.certificate_timestamp
                )
            case UserRevokeUserStoreBadOutcome.USER_NOT_FOUND:
                return authenticated_cmds.latest.user_revoke.RepUserNotFound()
            case UserRevokeUserStoreBadOutcome.AUTHOR_NOT_ALLOWED:
                return authenticated_cmds.latest.user_revoke.RepAuthorNotAllowed()
            case UserRevokeUserValidateBadOutcome():
                return authenticated_cmds.latest.user_revoke.RepInvalidCertificate()
            case TimestampOutOfBallpark() as error:
                return authenticated_cmds.latest.user_revoke.RepTimestampOutOfBallpark(
                    server_timestamp=error.server_timestamp,
                    client_timestamp=error.client_timestamp,
                    ballpark_client_early_offset=error.ballpark_client_early_offset,
                    ballpark_client_late_offset=error.ballpark_client_late_offset,
                )
            case RequireGreaterTimestamp() as error:
                return authenticated_cmds.latest.user_revoke.RepRequireGreaterTimestamp(
                    strictly_greater_than=error.strictly_greater_than
                )
            case UserRevokeUserStoreBadOutcome.ORGANIZATION_NOT_FOUND:
                client_ctx.organization_not_found_abort()
            case UserRevokeUserStoreBadOutcome.ORGANIZATION_EXPIRED:
                client_ctx.organization_expired_abort()
            case UserRevokeUserStoreBadOutcome.AUTHOR_NOT_FOUND:
                client_ctx.author_not_found_abort()
            case UserRevokeUserStoreBadOutcome.AUTHOR_REVOKED:
                client_ctx.author_revoked_abort()

    @api
    async def api_tos_accept(
        self, client_ctx: AuthenticatedClientContext, req: tos_cmds.latest.tos_accept.Req
    ) -> tos_cmds.latest.tos_accept.Rep:
        outcome = await self.accept_tos(
            now=DateTime.now(),
            organization_id=client_ctx.organization_id,
            author=client_ctx.device_id,
            tos_updated_on=req.tos_updated_on,
        )
        match outcome:
            case None:
                return tos_cmds.latest.tos_accept.RepOk()
            case UserAcceptTosBadOutcome.ORGANIZATION_NOT_FOUND:
                client_ctx.organization_not_found_abort()
            case UserAcceptTosBadOutcome.ORGANIZATION_EXPIRED:
                client_ctx.organization_expired_abort()
            case UserAcceptTosBadOutcome.AUTHOR_NOT_FOUND:
                client_ctx.author_not_found_abort()
            case UserAcceptTosBadOutcome.AUTHOR_REVOKED:
                client_ctx.author_revoked_abort()
            case UserAcceptTosBadOutcome.NO_TOS:
                return tos_cmds.latest.tos_accept.RepNoTos()
            case UserAcceptTosBadOutcome.TOS_MISMATCH:
                return tos_cmds.latest.tos_accept.RepTosMismatch()

    @api
    async def api_list_frozen_users(
        self,
        client_ctx: AuthenticatedClientContext,
        req: authenticated_cmds.latest.list_frozen_users.Req,
    ) -> authenticated_cmds.latest.list_frozen_users.Rep:
        outcome = await self.list_frozen_users(
            now=DateTime.now(),
            organization_id=client_ctx.organization_id,
            device_id=client_ctx.device_id,
        )
        match outcome:
            case list() as frozen_users:
                return authenticated_cmds.latest.list_frozen_users.RepOk(frozen_users)
            case UserListFrozenUsersBadOutcome.ORGANIZATION_NOT_FOUND:
                client_ctx.organization_not_found_abort()
            case UserListFrozenUsersBadOutcome.ORGANIZATION_EXPIRED:
                client_ctx.organization_expired_abort()
            case UserListFrozenUsersBadOutcome.AUTHOR_NOT_FOUND:
                client_ctx.author_not_found_abort()
            case UserListFrozenUsersBadOutcome.AUTHOR_REVOKED:
                client_ctx.author_revoked_abort()
            case UserListFrozenUsersBadOutcome.AUTHOR_NOT_ALLOWED:
                return authenticated_cmds.latest.list_frozen_users.RepAuthorNotAllowed()
