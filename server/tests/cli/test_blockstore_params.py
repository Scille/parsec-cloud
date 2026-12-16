# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

import pytest
from click import BadParameter

from parsec.cli.options import _parse_blockstore_param
from parsec.config import (
    MockedBlockStoreConfig,
    PostgreSQLBlockStoreConfig,
    S3BlockStoreConfig,
    SWIFTBlockStoreConfig,
)


def test_parse_mocked() -> None:
    config = _parse_blockstore_param("MOCKED")
    assert config == MockedBlockStoreConfig()


def test_parse_postgresql() -> None:
    config = _parse_blockstore_param("POSTGRESQL")
    assert config == PostgreSQLBlockStoreConfig()


def test_parse_s3() -> None:
    config = _parse_blockstore_param("s3:s3.example.com:region1:bucketA:key123:S3cr3t")
    assert config == S3BlockStoreConfig(
        s3_endpoint_url="https://s3.example.com",
        s3_region="region1",
        s3_bucket="bucketA",
        s3_key="key123",
        s3_secret="S3cr3t",
    )


def test_parse_s3_with_default_endpoint() -> None:
    config = _parse_blockstore_param("s3::region1:bucketA:key123:S3cr3t")
    assert config == S3BlockStoreConfig(
        s3_endpoint_url=None,
        s3_region="region1",
        s3_bucket="bucketA",
        s3_key="key123",
        s3_secret="S3cr3t",
    )


def test_parse_s3_with_custom_url_scheme() -> None:
    config = _parse_blockstore_param(
        "s3:http\\://s3.example.com:region1:bucketA:key123:\\:S3cr3t\\\\"
    )
    assert config == S3BlockStoreConfig(
        s3_endpoint_url="http://s3.example.com",
        s3_region="region1",
        s3_bucket="bucketA",
        s3_key="key123",
        s3_secret=":S3cr3t\\",  # Also test escaping in password
    )


def test_parse_swift() -> None:
    config = _parse_blockstore_param("swift:swift.example.com:tenant2:containerB:user123:S3cr3t")
    assert config == SWIFTBlockStoreConfig(
        swift_authurl="https://swift.example.com",
        swift_tenant="tenant2",
        swift_container="containerB",
        swift_user="user123",
        swift_password="S3cr3t",
    )


def test_parse_swift_custom_url_scheme() -> None:
    config = _parse_blockstore_param(
        "swift:http\\://swift.example.com:tenant2:containerB:user123:\\:S3cr3t\\\\"
    )
    assert config == SWIFTBlockStoreConfig(
        swift_authurl="http://swift.example.com",
        swift_tenant="tenant2",
        swift_container="containerB",
        swift_user="user123",
        swift_password=":S3cr3t\\",  # Also test escaping in password
    )


@pytest.mark.parametrize(
    "param",
    [
        "foo",  # Unknown type
        "s3:",  # Too few parts
        "s3:s3.example.com:region1:bucketA:key123:S3cr3t:dummy",  # Too much parts
    ],
)
def test_bad_single_param(param: str) -> None:
    with pytest.raises(BadParameter):
        _parse_blockstore_param(param)
