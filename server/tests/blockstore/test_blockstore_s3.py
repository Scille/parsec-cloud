# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from io import BytesIO
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import BotoCoreError, ClientError

from parsec._parsec import BlockID, OrganizationID
from parsec.components.blockstore import (
    BlockStoreCreateBadOutcome,
    BlockStoreReadBadOutcome,
)
from parsec.components.s3_blockstore import S3BlockStoreComponent, build_s3_slug


@pytest.fixture
def s3_mocks(monkeypatch: pytest.MonkeyPatch) -> tuple[MagicMock, MagicMock, MagicMock]:
    mock_session = MagicMock()
    mock_client = MagicMock()
    mock_resource = MagicMock()
    mock_bucket = MagicMock()

    mock_session.client.return_value = mock_client
    mock_session.resource.return_value = mock_resource
    mock_resource.Bucket.return_value = mock_bucket

    monkeypatch.setattr("boto3.Session", MagicMock(return_value=mock_session))
    return mock_client, mock_bucket, mock_session


@pytest.fixture
def s3_store(s3_mocks: tuple[MagicMock, MagicMock, MagicMock]) -> S3BlockStoreComponent:
    return S3BlockStoreComponent(
        s3_region="eu-west-3",
        s3_bucket="parsec-test-bucket",
        s3_key="test-key",
        s3_secret="test-secret",
        s3_endpoint_url="https://custom.local",
    )


def test_build_s3_slug() -> None:
    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    slug = build_s3_slug(org_id, block_id)
    assert slug == f"CoolOrg/{block_id.hyphenated}"


def test_s3_init_checks_bucket(
    s3_mocks: tuple[MagicMock, MagicMock, MagicMock],
    s3_store: S3BlockStoreComponent,
) -> None:
    mock_client, _, _ = s3_mocks
    mock_client.head_bucket.assert_called_once_with(Bucket="parsec-test-bucket")


async def test_s3_create_ok(
    s3_store: S3BlockStoreComponent,
    s3_mocks: tuple[MagicMock, MagicMock, MagicMock],
) -> None:
    _, mock_bucket, _ = s3_mocks
    mock_object = MagicMock()
    mock_bucket.Object.return_value = mock_object

    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()
    payload = b"encrypted-block-data"

    res = await s3_store.create(org_id, block_id, payload)

    assert res is None
    expected_slug = build_s3_slug(org_id, block_id)
    mock_bucket.Object.assert_called_once_with(expected_slug)
    mock_object.put.assert_called_once_with(Body=payload)


@pytest.mark.parametrize(
    "exc",
    [
        ClientError({"Error": {"Code": "500", "Message": "Internal Error"}}, "PutObject"),
        BotoCoreError(),
    ],
)
async def test_s3_create_unavailable(
    s3_store: S3BlockStoreComponent,
    s3_mocks: tuple[MagicMock, MagicMock, MagicMock],
    exc: Exception,
) -> None:
    _, mock_bucket, _ = s3_mocks
    mock_object = MagicMock()
    mock_object.put.side_effect = exc
    mock_bucket.Object.return_value = mock_object

    res = await s3_store.create(OrganizationID("CoolOrg"), BlockID.new(), b"data")

    assert res == BlockStoreCreateBadOutcome.STORE_UNAVAILABLE


async def test_s3_read_ok(
    s3_store: S3BlockStoreComponent,
    s3_mocks: tuple[MagicMock, MagicMock, MagicMock],
) -> None:
    _, mock_bucket, _ = s3_mocks
    mock_object = MagicMock()
    expected_data = b"encrypted-block-data"
    mock_object.get.return_value = {"Body": BytesIO(expected_data)}
    mock_bucket.Object.return_value = mock_object

    org_id = OrganizationID("CoolOrg")
    block_id = BlockID.new()

    res = await s3_store.read(org_id, block_id)

    assert res == expected_data
    expected_slug = build_s3_slug(org_id, block_id)
    mock_bucket.Object.assert_called_once_with(expected_slug)
    mock_object.get.assert_called_once_with()


@pytest.mark.parametrize(
    "exc",
    [
        ClientError({"Error": {"Code": "NoSuchKey", "Message": "Not Found"}}, "GetObject"),
        BotoCoreError(),
    ],
)
async def test_s3_read_unavailable(
    s3_store: S3BlockStoreComponent,
    s3_mocks: tuple[MagicMock, MagicMock, MagicMock],
    exc: Exception,
) -> None:
    _, mock_bucket, _ = s3_mocks
    mock_object = MagicMock()
    mock_object.get.side_effect = exc
    mock_bucket.Object.return_value = mock_object

    res = await s3_store.read(OrganizationID("CoolOrg"), BlockID.new())

    assert res == BlockStoreReadBadOutcome.STORE_UNAVAILABLE


async def test_s3_wipe_organization_data(
    s3_store: S3BlockStoreComponent,
    s3_mocks: tuple[MagicMock, MagicMock, MagicMock],
) -> None:
    _, mock_bucket, _ = s3_mocks
    mock_filtered = MagicMock()
    mock_bucket.object_versions.filter.return_value = mock_filtered

    org_id = OrganizationID("CoolOrg")
    await s3_store.wipe_organization_data(org_id)

    mock_bucket.object_versions.filter.assert_called_once_with(Prefix=f"{org_id}/")
    mock_filtered.delete.assert_called_once_with()
