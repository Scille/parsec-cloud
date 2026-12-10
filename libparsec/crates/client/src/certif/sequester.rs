// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use super::CertificateOps;
pub type CertifIsOrganizationSequesteredError = super::store::CertifStoreError;

pub(super) async fn is_organization_sequestered(
    ops: &CertificateOps,
) -> Result<bool, CertifIsOrganizationSequesteredError> {
    ops.store
        .for_read(async |store| store.get_sequester_authority_certificate().await)
        .await?
        .map_err(|err| err.into())
        .map(|v| v.is_some())
}
