# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import Literal

from parsec._parsec import (
    CryptoError,
    DateTime,
    DeviceID,
    OrganizationID,
    SequesterRevokedServiceCertificate,
    SequesterServiceCertificate,
    SequesterServiceID,
    SequesterVerifyKeyDer,
    authenticated_cmds,
)
from parsec.api import api
from parsec.ballpark import RequireGreaterTimestamp
from parsec.client_context import AuthenticatedClientContext
from parsec.types import BadOutcomeEnum


class SequesterServiceType(Enum):
    STORAGE = "storage"
    WEBHOOK = "webhook"


@dataclass(slots=True)
class SequesterServiceUnavailable:
    service_id: SequesterServiceID


@dataclass(slots=True)
class RejectedBySequesterService:
    service_id: SequesterServiceID
    reason: str | None


type SequesterServiceWebhookUrl = str
type SequesterServiceConfig = (
    Literal[SequesterServiceType.STORAGE]
    | tuple[Literal[SequesterServiceType.WEBHOOK], SequesterServiceWebhookUrl]
)


@dataclass(slots=True, repr=False)
class BaseSequesterService:
    # Overwritten by child classes
    @property
    def service_type(self) -> SequesterServiceType:
        raise NotImplementedError

    service_id: SequesterServiceID
    service_label: str
    service_certificate: bytes
    created_on: DateTime
    revoked_on: DateTime | None

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}({self.service_id})"

    @property
    def is_revoked(self) -> bool:
        return self.revoked_on is not None


@dataclass(slots=True, repr=False)
class StorageSequesterService(BaseSequesterService):
    @property
    def service_type(self) -> SequesterServiceType:
        return SequesterServiceType.STORAGE


@dataclass(slots=True, repr=False)
class WebhookSequesterService(BaseSequesterService):
    @property
    def service_type(self) -> SequesterServiceType:
        return SequesterServiceType.WEBHOOK

    webhook_url: str


class SequesterCreateServiceValidateBadOutcome(BadOutcomeEnum):
    INVALID_CERTIFICATE = auto()


def sequester_create_service_validate(
    now: DateTime,
    sequester_authority_verify_key_der: SequesterVerifyKeyDer,
    service_certificate: bytes,
) -> SequesterServiceCertificate | SequesterCreateServiceValidateBadOutcome:
    try:
        raw = sequester_authority_verify_key_der.verify(service_certificate)
        certif = SequesterServiceCertificate.load(raw)

    except (ValueError, CryptoError):
        return SequesterCreateServiceValidateBadOutcome.INVALID_CERTIFICATE

    # Note that unlike for other signed data, we don't ensure the certificate's
    # timestamp is within now's ballpark.
    # This is because the certificate is allowed to be created long before being
    # inserted (see `generate_service_certificate` CLI command)

    return certif


class SequesterRevokeServiceValidateBadOutcome(BadOutcomeEnum):
    INVALID_CERTIFICATE = auto()


def sequester_revoke_service_validate(
    now: DateTime,
    sequester_authority_verify_key_der: SequesterVerifyKeyDer,
    revoked_service_certificate: bytes,
) -> SequesterRevokedServiceCertificate | SequesterRevokeServiceValidateBadOutcome:
    try:
        raw = sequester_authority_verify_key_der.verify(revoked_service_certificate)
        certif = SequesterRevokedServiceCertificate.load(raw)

    except (ValueError, CryptoError):
        return SequesterRevokeServiceValidateBadOutcome.INVALID_CERTIFICATE

    # Note that unlike for other signed data, we don't ensure the certificate's
    # timestamp is within now's ballpark.
    # This is because the certificate is allowed to be created long before being
    # inserted (see `generate_service_certificate` CLI command)

    return certif


class SequesterCreateServiceStoreBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    SEQUESTER_DISABLED = auto()
    SEQUESTER_SERVICE_ALREADY_EXISTS = auto()


class SequesterUpdateConfigForServiceStoreBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    SEQUESTER_DISABLED = auto()
    SEQUESTER_SERVICE_NOT_FOUND = auto()


class SequesterRevokeServiceStoreBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    SEQUESTER_DISABLED = auto()
    SEQUESTER_SERVICE_NOT_FOUND = auto()
    SEQUESTER_SERVICE_ALREADY_REVOKED = auto()


class SequesterGetServiceBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    SEQUESTER_DISABLED = auto()
    SEQUESTER_SERVICE_NOT_FOUND = auto()


class SequesterGetOrganizationServicesBadOutcome(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    SEQUESTER_DISABLED = auto()


class BaseSequesterComponent:
    async def create_service(
        self,
        now: DateTime,
        organization_id: OrganizationID,
        service_certificate: bytes,
        config: SequesterServiceConfig,
    ) -> (
        SequesterServiceCertificate
        | SequesterCreateServiceValidateBadOutcome
        | SequesterCreateServiceStoreBadOutcome
        | RequireGreaterTimestamp
    ):
        raise NotImplementedError

    async def update_config_for_service(
        self,
        organization_id: OrganizationID,
        service_id: SequesterServiceID,
        config: SequesterServiceConfig,
    ) -> SequesterUpdateConfigForServiceStoreBadOutcome | None:
        raise NotImplementedError

    async def revoke_service(
        self,
        now: DateTime,
        organization_id: OrganizationID,
        revoked_service_certificate: bytes,
    ) -> (
        SequesterRevokedServiceCertificate
        | SequesterRevokeServiceValidateBadOutcome
        | SequesterRevokeServiceStoreBadOutcome
        | RequireGreaterTimestamp
    ):
        raise NotImplementedError

    async def get_service(
        self, organization_id: OrganizationID, service_id: SequesterServiceID
    ) -> BaseSequesterService | SequesterGetServiceBadOutcome:
        raise NotImplementedError

    async def get_organization_services(
        self, organization_id: OrganizationID
    ) -> list[BaseSequesterService] | SequesterGetOrganizationServicesBadOutcome:
        raise NotImplementedError

    async def check_author_allowed(
        self, organization_id: OrganizationID, author: DeviceID, now: DateTime
    ) -> CheckFailed | None:
        raise NotImplementedError

    @api
    async def api_sequester_info(
        self,
        client_ctx: AuthenticatedClientContext,
        req: authenticated_cmds.latest.sequester_info.Req,
    ) -> authenticated_cmds.latest.sequester_info.Rep:

        # usual checks
        match await self.check_author_allowed(
            client_ctx.organization_id, client_ctx.device_id, DateTime.now()
        ):
            case CheckFailed.ORGANIZATION_NOT_FOUND:
                client_ctx.organization_not_found_abort()
            case CheckFailed.ORGANIZATION_EXPIRED:
                client_ctx.organization_expired_abort()
            case CheckFailed.AUTHOR_NOT_FOUND:
                client_ctx.author_not_found_abort()
            case CheckFailed.AUTHOR_REVOKED:
                client_ctx.author_revoked_abort()
            case None:
                pass

        match await self.get_organization_services(client_ctx.organization_id):
            case list() as seq:
                ret = False
                # check that there is at least a non revoked service
                for service in seq:
                    ret = ret or not service.is_revoked
                return authenticated_cmds.latest.sequester_info.RepOk(active=ret)
            case SequesterGetOrganizationServicesBadOutcome.ORGANIZATION_NOT_FOUND:
                client_ctx.organization_not_found_abort()
            case SequesterGetOrganizationServicesBadOutcome.SEQUESTER_DISABLED:
                return authenticated_cmds.latest.sequester_info.RepSequesterDisabled()


class CheckFailed(BadOutcomeEnum):
    ORGANIZATION_NOT_FOUND = auto()
    ORGANIZATION_EXPIRED = auto()
    AUTHOR_NOT_FOUND = auto()
    AUTHOR_REVOKED = auto()
