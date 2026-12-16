# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import builtins
from unittest.mock import MagicMock

import pytest

from parsec.components.blockstore import BaseBlockStoreComponent, blockstore_factory
from parsec.components.memory import MemoryBlockStoreComponent
from parsec.components.postgresql.block import PGBlockStoreComponent
from parsec.components.s3_blockstore import S3BlockStoreComponent
from parsec.components.swift_blockstore import SwiftBlockStoreComponent
from parsec.config import (
    BaseBlockStoreConfig,
    DisabledBlockStoreConfig,
    MockedBlockStoreConfig,
    PostgreSQLBlockStoreConfig,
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


def test_blockstore_factory_unknown_config() -> None:
    class UnknownBlockStoreConfig(BaseBlockStoreConfig):
        pass

    with pytest.raises(ValueError, match="Unknown block store configuration"):
        blockstore_factory(UnknownBlockStoreConfig())
