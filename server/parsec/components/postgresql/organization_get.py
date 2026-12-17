# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from parsec._parsec import (
    AccessToken,
    ActiveUsersLimit,
    DateTime,
    OrganizationID,
    SequesterVerifyKeyDer,
    VerifyKey,
)
from parsec.components.organization import (
    Organization,
    OrganizationGetBadOutcome,
    TermsOfService,
)
from parsec.components.postgresql import AsyncpgConnection
from parsec.components.postgresql.utils import (
    Q,
    q_organization_internal_id,
)


def _make_q_get_organization(for_update: bool = False) -> Q:
    return Q(f"""
SELECT
    bootstrap_token,
    root_verify_key,
    is_expired,
    _expired_on AS expired_on,
    _bootstrapped_on AS bootstrapped_on,
    _created_on AS created_on,
    active_users_limit,
    user_profile_outsider_allowed,
    sequester_authority_certificate,
    sequester_authority_verify_key_der,
    realm_minimum_archiving_period_before_deletion,
    tos_updated_on,
    tos_per_locale_urls
FROM organization
WHERE organization_id = $organization_id{''' FOR UPDATE''' if for_update else ""}
""")


_q_get_organization = _make_q_get_organization()
_q_get_organization_for_update = _make_q_get_organization(for_update=True)

_q_get_enabled_service_certificates_for_organization = Q(f"""
SELECT service_certificate
FROM sequester_service
WHERE
    organization = {q_organization_internal_id("$organization_id")}  -- noqa: LT14
    AND disabled_on IS NULL
ORDER BY _id
""")


async def organization_get(
    conn: AsyncpgConnection, id: OrganizationID, for_update: bool = False
) -> Organization | OrganizationGetBadOutcome:
    if for_update:
        row = await conn.fetchrow(*_q_get_organization_for_update(organization_id=id.str))
    else:
        row = await conn.fetchrow(*_q_get_organization(organization_id=id.str))
    if not row:
        return OrganizationGetBadOutcome.ORGANIZATION_NOT_FOUND

    match row["root_verify_key"]:
        case None:
            rvk = None
        case bytes() as root_verify_key:
            rvk = VerifyKey(root_verify_key)
        case _:
            assert False, row

    match (row["sequester_authority_certificate"], row["sequester_authority_verify_key_der"]):
        # Sequester services certificates is None if sequester is not enabled
        case (None, None):
            sequester_authority_certificate = None
            sequester_services_certificates = None
            sequester_authority_verify_key_der = None

        case (
            bytes() as sequester_authority_certificate,
            bytes() as raw_sequester_authority_verify_key_der,
        ):
            sequester_authority_verify_key_der = SequesterVerifyKeyDer(
                raw_sequester_authority_verify_key_der
            )

            services = await conn.fetch(
                *_q_get_enabled_service_certificates_for_organization(organization_id=id.str)
            )
            sequester_services_certificates = tuple(
                service["service_certificate"] for service in services
            )

        case _:
            assert False, row

    raw_bootstrap_token = row["bootstrap_token"]
    bootstrap_token = (
        None if raw_bootstrap_token is None else AccessToken.from_hex(raw_bootstrap_token)
    )

    match (row["tos_updated_on"], row["tos_per_locale_urls"]):
        case (None, None):
            tos = None

        case (DateTime() as tos_updated_on, dict() as tos_per_locale_urls):
            # Sanity check to ensure the JSON on database have the expected
            # {<locale>: <url>} format.
            for key, value in tos_per_locale_urls.items():
                assert isinstance(key, str) and key, tos_per_locale_urls
                assert isinstance(value, str) and value, tos_per_locale_urls

            tos = TermsOfService(
                updated_on=tos_updated_on,
                per_locale_urls=tos_per_locale_urls,
            )

        case _:
            assert False, row

    match row["realm_minimum_archiving_period_before_deletion"]:
        case int() as realm_minimum_archiving_period_before_deletion if (
            realm_minimum_archiving_period_before_deletion >= 0
        ):
            pass
        case _:
            assert False, row

    return Organization(
        organization_id=id,
        bootstrap_token=bootstrap_token,
        root_verify_key=rvk,
        is_expired=row["is_expired"],
        expired_on=row["expired_on"],
        created_on=row["created_on"],
        bootstrapped_on=row["bootstrapped_on"],
        active_users_limit=ActiveUsersLimit.from_maybe_int(row["active_users_limit"]),
        user_profile_outsider_allowed=row["user_profile_outsider_allowed"],
        sequester_authority_certificate=sequester_authority_certificate,
        sequester_authority_verify_key_der=sequester_authority_verify_key_der,
        sequester_services_certificates=sequester_services_certificates,
        realm_minimum_archiving_period_before_deletion=realm_minimum_archiving_period_before_deletion,
        tos=tos,
    )
