# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from typing import override

from parsec._parsec import (
    AccessToken,
    ActiveUsersLimit,
    DateTime,
    DeviceCertificate,
    DeviceID,
    OrganizationID,
    SequesterAuthorityCertificate,
    UserCertificate,
    VerifyKey,
)
from parsec.ballpark import TimestampOutOfBallpark
from parsec.components.organization import (
    BaseOrganizationComponent,
    Organization,
    OrganizationBootstrapStoreBadOutcome,
    OrganizationBootstrapValidateBadOutcome,
    OrganizationCreateBadOutcome,
    OrganizationDump,
    OrganizationDumpTopics,
    OrganizationGetBadOutcome,
    OrganizationGetTosBadOutcome,
    OrganizationStats,
    OrganizationStatsAsUserBadOutcome,
    OrganizationStatsBadOutcome,
    OrganizationUpdateBadOutcome,
    TermsOfService,
    TosLocale,
    TosUrl,
    WipeOrganizationBadOutcome,
)
from parsec.components.postgresql import AsyncpgConnection, AsyncpgPool
from parsec.components.postgresql.organization_bootstrap import organization_bootstrap
from parsec.components.postgresql.organization_create import organization_create
from parsec.components.postgresql.organization_get import organization_get
from parsec.components.postgresql.organization_get_tos import organization_get_tos
from parsec.components.postgresql.organization_list_organizations import (
    organization_list_organizations,
)
from parsec.components.postgresql.organization_stats import (
    organization_server_stats,
    organization_stats,
)
from parsec.components.postgresql.organization_test_dump_topics import organization_test_dump_topics
from parsec.components.postgresql.organization_update import organization_update
from parsec.components.postgresql.organization_wipe import organization_wipe
from parsec.components.postgresql.test_queries import (
    q_test_drop_organization,
    q_test_duplicate_organization,
)
from parsec.components.postgresql.user import PGUserComponent
from parsec.components.postgresql.utils import (
    no_transaction,
    transaction,
)
from parsec.config import BackendConfig
from parsec.types import Unset, UnsetType
from parsec.webhooks import WebhooksComponent


class PGOrganizationComponent(BaseOrganizationComponent):
    def __init__(
        self,
        pool: AsyncpgPool,
        webhooks: WebhooksComponent,
        config: BackendConfig,
    ) -> None:
        super().__init__(webhooks, config)
        self.pool = pool
        self.user: PGUserComponent

    def register_components(self, user: PGUserComponent, **kwargs) -> None:
        self.user = user

    @override
    @transaction
    async def create(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        id: OrganizationID,
        # `None` is a valid value for some of those params, hence it cannot be used
        # as "param not set" marker and we use a custom `Unset` singleton instead.
        # `None` stands for "no limit"
        active_users_limit: UnsetType | ActiveUsersLimit = Unset,
        user_profile_outsider_allowed: UnsetType | bool = Unset,
        realm_minimum_archiving_period_before_deletion: UnsetType | int = Unset,
        tos: UnsetType | dict[TosLocale, TosUrl] = Unset,
        force_bootstrap_token: AccessToken | None = None,
    ) -> AccessToken | OrganizationCreateBadOutcome:
        if realm_minimum_archiving_period_before_deletion is not Unset:
            assert realm_minimum_archiving_period_before_deletion >= 0  # Sanity check

        bootstrap_token = force_bootstrap_token or AccessToken.new()
        if active_users_limit is Unset:
            active_users_limit = self._config.organization_initial_active_users_limit
        if user_profile_outsider_allowed is Unset:
            user_profile_outsider_allowed = (
                self._config.organization_initial_user_profile_outsider_allowed
            )
        if realm_minimum_archiving_period_before_deletion is Unset:
            realm_minimum_archiving_period_before_deletion = (
                self._config.organization_initial_realm_deletion_min_archiving_period
            )
        optional_tos = self._config.organization_initial_tos if tos is Unset else tos

        outcome = await organization_create(
            conn,
            now,
            id,
            active_users_limit,
            user_profile_outsider_allowed,
            realm_minimum_archiving_period_before_deletion,
            optional_tos,
            bootstrap_token,
        )
        match outcome:
            case int():
                return bootstrap_token
            case error:
                return error

    @override
    @transaction
    async def get(
        self, conn: AsyncpgConnection, id: OrganizationID
    ) -> Organization | OrganizationGetBadOutcome:
        return await self._get(conn, id)

    # TODO: Remove me once `server/parsec/components/postgresql/invite.py` no longer depends on it
    @staticmethod
    async def _get(
        conn: AsyncpgConnection, id: OrganizationID, for_update: bool = False
    ) -> Organization | OrganizationGetBadOutcome:
        return await organization_get(conn, id, for_update=for_update)

    @override
    @transaction
    async def bootstrap(
        self,
        conn: AsyncpgConnection,
        id: OrganizationID,
        now: DateTime,
        bootstrap_token: AccessToken | None,
        root_verify_key: VerifyKey,
        user_certificate: bytes,
        device_certificate: bytes,
        redacted_user_certificate: bytes,
        redacted_device_certificate: bytes,
        sequester_authority_certificate: bytes | None,
    ) -> (
        tuple[UserCertificate, DeviceCertificate, SequesterAuthorityCertificate | None]
        | OrganizationBootstrapValidateBadOutcome
        | OrganizationBootstrapStoreBadOutcome
        | TimestampOutOfBallpark
    ):
        return await organization_bootstrap(
            conn,
            id,
            now,
            bootstrap_token,
            root_verify_key,
            user_certificate,
            device_certificate,
            redacted_user_certificate,
            redacted_device_certificate,
            sequester_authority_certificate,
        )

    @override
    @transaction
    async def stats(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        organization_id: OrganizationID,
        author: DeviceID,
        at: DateTime | None = None,
    ) -> OrganizationStats | OrganizationStatsAsUserBadOutcome:
        # TODO: This is intended for organization admins but is not currently exposed/used
        raise NotImplementedError

    @override
    @no_transaction
    async def organization_stats(
        self,
        conn: AsyncpgConnection,
        organization_id: OrganizationID,
    ) -> OrganizationStats | OrganizationStatsBadOutcome:
        return await organization_stats(conn, organization_id)

    @override
    @no_transaction
    async def server_stats(
        self, conn: AsyncpgConnection, at: DateTime | None = None
    ) -> dict[OrganizationID, OrganizationStats]:
        return await organization_server_stats(conn, at)

    @override
    @transaction
    async def update(
        self,
        conn: AsyncpgConnection,
        now: DateTime,
        id: OrganizationID,
        expired_on: UnsetType | DateTime | None = Unset,
        active_users_limit: UnsetType | ActiveUsersLimit = Unset,
        user_profile_outsider_allowed: UnsetType | bool = Unset,
        realm_minimum_archiving_period_before_deletion: UnsetType | int = Unset,
        tos: UnsetType | dict[TosLocale, TosUrl] | None = Unset,
    ) -> OrganizationUpdateBadOutcome | Organization:
        if realm_minimum_archiving_period_before_deletion is not Unset:
            assert realm_minimum_archiving_period_before_deletion >= 0  # Sanity check

        return await organization_update(
            conn,
            now,
            id,
            expired_on,
            active_users_limit,
            user_profile_outsider_allowed,
            realm_minimum_archiving_period_before_deletion,
            tos,
        )

    @override
    @no_transaction
    async def get_tos(
        self, conn: AsyncpgConnection, now: DateTime, id: OrganizationID
    ) -> TermsOfService | OrganizationGetTosBadOutcome | None:
        return await organization_get_tos(conn, now, id)

    @override
    @no_transaction
    async def list_organizations(
        self, conn: AsyncpgConnection, skip_templates: bool = True
    ) -> dict[OrganizationID, OrganizationDump]:
        return await organization_list_organizations(conn, skip_templates)

    @override
    @transaction
    async def wipe_organization(
        self, conn: AsyncpgConnection, id: OrganizationID
    ) -> WipeOrganizationBadOutcome | None:
        return await organization_wipe(conn, id)

    @override
    @no_transaction
    async def test_dump_topics(
        self, conn: AsyncpgConnection, id: OrganizationID
    ) -> OrganizationDumpTopics:
        return await organization_test_dump_topics(conn, id)

    @override
    @transaction
    async def test_drop_organization(self, conn: AsyncpgConnection, id: OrganizationID) -> None:
        await conn.execute(*q_test_drop_organization(organization_id=id.str))

    @override
    @transaction
    async def test_duplicate_organization(
        self, conn: AsyncpgConnection, source_id: OrganizationID, target_id: OrganizationID
    ) -> None:
        await conn.execute(
            *q_test_duplicate_organization(source_id=source_id.str, target_id=target_id.str)
        )
