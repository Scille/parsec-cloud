# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from functools import lru_cache

from parsec._parsec import (
    ActiveUsersLimit,
    DateTime,
    OrganizationID,
)
from parsec.components.organization import (
    Organization,
    OrganizationGetBadOutcome,
    OrganizationUpdateBadOutcome,
)
from parsec.components.postgresql import AsyncpgConnection
from parsec.components.postgresql.events import send_signal
from parsec.components.postgresql.organization_get import organization_get
from parsec.components.postgresql.utils import (
    Q,
    SqlQueryParam,
)
from parsec.events import EventOrganizationExpired, EventOrganizationTosUpdated
from parsec.types import (
    TosLocale,
    TosUrl,
    Unset,
    UnsetType,
)


@lru_cache
def _q_update_factory(
    with_is_expired: bool,
    with_active_users_limit: bool,
    with_user_profile_outsider_allowed: bool,
    with_realm_minimum_archiving_period_before_deletion: bool,
    with_tos: bool,
) -> Q:
    fields = []
    if with_is_expired:
        fields.append("_expired_on = (CASE WHEN $is_expired THEN $now ELSE NULL END)")
    if with_active_users_limit:
        fields.append("active_users_limit = $active_users_limit")
    if with_user_profile_outsider_allowed:
        fields.append("user_profile_outsider_allowed = $user_profile_outsider_allowed")
    if with_realm_minimum_archiving_period_before_deletion:
        fields.append(
            "realm_minimum_archiving_period_before_deletion = $realm_minimum_archiving_period_before_deletion"
        )
    if with_tos:
        fields.append("tos_updated_on = $tos_updated_on")
        fields.append("tos_per_locale_urls = $tos_per_locale_urls")

    return Q(
        f"""
            UPDATE organization
            SET
            {", ".join(fields)}
            WHERE organization_id = $organization_id
            RETURNING (_expired_on IS NOT NULL AND _expired_on <= $now) AS is_expired
        """
    )


async def _get_updated_organization(
    conn: AsyncpgConnection, id: OrganizationID
) -> OrganizationUpdateBadOutcome | Organization:
    # The organization is fetched even when there is nothing to update, so the
    # whole organization is returned (and the organization existence is still
    # checked, as done in `organization_get_tos` and friends).
    match await organization_get(conn, id):
        case Organization() as organization:
            return organization
        case OrganizationGetBadOutcome.ORGANIZATION_NOT_FOUND:
            return OrganizationUpdateBadOutcome.ORGANIZATION_NOT_FOUND


async def organization_update(
    conn: AsyncpgConnection,
    now: DateTime,
    id: OrganizationID,
    is_expired: UnsetType | bool = Unset,
    active_users_limit: UnsetType | ActiveUsersLimit = Unset,
    user_profile_outsider_allowed: UnsetType | bool = Unset,
    realm_minimum_archiving_period_before_deletion: UnsetType | int = Unset,
    tos: UnsetType | dict[TosLocale, TosUrl] | None = Unset,
) -> OrganizationUpdateBadOutcome | Organization:
    with_is_expired = is_expired is not Unset
    with_active_users_limit = active_users_limit is not Unset
    with_user_profile_outsider_allowed = user_profile_outsider_allowed is not Unset
    with_realm_minimum_archiving_period_before_deletion = (
        realm_minimum_archiving_period_before_deletion is not Unset
    )
    with_tos = tos is not Unset

    if (
        not with_is_expired
        and not with_active_users_limit
        and not with_user_profile_outsider_allowed
        and not with_realm_minimum_archiving_period_before_deletion
        and not with_tos
    ):
        # Nothing to update
        return await _get_updated_organization(conn, id)

    fields: dict[str, SqlQueryParam] = {
        # `now` is always needed given the RETURNING clause computes the
        # organization expiration status at the time of the update.
        "now": now
    }
    if with_is_expired:
        fields["is_expired"] = is_expired
    if with_active_users_limit:
        assert isinstance(active_users_limit, ActiveUsersLimit)
        fields["active_users_limit"] = active_users_limit.to_maybe_int()
    if with_user_profile_outsider_allowed:
        fields["user_profile_outsider_allowed"] = user_profile_outsider_allowed
    if with_realm_minimum_archiving_period_before_deletion:
        fields["realm_minimum_archiving_period_before_deletion"] = (
            realm_minimum_archiving_period_before_deletion
        )
    if with_tos:
        if tos is None:
            fields["tos_updated_on"] = None
            fields["tos_per_locale_urls"] = None
        else:
            fields["tos_updated_on"] = now
            fields["tos_per_locale_urls"] = tos

    q = _q_update_factory(
        with_is_expired=with_is_expired,
        with_active_users_limit=with_active_users_limit,
        with_user_profile_outsider_allowed=with_user_profile_outsider_allowed,
        with_realm_minimum_archiving_period_before_deletion=with_realm_minimum_archiving_period_before_deletion,
        with_tos=with_tos,
    )

    now_is_expired = await conn.fetchval(*q(organization_id=id.str, **fields))
    match now_is_expired:
        case bool():
            pass
        case None:
            return OrganizationUpdateBadOutcome.ORGANIZATION_NOT_FOUND
        case unknown:
            assert False, unknown

    # TODO: the event is triggered even if the orga was already expired, is this okay ?
    if now_is_expired:
        await send_signal(conn, EventOrganizationExpired(organization_id=id))

    if tos is not Unset:
        await send_signal(conn, EventOrganizationTosUpdated(organization_id=id))

    return await _get_updated_organization(conn, id)
