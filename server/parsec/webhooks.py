# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from typing import Literal

import httpx
import pydantic
from fastapi.routing import APIRouter
from pydantic import BaseModel

from parsec._parsec import (
    DateTime,
    DeviceID,
    DeviceLabel,
    EmailAddress,
    HashAlgorithm,
    OrganizationID,
    SecretKeyAlgorithm,
    SequesterServiceID,
    VlobID,
)
from parsec.components.sequester import RejectedBySequesterService, SequesterServiceUnavailable
from parsec.config import BackendConfig
from parsec.logging import get_logger
from parsec.types import Base64BytesField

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

    async def on_organization_bootstrap(
        self,
        organization_id: OrganizationID,
        device_id: DeviceID,
        device_label: DeviceLabel,
        human_email: EmailAddress,
        human_label: str,
    ) -> None:
        if not self._config.webhook_url:
            return

        data = OrganizationBootstrapWebhook(
            organization_id=organization_id,
            device_id=device_id,
            device_label=device_label,
            human_email=human_email,
            human_label=human_label,
        ).model_dump_json()

        try:
            ret = await self._http_client.post(
                self._config.webhook_url,
                content=data,
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            ret.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning(
                "webhook failure",
                url=self._config.webhook_url,
                data=data,
                exc_info=exc,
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


class MockedWebhooksComponent(WebhooksComponent):
    """
    Webhooks that does nothing,

    Used when creating components that require a webhook class but we do not except that component to use webhook (useful for tasks)"""

    def __init__(self) -> None:
        pass

    async def on_organization_bootstrap(
        self,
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
