# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from parsec._parsec import (
    SequesterPrivateKeyDer,
    SequesterServiceID,
    SequesterSigningKeyDer,
    SequesterVerifyKeyDer,
    testbed,
)
from parsec.cli import cli
from parsec.cli.sequester_create import (
    SEQUESTER_SERVICE_CERTIFICATE_PEM_FOOTER,
    SEQUESTER_SERVICE_CERTIFICATE_PEM_HEADER,
    _load_sequester_service_certificate_pem,
)
from parsec.cli.sequester_revoke import (
    SEQUESTER_SERVICE_REVOCATION_CERTIFICATE_PEM_FOOTER,
    SEQUESTER_SERVICE_REVOCATION_CERTIFICATE_PEM_HEADER,
)

ORG = "SequesteredOrgTemplate"
# Use the `sequestered` testbed template: it contains 2 sequester services,
# `Sequester Service 1` (revoked) and `Sequester Service 2` (active)
COMMON_ARGS = f"--db MOCKED --with-testbed sequestered --organization {ORG}"


def _get_sequester_authority_keys() -> tuple[SequesterSigningKeyDer, SequesterVerifyKeyDer]:
    template = testbed.test_get_testbed_template("sequestered")
    assert template is not None
    event = template.events[0]
    assert isinstance(event, testbed.TestbedEventBootstrapOrganization)
    assert event.sequester_authority_signing_key is not None
    assert event.sequester_authority_verify_key is not None
    return event.sequester_authority_signing_key, event.sequester_authority_verify_key


def _get_template_service_ids() -> dict[str, SequesterServiceID]:
    template = testbed.test_get_testbed_template("sequestered")
    assert template is not None
    service_ids = {}
    for event in template.events:
        if isinstance(event, testbed.TestbedEventNewSequesterService):
            service_ids[event.label] = event.id
    assert len(service_ids) == 2
    return service_ids


@pytest.fixture
def sequester_key_files(tmp_path: Path) -> tuple[Path, Path]:
    """Write in temporary files the sequester authority key and a new service public key."""
    authority_key_path = tmp_path / "authority_signing_key.pem"
    authority_key_path.write_text(_get_sequester_authority_keys()[0].dump_pem())
    _, service_public_key = SequesterPrivateKeyDer.generate_pair(1024)
    service_public_key_path = tmp_path / "service_public_key.pem"
    service_public_key_path.write_text(service_public_key.dump_pem())
    return authority_key_path, service_public_key_path


def _cli_generate_service_certificate(
    runner: CliRunner,
    authority_key_path: Path,
    service_public_key_path: Path,
    certificate_path: Path,
) -> None:
    """Generate a sequester service certificate using the `generate_service_certificate` CLI command."""
    result = runner.invoke(
        cli,
        "sequester generate_service_certificate"
        f" --service-label MyService --service-public-key {service_public_key_path}"
        f" --authority-private-key {authority_key_path} {certificate_path}",
    )
    assert result.exit_code == 0, result.output


def _cli_generate_service_revocation_certificate(
    runner: CliRunner,
    authority_key_path: Path,
    service_id: SequesterServiceID,
    certificate_path: Path,
) -> None:
    """Generate a sequester service revocation certificate using the `generate_service_revocation_certificate` CLI command."""
    result = runner.invoke(
        cli,
        "sequester generate_service_revocation_certificate"
        f" --service-id {service_id.hex} --authority-private-key {authority_key_path}"
        f" {certificate_path}",
    )
    assert result.exit_code == 0, result.output


def test_list_services_ok() -> None:
    runner = CliRunner()

    result = runner.invoke(cli, f"sequester list_services {COMMON_ARGS}")
    assert result.exit_code == 0, result.output
    assert "Found 2 sequester service(s)" in result.output
    assert "Sequester Service 1" in result.output
    assert "Sequester Service 2" in result.output
    # Only `Sequester Service 1` is revoked
    assert result.output.count("Revoked on:") == 1


def test_list_services_organization_not_found() -> None:
    runner = CliRunner()

    result = runner.invoke(
        cli,
        "sequester list_services --db MOCKED --with-testbed sequestered --organization Unknown",
    )
    assert result.exit_code == 1
    assert "Organization doesn't exist" in result.output


def test_list_services_not_sequestered_organization() -> None:
    runner = CliRunner()

    result = runner.invoke(
        cli,
        "sequester list_services --db MOCKED --with-testbed coolorg --organization CoolorgOrgTemplate",
    )
    assert result.exit_code == 1
    assert "Organization is not sequestered" in result.output


def test_generate_service_certificate_ok(sequester_key_files: tuple[Path, Path]) -> None:
    authority_key_path, service_public_key_path = sequester_key_files
    runner = CliRunner()
    certificate_path = service_public_key_path.parent / "certificate.pem"

    _cli_generate_service_certificate(
        runner, authority_key_path, service_public_key_path, certificate_path
    )

    # The generated certificate is signed by the sequester authority key
    pem_content = certificate_path.read_text()
    assert pem_content.startswith(SEQUESTER_SERVICE_CERTIFICATE_PEM_HEADER)
    assert SEQUESTER_SERVICE_CERTIFICATE_PEM_FOOTER in pem_content
    certificate, _ = _load_sequester_service_certificate_pem(
        pem=pem_content,
        authority_verify_key=_get_sequester_authority_keys()[1],
    )
    assert certificate.service_label == "MyService"


def test_generate_service_certificate_invalid_key_file(tmp_path: Path) -> None:
    authority_key_path = tmp_path / "authority_signing_key.pem"
    authority_key_path.write_text(_get_sequester_authority_keys()[0].dump_pem())
    invalid_public_key_path = tmp_path / "invalid_public_key.pem"
    invalid_public_key_path.write_text("not a PEM file")
    runner = CliRunner()

    result = runner.invoke(
        cli,
        "sequester generate_service_certificate"
        f" --service-label MyService --service-public-key {invalid_public_key_path}"
        f" --authority-private-key {authority_key_path} {tmp_path / 'certificate.pem'}",
    )
    assert result.exit_code == 1
    assert "Error: " in result.output


def test_create_service_ok(tmp_path: Path, sequester_key_files: tuple[Path, Path]) -> None:
    authority_key_path, service_public_key_path = sequester_key_files
    certificate_path = tmp_path / "certificate.pem"
    runner = CliRunner()

    _cli_generate_service_certificate(
        runner, authority_key_path, service_public_key_path, certificate_path
    )

    result = runner.invoke(
        cli,
        f"sequester create_service {COMMON_ARGS} --service-certificate {certificate_path}",
    )
    assert result.exit_code == 0, result.output
    assert "Service created" in result.output


def test_create_service_invalid_certificate(
    tmp_path: Path, sequester_key_files: tuple[Path, Path]
) -> None:
    _, service_public_key_path = sequester_key_files
    # The certificate is signed by a key that is not the organization sequester authority
    invalid_authority_key, _ = SequesterSigningKeyDer.generate_pair(1024)
    invalid_authority_key_path = tmp_path / "invalid_authority_signing_key.pem"
    invalid_authority_key_path.write_text(invalid_authority_key.dump_pem())
    certificate_path = tmp_path / "certificate.pem"
    runner = CliRunner()

    _cli_generate_service_certificate(
        runner, invalid_authority_key_path, service_public_key_path, certificate_path
    )

    result = runner.invoke(
        cli,
        f"sequester create_service {COMMON_ARGS} --service-certificate {certificate_path}",
    )
    assert result.exit_code == 1
    assert "Not a valid Parsec sequester service certificate PEM file" in result.output
    assert "invalid body" in result.output


def test_create_service_organization_not_found(
    tmp_path: Path, sequester_key_files: tuple[Path, Path]
) -> None:
    authority_key_path, service_public_key_path = sequester_key_files
    certificate_path = tmp_path / "certificate.pem"
    runner = CliRunner()

    _cli_generate_service_certificate(
        runner, authority_key_path, service_public_key_path, certificate_path
    )

    result = runner.invoke(
        cli,
        f"sequester create_service --db MOCKED --with-testbed sequestered --organization Unknown"
        f" --service-certificate {certificate_path}",
    )
    assert result.exit_code == 1
    assert "Organization doesn't exist" in result.output


def test_create_service_not_sequestered_organization(
    tmp_path: Path, sequester_key_files: tuple[Path, Path]
) -> None:
    authority_key_path, service_public_key_path = sequester_key_files
    certificate_path = tmp_path / "certificate.pem"
    runner = CliRunner()

    _cli_generate_service_certificate(
        runner, authority_key_path, service_public_key_path, certificate_path
    )

    result = runner.invoke(
        cli,
        "sequester create_service --db MOCKED --with-testbed coolorg"
        f" --organization CoolorgOrgTemplate --service-certificate {certificate_path}",
    )
    assert result.exit_code == 1
    assert "Organization is not sequestered" in result.output


def test_generate_service_revocation_certificate_ok(
    tmp_path: Path, sequester_key_files: tuple[Path, Path]
) -> None:
    authority_key_path, _ = sequester_key_files
    service_id = _get_template_service_ids()["Sequester Service 2"]
    revocation_certificate_path = tmp_path / "revocation_certificate.pem"
    runner = CliRunner()

    _cli_generate_service_revocation_certificate(
        runner, authority_key_path, service_id, revocation_certificate_path
    )

    # Sanity check of the generated PEM file
    pem_content = revocation_certificate_path.read_text()
    assert pem_content.startswith(SEQUESTER_SERVICE_REVOCATION_CERTIFICATE_PEM_HEADER)
    assert SEQUESTER_SERVICE_REVOCATION_CERTIFICATE_PEM_FOOTER in pem_content


def test_revoke_service_ok(tmp_path: Path, sequester_key_files: tuple[Path, Path]) -> None:
    authority_key_path, _ = sequester_key_files
    service_id = _get_template_service_ids()["Sequester Service 2"]
    revocation_certificate_path = tmp_path / "revocation_certificate.pem"
    runner = CliRunner()

    _cli_generate_service_revocation_certificate(
        runner, authority_key_path, service_id, revocation_certificate_path
    )

    result = runner.invoke(
        cli,
        f"sequester revoke_service {COMMON_ARGS}"
        f" --service-revocation-certificate {revocation_certificate_path}",
    )
    assert result.exit_code == 0, result.output
    assert "Service revoked" in result.output


def test_revoke_service_already_revoked(
    tmp_path: Path, sequester_key_files: tuple[Path, Path]
) -> None:
    authority_key_path, _ = sequester_key_files
    # `Sequester Service 1` is already revoked in the testbed template
    service_id = _get_template_service_ids()["Sequester Service 1"]
    revocation_certificate_path = tmp_path / "revocation_certificate.pem"
    runner = CliRunner()

    _cli_generate_service_revocation_certificate(
        runner, authority_key_path, service_id, revocation_certificate_path
    )

    result = runner.invoke(
        cli,
        f"sequester revoke_service {COMMON_ARGS}"
        f" --service-revocation-certificate {revocation_certificate_path}",
    )
    assert result.exit_code == 1
    assert "Sequester service already revoked" in result.output


def test_revoke_service_not_found(tmp_path: Path, sequester_key_files: tuple[Path, Path]) -> None:
    authority_key_path, _ = sequester_key_files
    unknown_service_id = SequesterServiceID.new()
    revocation_certificate_path = tmp_path / "revocation_certificate.pem"
    runner = CliRunner()

    _cli_generate_service_revocation_certificate(
        runner, authority_key_path, unknown_service_id, revocation_certificate_path
    )

    result = runner.invoke(
        cli,
        f"sequester revoke_service {COMMON_ARGS}"
        f" --service-revocation-certificate {revocation_certificate_path}",
    )
    assert result.exit_code == 1
    assert "Sequester service not found" in result.output
