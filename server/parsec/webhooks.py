# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from typing import Literal

import httpx
import pydantic
from fastapi.routing import APIRouter
from pydantic import BaseModel, NonNegativeInt

from parsec._parsec import (
    ActiveUsersLimit,
    DateTime,
    DeviceID,
    DeviceLabel,
    EmailAddress,
    HashAlgorithm,
    OrganizationID,
    SecretKeyAlgorithm,
    SequesterServiceID,
    UserProfile,
    VlobID,
)
from parsec.components.sequester import RejectedBySequesterService, SequesterServiceUnavailable
from parsec.config import BackendConfig
from parsec.logging import get_logger
from parsec.types import Base64BytesField, Organization, TermsOfService

logger = get_logger()

webhooks_router = APIRouter()


class WebhookData(BaseModel):
    type: str


class OrganizationBootstrapWebhook(WebhookData):
    type: Literal["organization-bootstrapped"] = "organization-bootstrapped"  # type: ignore[reportIncompatibleVariableOverride]
    organization_id: OrganizationID
    device_id: DeviceID
    device_label: DeviceLabel
    human_email: EmailAddress
    human_label: str


@webhooks_router.post("organization-bootstrapped", tags=["Webhooks"])
def organization_bootstrapped(body: OrganizationBootstrapWebhook):
    """
    When an organization is bootstrapped we'll send you a POST request with this data to the URL that you configured in `PARSEC_WEBHOOK_URL`
    """
    pass


class OrganizationConfigUpdated(WebhookData):
    type: Literal["organization-config-updated"] = "organization-config-updated"  # type: ignore[reportIncompatibleVariableOverride]
    organization_id: OrganizationID
    expired_on: DateTime | None
    user_profile_outsider_allowed: bool
    active_users_limit: ActiveUsersLimit
    realm_minimum_archiving_period_before_deletion: NonNegativeInt
    tos: TermsOfService | None


@webhooks_router.post("organization-config-updated", tags=["Webhooks"])
def organization_config_updated(body: OrganizationConfigUpdated):
    """
    When an organization configuration is updated, we'll send you a POST request with this data to the URL that you configured in `PARSEC_WEBHOOK_URL`
    """
    pass


class UserCreated(WebhookData):
    type: Literal["user-created"] = "user-created"  # type: ignore[reportIncompatibleVariableOverride]
    organization_id: OrganizationID
    user_profile: UserProfile


@webhooks_router.post("user-created", tags=["Webhooks"])
def user_created(body: UserCreated):
    """
    When a user is created in an organization, we'll send you a POST request with this data to the URL that you configured in `PARSEC_WEBHOOK_URL`
    """
    pass


class UserRevoked(WebhookData):
    type: Literal["user-revoked"] = "user-revoked"  # type: ignore[reportIncompatibleVariableOverride]
    organization_id: OrganizationID
    user_profile: UserProfile


@webhooks_router.post("user-revoked", tags=["Webhooks"])
def user_revoked(body: UserRevoked):
    """
    When a user is revoked in an organization, we'll send you a POST request with this data to the URL that you configured in `PARSEC_WEBHOOK_URL`
    """
    pass


class UserProfileUpdated(WebhookData):
    type: Literal["user-profile-updated"] = "user-profile-updated"  # type: ignore[reportIncompatibleVariableOverride]
    organization_id: OrganizationID
    previous_profile: UserProfile
    new_profile: UserProfile


@webhooks_router.post("user-profile-updated", tags=["Webhooks"])
def user_profile_updated(body: UserProfileUpdated):
    """
    When a user has its profile updated in an organization, we'll send you a POST request with this data to the URL that you configured in `PARSEC_WEBHOOK_URL`
    """
    pass


class SequesterVlobCreateOrUpdate(WebhookData):
    type: Literal["vlob_create_or_update"] = "vlob_create_or_update"  # type: ignore[reportIncompatibleVariableOverride]
    author: DeviceID
    content: Base64BytesField
    key_index: int
    organization_id: OrganizationID
    realm_id: VlobID
    service_id: SequesterServiceID
    timestamp: DateTime
    version: int
    vlob_id: VlobID


class SequesterWebhookUnauthorizedRep(BaseModel):
    reason: str | None


@webhooks_router.post(
    "vlob-create-or-update",
    tags=["Sequester", "Webhooks"],
    responses={
        200: {"description": "The service accept the Vlob"},
        400: {
            "model": SequesterWebhookUnauthorizedRep,
            "description": "The service reject the Vlob",
        },
    },
)
def sequester_vlob_create_or_update(body: SequesterVlobCreateOrUpdate):
    """
    When a Vlob is created or updated, we will send a POST request with this data to the URL of configured Webhook Sequester for the given organization.
    """
    pass


class SequesterRealmRotateKey(WebhookData):
    type: Literal["realm_rotate_key"] = "realm_rotate_key"  # type: ignore[reportIncompatibleVariableOverride]
    author: DeviceID
    encryption_algorithm: SecretKeyAlgorithm
    hash_algorithm: HashAlgorithm
    key_canary: Base64BytesField
    key_index: int
    keys_bundle: Base64BytesField
    keys_bundle_access: Base64BytesField
    organization_id: OrganizationID
    realm_id: VlobID
    service_id: SequesterServiceID
    timestamp: DateTime


@webhooks_router.post(
    "realm-rotate-key",
    tags=["Sequester", "Webhooks"],
    responses={
        200: {"description": "The service accept the key rotation"},
        400: {
            "model": SequesterWebhookUnauthorizedRep,
            "description": "The service reject the key rotation",
        },
    },
)
def sequester_realm_rotate_key(body: SequesterRealmRotateKey):
    """
    When a key rotation happens, we will send a POST request with this data to the URL of configured Webhook Sequester for the given organization.
    """
    pass


class WebhooksComponent:
    def __init__(self, config: BackendConfig, http_client: httpx.AsyncClient) -> None:
        self._config = config
        self._http_client = http_client

    async def send_webhook(self, now: DateTime, data: BaseModel) -> None:
        if not self._config.webhook_config:
            return

        json = data.model_dump_json()
        signature = generate_signature_header(
            self._config.webhook_config.secret_hmac_key, now, json.encode()
        )

        try:
            ret = await self._http_client.post(
                self._config.webhook_config.url,
                content=json,
                headers=httpx.Headers(
                    {"Content-Type": "application/json", "Webhook-Signature": signature}
                ),
            )
            ret.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning(
                "webhook failure",
                url=self._config.webhook_config,
                data=data,
                exc_info=exc,
            )

    async def on_organization_bootstrap(
        self,
        now: DateTime,
        organization_id: OrganizationID,
        device_id: DeviceID,
        device_label: DeviceLabel,
        human_email: EmailAddress,
        human_label: str,
    ) -> None:
        return await self.send_webhook(
            now,
            OrganizationBootstrapWebhook(
                organization_id=organization_id,
                device_id=device_id,
                device_label=device_label,
                human_email=human_email,
                human_label=human_label,
            ),
        )

    async def on_organization_config_updated(
        self, now: DateTime, organization: Organization
    ) -> None:
        return await self.send_webhook(
            now,
            OrganizationConfigUpdated(
                organization_id=organization.organization_id,
                expired_on=organization.expired_on,
                user_profile_outsider_allowed=organization.user_profile_outsider_allowed,
                active_users_limit=organization.active_users_limit,
                realm_minimum_archiving_period_before_deletion=organization.realm_minimum_archiving_period_before_deletion,
                tos=organization.tos,
            ),
        )

    async def on_user_created(
        self, now: DateTime, organization_id: OrganizationID, user_profile: UserProfile
    ) -> None:
        return await self.send_webhook(
            now, UserCreated(organization_id=organization_id, user_profile=user_profile)
        )

    async def on_user_profile_updated(
        self,
        now: DateTime,
        organization_id,
        previous_profile: UserProfile,
        new_profile: UserProfile,
    ) -> None:
        return await self.send_webhook(
            now,
            UserProfileUpdated(
                organization_id=organization_id,
                previous_profile=previous_profile,
                new_profile=new_profile,
            ),
        )

    async def on_user_revoked(
        self, now: DateTime, organization_id: OrganizationID, user_profile: UserProfile
    ) -> None:
        return await self.send_webhook(
            now, UserRevoked(organization_id=organization_id, user_profile=user_profile)
        )

    async def sequester_service_on_vlob_create_or_update(
        self,
        webhook_url: str,
        service_id: SequesterServiceID,
        organization_id: OrganizationID,
        author: DeviceID,
        realm_id: VlobID,
        vlob_id: VlobID,
        key_index: int,
        version: int,
        timestamp: DateTime,
        blob: bytes,
    ) -> SequesterServiceUnavailable | RejectedBySequesterService | None:
        # Proceed webhook service before storage (guarantee data are not stored if they are rejected)
        try:
            ret = await self._http_client.post(
                webhook_url,
                content=SequesterVlobCreateOrUpdate(
                    author=author,
                    content=blob,
                    key_index=key_index,
                    organization_id=organization_id,
                    realm_id=realm_id,
                    service_id=service_id,
                    timestamp=timestamp,
                    version=version,
                    vlob_id=vlob_id,
                ).model_dump_json(),
            )

        except httpx.HTTPError as exc:
            logger.warning(
                "Cannot reach webhook server",
                organization_id=organization_id.str,
                service_id=service_id.hex,
                exc_info=exc,
            )
            return SequesterServiceUnavailable(
                service_id=service_id,
            )
        else:
            if ret.status_code == 400:
                raw_body = await ret.aread()
                try:
                    data = SequesterWebhookUnauthorizedRep.model_validate_json(raw_body)
                    reason = data.reason
                except pydantic.ValidationError:
                    logger.warning(
                        "Invalid rejection reason body returned by webhook",
                        organization_id=organization_id.str,
                        service_id=service_id.hex,
                        body=raw_body,
                    )
                    reason = None
                return RejectedBySequesterService(service_id=service_id, reason=reason)

            elif not ret.is_success:
                logger.warning(
                    "Invalid HTTP status returned by webhook",
                    organization_id=organization_id.str,
                    service_id=service_id.hex,
                    status=ret.status_code,
                )
                return SequesterServiceUnavailable(
                    service_id=service_id,
                )

    async def sequester_service_on_realm_rotate_key(
        self,
        webhook_url: str,
        service_id: SequesterServiceID,
        organization_id: OrganizationID,
        keys_bundle: bytes,
        keys_bundle_access: bytes,
        author: DeviceID,
        timestamp: DateTime,
        realm_id: VlobID,
        key_index: int,
        encryption_algorithm: SecretKeyAlgorithm,
        hash_algorithm: HashAlgorithm,
        key_canary: bytes,
    ) -> SequesterServiceUnavailable | RejectedBySequesterService | None:
        # Proceed webhook service before storage (guarantee data are not stored if they are rejected)
        try:
            ret = await self._http_client.post(
                webhook_url,
                content=SequesterRealmRotateKey(
                    author=author,
                    encryption_algorithm=encryption_algorithm,
                    hash_algorithm=hash_algorithm,
                    key_canary=key_canary,
                    key_index=key_index,
                    keys_bundle=keys_bundle,
                    keys_bundle_access=keys_bundle_access,
                    organization_id=organization_id,
                    realm_id=realm_id,
                    service_id=service_id,
                    timestamp=timestamp,
                ).model_dump_json(),
            )
        except httpx.HTTPError as exc:
            logger.warning(
                "Cannot reach webhook server",
                organization_id=organization_id.str,
                service_id=service_id.hex,
                exc_info=exc,
            )
            return SequesterServiceUnavailable(
                service_id=service_id,
            )
        else:
            if ret.status_code == 400:
                raw_body = await ret.aread()
                try:
                    data = SequesterWebhookUnauthorizedRep.model_validate_json(raw_body)
                    reason = data.reason
                except pydantic.ValidationError:
                    logger.warning(
                        "Invalid rejection reason body returned by webhook",
                        organization_id=organization_id.str,
                        service_id=service_id.hex,
                        body=raw_body,
                    )
                    reason = None
                return RejectedBySequesterService(service_id=service_id, reason=reason)

            elif not ret.is_success:
                logger.warning(
                    "Invalid HTTP status returned by webhook",
                    organization_id=organization_id.str,
                    service_id=service_id.hex,
                    status=ret.status_code,
                )
                return SequesterServiceUnavailable(
                    service_id=service_id,
                )


def generate_signature_header(secret_key: bytes, now: DateTime, body: bytes) -> str:
    import base64
    import hashlib
    import hmac

    timestamp: int = now.as_timestamp_micros()
    to_sign = f"{timestamp}".encode() + b"." + body
    signature = hmac.digest(secret_key, to_sign, hashlib.sha256)
    return f"t={timestamp},HMAC-SHA256=" + base64.b64encode(signature).decode()


class MockedWebhooksComponent(WebhooksComponent):
    """
    Webhooks that does nothing,

    Used when creating components that require a webhook class but we do not except that component to use webhook (useful for tasks)"""

    def __init__(self) -> None:
        pass

    async def on_organization_bootstrap(
        self,
        now: DateTime,
        organization_id: OrganizationID,
        device_id: DeviceID,
        device_label: DeviceLabel,
        human_email: EmailAddress,
        human_label: str,
    ) -> None:
        return None

    async def sequester_service_on_vlob_create_or_update(
        self,
        webhook_url: str,
        service_id: SequesterServiceID,
        organization_id: OrganizationID,
        author: DeviceID,
        realm_id: VlobID,
        vlob_id: VlobID,
        key_index: int,
        version: int,
        timestamp: DateTime,
        blob: bytes,
    ) -> SequesterServiceUnavailable | RejectedBySequesterService | None:
        return None

    async def sequester_service_on_realm_rotate_key(
        self,
        webhook_url: str,
        service_id: SequesterServiceID,
        organization_id: OrganizationID,
        keys_bundle: bytes,
        keys_bundle_access: bytes,
        author: DeviceID,
        timestamp: DateTime,
        realm_id: VlobID,
        key_index: int,
        encryption_algorithm: SecretKeyAlgorithm,
        hash_algorithm: HashAlgorithm,
        key_canary: bytes,
    ) -> SequesterServiceUnavailable | RejectedBySequesterService | None:
        return None
