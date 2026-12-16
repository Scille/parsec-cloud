# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import builtins
from unittest.mock import MagicMock

import pytest

from parsec.components.blockstore import BaseBlockStoreComponent, blockstore_factory
from parsec.components.memory import MemoryBlockStoreComponent
from parsec.components.postgresql.block import PGBlockStoreComponent
from parsec.components.raid0_blockstore import RAID0BlockStoreComponent
from parsec.components.raid1_blockstore import RAID1BlockStoreComponent
from parsec.components.raid5_blockstore import RAID5BlockStoreComponent
from parsec.components.s3_blockstore import S3BlockStoreComponent
from parsec.components.swift_blockstore import SwiftBlockStoreComponent
from parsec.config import (
    BaseBlockStoreConfig,
    DisabledBlockStoreConfig,
    MockedBlockStoreConfig,
    PostgreSQLBlockStoreConfig,
    RAID0BlockStoreConfig,
    RAID1BlockStoreConfig,
    RAID5BlockStoreConfig,
    S3BlockStoreConfig,
    SWIFTBlockStoreConfig,
)


def test_blockstore_factory_disabled() -> None:
    store = blockstore_factory(DisabledBlockStoreConfig())
    assert type(store) is BaseBlockStoreComponent


def test_blockstore_factory_mocked_ok() -> None:
    mocked_data = MagicMock()
    store = blockstore_factory(MockedBlockStoreConfig(), mocked_data=mocked_data)
    assert isinstance(store, MemoryBlockStoreComponent)


def test_blockstore_factory_mocked_missing_data() -> None:
    with pytest.raises(ValueError, match="In-memory mocked block store is not available"):
        blockstore_factory(MockedBlockStoreConfig(), mocked_data=None)


def test_blockstore_factory_postgresql_ok() -> None:
    pg_pool = MagicMock()
    store = blockstore_factory(PostgreSQLBlockStoreConfig(), postgresql_pool=pg_pool)
    assert isinstance(store, PGBlockStoreComponent)


def test_blockstore_factory_postgresql_missing_pool() -> None:
    with pytest.raises(ValueError, match="PostgreSQL block store is not available"):
        blockstore_factory(PostgreSQLBlockStoreConfig(), postgresql_pool=None)


def test_blockstore_factory_s3_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_session = MagicMock()
    monkeypatch.setattr("boto3.Session", MagicMock(return_value=mock_session))

    config = S3BlockStoreConfig(
        s3_region="eu-west-3",
        s3_bucket="parsec-bucket",
        s3_key="key",
        s3_secret="secret",
        s3_endpoint_url="https://s3.local",
    )
    store = blockstore_factory(config)
    assert isinstance(store, S3BlockStoreComponent)


def test_blockstore_factory_s3_import_error(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args, **kwargs):
        if name == "parsec.components.s3_blockstore":
            raise ImportError("No module named 'boto3'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    config = S3BlockStoreConfig(
        s3_region="eu-west-3",
        s3_bucket="parsec-bucket",
        s3_key="key",
        s3_secret="secret",
        s3_endpoint_url=None,
    )
    with pytest.raises(ValueError, match="S3 block store is not available"):
        blockstore_factory(config)


def test_blockstore_factory_swift_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("swiftclient.Connection", MagicMock())

    config = SWIFTBlockStoreConfig(
        swift_authurl="https://swift.local",
        swift_tenant="tenant",
        swift_container="container",
        swift_user="user",
        swift_password="password",
    )
    store = blockstore_factory(config)
    assert isinstance(store, SwiftBlockStoreComponent)


def test_blockstore_factory_swift_import_error(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def fake_import(name: str, *args, **kwargs):
        if name == "parsec.components.swift_blockstore":
            raise ImportError("No module named 'swiftclient'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    config = SWIFTBlockStoreConfig(
        swift_authurl="https://swift.local",
        swift_tenant="tenant",
        swift_container="container",
        swift_user="user",
        swift_password="password",
    )
    with pytest.raises(ValueError, match="Swift block store is not available"):
        blockstore_factory(config)


def test_blockstore_factory_raid0_ok() -> None:
    pg_pool = MagicMock()
    config = RAID0BlockStoreConfig(
        blockstores=[
            PostgreSQLBlockStoreConfig(),
            DisabledBlockStoreConfig(),
        ]
    )
    store = blockstore_factory(config, postgresql_pool=pg_pool)
    assert isinstance(store, RAID0BlockStoreComponent)


def test_blockstore_factory_raid0_insufficient_nodes() -> None:
    config = RAID0BlockStoreConfig(blockstores=[])
    with pytest.raises(ValueError, match="RAID0 block store needs at least 1 child block store"):
        blockstore_factory(config)


def test_blockstore_factory_raid1_ok() -> None:
    pg_pool = MagicMock()
    config = RAID1BlockStoreConfig(
        blockstores=[
            PostgreSQLBlockStoreConfig(),
            DisabledBlockStoreConfig(),
        ],
        partial_create_ok=True,
    )
    store = blockstore_factory(config, postgresql_pool=pg_pool)
    assert isinstance(store, RAID1BlockStoreComponent)


def test_blockstore_factory_raid1_insufficient_nodes() -> None:
    config = RAID1BlockStoreConfig(blockstores=[])
    with pytest.raises(ValueError, match="RAID1 block store needs at least 1 child block store"):
        blockstore_factory(config)


def test_blockstore_factory_raid5_ok() -> None:
    pg_pool = MagicMock()
    config = RAID5BlockStoreConfig(
        blockstores=[
            PostgreSQLBlockStoreConfig(),
            DisabledBlockStoreConfig(),
            DisabledBlockStoreConfig(),
        ],
        partial_create_ok=False,
    )
    store = blockstore_factory(config, postgresql_pool=pg_pool)
    assert isinstance(store, RAID5BlockStoreComponent)


@pytest.mark.parametrize("node_count", [0, 1, 2])
def test_blockstore_factory_raid5_insufficient_nodes(node_count: int) -> None:
    config = RAID5BlockStoreConfig(
        blockstores=[DisabledBlockStoreConfig() for _ in range(node_count)],
        partial_create_ok=False,
    )
    with pytest.raises(ValueError, match="RAID5 block store needs at least 3 nodes"):
        blockstore_factory(config)


def test_blockstore_factory_raid5_too_much_nodes() -> None:
    config = RAID5BlockStoreConfig(
        blockstores=[DisabledBlockStoreConfig() for _ in range(257)],
        partial_create_ok=False,
    )
    with pytest.raises(ValueError, match="RAID5 block store supports at most 256 nodes"):
        blockstore_factory(config)


def test_blockstore_factory_unknown_config() -> None:
    class UnknownBlockStoreConfig(BaseBlockStoreConfig):
        pass

    with pytest.raises(ValueError, match="Unknown block store configuration"):
        blockstore_factory(UnknownBlockStoreConfig())
