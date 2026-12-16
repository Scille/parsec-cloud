# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from functools import partial
from typing import override

import anyio

# Required because the top-level module of anyio does not correctly load the submodule to_thread
# see https://github.com/microsoft/pyright/issues/10912
import anyio.to_thread
import pbr.version

# Workaround for frozen/bundled builds (e.g., PyInstaller) where package metadata (`.dist-info`)
# is stripped: `swiftclient.version` calls `pbr.version.VersionInfo("python-swiftclient")` at import
# time and crashes if metadata is missing. Temporarily stubbing it avoids looking up metadata on disk.
_original_version_info = pbr.version.VersionInfo


def _patched_version_info(package: str) -> object:
    if package == "python-swiftclient":
        # Any hard-coded version sentinel is OK because python-swiftclient only uses version_string
        # to populate the HTTP User-Agent header (python-swiftclient/0.0.0) and does not perform
        # version comparisons or feature gating on it.
        return "0.0.0"
    return _original_version_info(package)


pbr.version.VersionInfo = _patched_version_info  # type: ignore[misc]

try:
    import swiftclient
    from swiftclient.exceptions import ClientException
finally:
    # restore original version info after importing swiftclient
    pbr.version.VersionInfo = _original_version_info  # type: ignore[misc]

from parsec._parsec import BlockID, OrganizationID
from parsec.components.blockstore import (
    BaseBlockStoreComponent,
    BlockStoreCreateBadOutcome,
    BlockStoreReadBadOutcome,
)
from parsec.logging import get_logger

logger = get_logger()


def build_swift_slug(organization_id: OrganizationID, id: BlockID) -> str:
    # The slug uses the UUID canonical textual representation (eg.
    # `CoolOrg/3b917792-35ac-409f-9af1-fe6de8d2b905`)
    return f"{organization_id.str}/{id.hyphenated}"


class SwiftBlockStoreComponent(BaseBlockStoreComponent):
    """Store encrypted blocks in an OpenStack Swift container.

    Objects are keyed as ``<organization_id>/<block_id.hyphenated>``.

    Synchronous ``swiftclient`` calls are executed in worker threads via
    ``anyio.to_thread.run_sync``.

    Any ``ClientException`` is caught and returned as ``STORE_UNAVAILABLE``.
    """

    def __init__(
        self, auth_url: str, tenant: str, container: str, user: str, password: str
    ) -> None:
        self.swift_client = swiftclient.Connection(
            authurl=auth_url, user=":".join([user, tenant]), key=password
        )
        self._container = container
        self.swift_client.head_container(container)
        self._logger = logger.bind(blockstore_type="Swift", authurl=auth_url)

    @override
    async def read(
        self, organization_id: OrganizationID, block_id: BlockID
    ) -> bytes | BlockStoreReadBadOutcome:
        slug = build_swift_slug(organization_id=organization_id, id=block_id)
        try:
            _, obj = await anyio.to_thread.run_sync(
                self.swift_client.get_object, self._container, slug
            )
            # TODO: further tests are needed to ensure this is okay
            assert isinstance(obj, bytes)

        except ClientException as exc:
            self._logger.warning(
                "Block read error",
                organization_id=organization_id.str,
                block_id=block_id.hex,
                exc_info=exc,
            )
            return BlockStoreReadBadOutcome.STORE_UNAVAILABLE

        return obj

    @override
    async def create(
        self, organization_id: OrganizationID, block_id: BlockID, block: bytes
    ) -> BlockStoreCreateBadOutcome | None:
        slug = build_swift_slug(organization_id=organization_id, id=block_id)
        try:
            await anyio.to_thread.run_sync(
                partial(self.swift_client.put_object, self._container, slug, block)
            )

        except ClientException as exc:
            self._logger.warning(
                "Block create error",
                organization_id=organization_id.str,
                block_id=block_id.hex,
                exc_info=exc,
            )
            return BlockStoreCreateBadOutcome.STORE_UNAVAILABLE

    @override
    async def wipe_organization_data(self, organization_id: OrganizationID) -> None:
        prefix = f"{organization_id.str}/"

        def _wipe() -> None:
            _, objects = self.swift_client.get_container(
                self._container, prefix=prefix, full_listing=True
            )
            for obj in objects:
                self.swift_client.delete_object(self._container, obj["name"])

        await anyio.to_thread.run_sync(_wipe)
