// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use std::collections::HashSet;

use libparsec_client_connection::{
    AuthenticatedCmds, ConnectionError, protocol::authenticated_cmds,
};
use libparsec_types::prelude::*;

use crate::{
    CertifValidateBlockError, InvalidBlockAccessError,
    certif::{
        CertifValidateManifestError, CertificateOps, InvalidCertificateError,
        InvalidKeysBundleError, InvalidManifestError,
    },
};

#[derive(Debug, thiserror::Error)]
pub(crate) enum ServerFetchManifestError {
    #[error("Component has stopped")]
    Stopped,
    #[error("Cannot communicate with the server: {0}")]
    Offline(#[from] ConnectionError),
    #[error("The manifest's realm doesn't exist on the server")]
    RealmNotFound,
    #[error("The workspace's realm has been deleted on the server")]
    RealmDeleted,
    #[error("This manifest doesn't exist on the server")]
    VlobNotFound,
    #[error("Not allowed to access this realm")]
    NoRealmAccess,
    #[error(transparent)]
    InvalidKeysBundle(#[from] Box<InvalidKeysBundleError>),
    #[error(transparent)]
    InvalidCertificate(#[from] Box<InvalidCertificateError>),
    #[error(transparent)]
    InvalidManifest(#[from] Box<InvalidManifestError>),
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

/// Maximum number of vlobs the server accepts in a single `vlob_read_batch` request
/// (see `VLOB_READ_REQUEST_ITEMS_LIMIT` in the server).
pub(crate) const VLOB_READ_BATCH_MAX_ITEMS: usize = 1000;

pub(crate) async fn server_fetch_child_manifest(
    cmds: &AuthenticatedCmds,
    certificates_ops: &CertificateOps,
    realm_id: VlobID,
    vlob_id: VlobID,
    at: Option<DateTime>,
) -> Result<ChildManifest, ServerFetchManifestError> {
    let mut items = fetch_vlobs(cmds, realm_id, &[vlob_id], at).await?;
    let (_, data) = items.pop().ok_or(ServerFetchManifestError::VlobNotFound)?;
    validate_child_vlob(certificates_ops, realm_id, vlob_id, &data).await
}

/// Batch version of [`server_fetch_child_manifest`]: fetch multiple child manifests
/// using as few `vlob_read_batch` requests as possible.
pub(crate) async fn server_fetch_child_manifests(
    cmds: &AuthenticatedCmds,
    certificates_ops: &CertificateOps,
    realm_id: VlobID,
    vlob_ids: &[VlobID],
    at: Option<DateTime>,
) -> Result<Vec<(VlobID, ChildManifest)>, ServerFetchManifestError> {
    let mut manifests = Vec::with_capacity(vlob_ids.len());

    for chunk in vlob_ids.chunks(VLOB_READ_BATCH_MAX_ITEMS) {
        let items = fetch_vlobs(cmds, realm_id, chunk, at).await?;
        let requested: HashSet<&VlobID> = chunk.iter().collect();
        for (vlob_id, data) in items {
            if !requested.contains(&vlob_id) {
                continue;
            }
            match validate_child_vlob(certificates_ops, realm_id, vlob_id, &data).await {
                Ok(manifest) => manifests.push((vlob_id, manifest)),
                // Errors specific to this manifest: skip it
                Err(err) => {
                    log::warn!("Skipping child manifest {vlob_id} that cannot be validated: {err}");
                }
            }
        }
    }

    Ok(manifests)
}

async fn validate_child_vlob(
    certificates_ops: &CertificateOps,
    realm_id: VlobID,
    vlob_id: VlobID,
    data: &VlobData,
) -> Result<ChildManifest, ServerFetchManifestError> {
    certificates_ops
        .validate_child_manifest(
            data.needed_realm_certificate_timestamp,
            data.needed_common_certificate_timestamp,
            realm_id,
            data.key_index,
            vlob_id,
            data.expected_author,
            data.expected_version,
            data.expected_timestamp,
            &data.blob,
        )
        .await
        .map_err(map_validate_manifest_error)
}

fn map_validate_manifest_error(err: CertifValidateManifestError) -> ServerFetchManifestError {
    match err {
        CertifValidateManifestError::Offline(e) => ServerFetchManifestError::Offline(e),
        CertifValidateManifestError::Stopped => ServerFetchManifestError::Stopped,
        CertifValidateManifestError::NotAllowed => ServerFetchManifestError::NoRealmAccess,
        CertifValidateManifestError::RealmDeleted => ServerFetchManifestError::RealmDeleted,
        CertifValidateManifestError::InvalidManifest(err) => {
            ServerFetchManifestError::InvalidManifest(err)
        }
        CertifValidateManifestError::InvalidCertificate(err) => {
            ServerFetchManifestError::InvalidCertificate(err)
        }
        CertifValidateManifestError::InvalidKeysBundle(err) => {
            ServerFetchManifestError::InvalidKeysBundle(err)
        }
        CertifValidateManifestError::Internal(err) => err.context("Cannot validate vlob").into(),
    }
}

pub(super) async fn server_fetch_workspace_manifest(
    cmds: &AuthenticatedCmds,
    certificates_ops: &CertificateOps,
    realm_id: VlobID,
    at: Option<DateTime>,
) -> Result<FolderManifest, ServerFetchManifestError> {
    let vlob_id = realm_id; // Remember: workspace manifest's ID *is* the realm ID !
    let mut items = fetch_vlobs(cmds, realm_id, &[vlob_id], at).await?;
    let (_, data) = items.pop().ok_or(ServerFetchManifestError::VlobNotFound)?;

    certificates_ops
        .validate_workspace_manifest(
            data.needed_realm_certificate_timestamp,
            data.needed_common_certificate_timestamp,
            realm_id,
            data.key_index,
            data.expected_author,
            data.expected_version,
            data.expected_timestamp,
            &data.blob,
        )
        .await
        .map_err(map_validate_manifest_error)
}

struct VlobData {
    needed_common_certificate_timestamp: DateTime,
    needed_realm_certificate_timestamp: DateTime,
    key_index: IndexInt,
    expected_author: DeviceID,
    expected_version: VersionInt,
    expected_timestamp: DateTime,
    blob: Bytes,
}

/// Fetch multiple vlobs in a single `vlob_read_batch` request.
async fn fetch_vlobs(
    cmds: &AuthenticatedCmds,
    realm_id: VlobID,
    vlob_ids: &[VlobID],
    at: Option<DateTime>,
) -> Result<Vec<(VlobID, VlobData)>, ServerFetchManifestError> {
    use authenticated_cmds::latest::vlob_read_batch::{Rep, Req};

    let req = Req {
        realm_id,
        vlobs: vlob_ids.to_vec(),
        at,
    };

    let rep = cmds.send(req).await?;

    match rep {
        Rep::Ok { items, needed_common_certificate_timestamp, needed_realm_certificate_timestamp } => {
            let items = items
                .into_iter()
                .map(|(vlob_id, key_index, expected_author, expected_version, expected_timestamp, blob)| {
                    let data = VlobData {
                        needed_common_certificate_timestamp,
                        needed_realm_certificate_timestamp,
                        key_index,
                        expected_author,
                        expected_version,
                        expected_timestamp,
                        blob,
                    };
                    (vlob_id, data)
                })
                .collect();
            Ok(items)
        },
        // Expected errors
        Rep::AuthorNotAllowed => Err(ServerFetchManifestError::NoRealmAccess),
        Rep::RealmNotFound => Err(ServerFetchManifestError::RealmNotFound),
        Rep::RealmDeleted => Err(ServerFetchManifestError::RealmDeleted),
        // Unexpected errors :(
        rep @ (
            // We never send more items than the server's limit
            Rep::TooManyElements |
            // Don't know what to do with this status :/
            Rep::UnknownStatus { .. }
        ) => {
            Err(anyhow::anyhow!("Unexpected server response: {:?}", rep).into())
        },
    }
}

#[derive(Debug, thiserror::Error)]
pub enum ServerFetchBlockError {
    #[error("Component has stopped")]
    Stopped,
    #[error("Cannot communicate with the server: {0}")]
    Offline(#[from] ConnectionError),
    #[error("The realm's manifest doesn't exist on the server")]
    RealmNotFound,
    #[error("The workspace's realm has been deleted on the server")]
    RealmDeleted,
    #[error("The block doesn't exist on the server")]
    BlockNotFound,
    #[error("Not allowed to access this realm")]
    NoRealmAccess,
    #[error("Block access is temporary unavailable on the server")]
    ServerBlockstoreUnavailable,
    #[error(transparent)]
    InvalidBlockAccess(#[from] Box<InvalidBlockAccessError>),
    #[error(transparent)]
    InvalidKeysBundle(#[from] Box<InvalidKeysBundleError>),
    #[error(transparent)]
    InvalidCertificate(#[from] Box<InvalidCertificateError>),
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

pub(crate) async fn server_fetch_block(
    cmds: &AuthenticatedCmds,
    certificates_ops: &CertificateOps,
    realm_id: VlobID,
    manifest: &FileManifest,
    access: &BlockAccess,
) -> Result<Bytes, ServerFetchBlockError> {
    let (needed_realm_certificate_timestamp, key_index, encrypted) = {
        use authenticated_cmds::latest::block_read::{Rep, Req};

        let req = Req {
            block_id: access.id,
            realm_id,
        };

        let rep = cmds.send(req).await?;

        match rep {
            Rep::Ok {
                needed_realm_certificate_timestamp,
                key_index,
                block,
            } => Ok((needed_realm_certificate_timestamp, key_index, block)),
            // Expected errors
            Rep::StoreUnavailable => Err(ServerFetchBlockError::ServerBlockstoreUnavailable),
            Rep::AuthorNotAllowed => Err(ServerFetchBlockError::NoRealmAccess),
            Rep::RealmNotFound => Err(ServerFetchBlockError::RealmNotFound),
            Rep::RealmDeleted => Err(ServerFetchBlockError::RealmDeleted),
            Rep::BlockNotFound => Err(ServerFetchBlockError::BlockNotFound),
            // Unexpected errors :(
            rep @ Rep::UnknownStatus { .. } => {
                Err(anyhow::anyhow!("Unexpected server response: {:?}", rep).into())
            }
        }?
    };

    let data: Bytes = certificates_ops
        .validate_block(
            needed_realm_certificate_timestamp,
            realm_id,
            key_index,
            manifest,
            access,
            &encrypted,
        )
        .await
        .map_err(|err| match err {
            CertifValidateBlockError::Offline(e) => ServerFetchBlockError::Offline(e),
            CertifValidateBlockError::Stopped => ServerFetchBlockError::Stopped,
            CertifValidateBlockError::NotAllowed => ServerFetchBlockError::NoRealmAccess,
            CertifValidateBlockError::RealmDeleted => ServerFetchBlockError::RealmDeleted,
            CertifValidateBlockError::InvalidBlockAccess(err) => {
                ServerFetchBlockError::InvalidBlockAccess(err)
            }
            CertifValidateBlockError::InvalidCertificate(err) => {
                ServerFetchBlockError::InvalidCertificate(err)
            }
            CertifValidateBlockError::InvalidKeysBundle(err) => {
                ServerFetchBlockError::InvalidKeysBundle(err)
            }
            CertifValidateBlockError::Internal(err) => {
                err.context("cannot validate block from server").into()
            }
        })?
        .into();

    Ok(data)
}

#[derive(Debug, thiserror::Error)]
pub enum ServerFetchVersionsManifestError {
    #[error("Component has stopped")]
    Stopped,
    #[error("Cannot communicate with the server: {0}")]
    Offline(#[from] ConnectionError),
    #[error("The manifest's realm doesn't exist on the server")]
    RealmNotFound,
    #[error("The workspace's realm has been deleted on the server")]
    RealmDeleted,
    #[error("Not allowed to access this realm")]
    NoRealmAccess,
    #[error(transparent)]
    InvalidKeysBundle(#[from] Box<InvalidKeysBundleError>),
    #[error(transparent)]
    InvalidCertificate(#[from] Box<InvalidCertificateError>),
    #[error(transparent)]
    InvalidManifest(#[from] Box<InvalidManifestError>),
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

pub(crate) async fn server_fetch_versions_workspace_manifest(
    cmds: &AuthenticatedCmds,
    certificates_ops: &CertificateOps,
    realm_id: VlobID,
    versions: &[VersionInt],
) -> Result<Vec<FolderManifest>, ServerFetchVersionsManifestError> {
    let VlobVersionsData {
        needed_common_certificate_timestamp,
        needed_realm_certificate_timestamp,
        items,
    } = fetch_versions_vlob(
        cmds,
        realm_id,
        versions.iter().map(|version| (realm_id, *version)),
    )
    .await?;

    let mut manifests = Vec::with_capacity(items.len());
    for (_, key_index, expected_author, expected_version, expected_timestamp, blob) in items {
        let manifest = certificates_ops
            .validate_workspace_manifest(
                needed_realm_certificate_timestamp,
                needed_common_certificate_timestamp,
                realm_id,
                key_index,
                expected_author,
                expected_version,
                expected_timestamp,
                &blob,
            )
            .await
            .map_err(|err| match err {
                CertifValidateManifestError::Offline(e) => {
                    ServerFetchVersionsManifestError::Offline(e)
                }
                CertifValidateManifestError::Stopped => ServerFetchVersionsManifestError::Stopped,
                CertifValidateManifestError::NotAllowed => {
                    ServerFetchVersionsManifestError::NoRealmAccess
                }
                CertifValidateManifestError::RealmDeleted => {
                    ServerFetchVersionsManifestError::RealmDeleted
                }
                CertifValidateManifestError::InvalidManifest(err) => {
                    ServerFetchVersionsManifestError::InvalidManifest(err)
                }
                CertifValidateManifestError::InvalidCertificate(err) => {
                    ServerFetchVersionsManifestError::InvalidCertificate(err)
                }
                CertifValidateManifestError::InvalidKeysBundle(err) => {
                    ServerFetchVersionsManifestError::InvalidKeysBundle(err)
                }
                CertifValidateManifestError::Internal(err) => {
                    err.context("Cannot validate vlob").into()
                }
            })?;
        manifests.push(manifest);
    }

    Ok(manifests)
}

/// Fetch the given versions of a manifest, using as few `vlob_read_versions`
/// requests as possible.
///
/// `vlob_id` can be the realm ID (i.e. the workspace manifest), in which case it
/// is returned as a `ChildManifest::Folder`.
///
/// Unlike `server_fetch_child_manifests`, this is not best effort: all requested
/// versions must be returned by the server and be valid, otherwise an error is
/// returned. The manifests are returned in the same order as `versions`.
pub(crate) async fn server_fetch_manifest_versions(
    cmds: &AuthenticatedCmds,
    certificates_ops: &CertificateOps,
    realm_id: VlobID,
    vlob_id: VlobID,
    versions: &[VersionInt],
) -> Result<Vec<ChildManifest>, ServerFetchVersionsManifestError> {
    let mut manifests = Vec::with_capacity(versions.len());

    for chunk in versions.chunks(VLOB_READ_BATCH_MAX_ITEMS) {
        let VlobVersionsData {
            needed_common_certificate_timestamp,
            needed_realm_certificate_timestamp,
            items,
        } = fetch_versions_vlob(
            cmds,
            realm_id,
            chunk.iter().map(|version| (vlob_id, *version)),
        )
        .await?;

        // The server returns the items in the order they were requested, but omits
        // the ones it doesn't have instead of returning an error.
        if items.len() != chunk.len() {
            return Err(anyhow::anyhow!(
                "Server didn't return all requested versions of vlob {vlob_id}"
            )
            .into());
        }

        for (
            version,
            (item_vlob_id, key_index, expected_author, expected_version, expected_timestamp, blob),
        ) in chunk.iter().zip(items)
        {
            // `expected_version` comes from the server, so validation alone doesn't
            // guarantee we got the version we asked for.
            if item_vlob_id != vlob_id || expected_version != *version {
                return Err(anyhow::anyhow!(
                    "Server returned version {expected_version} of vlob {item_vlob_id}, expected version {version} of vlob {vlob_id}"
                )
                .into());
            }

            let outcome = if vlob_id == realm_id {
                certificates_ops
                    .validate_workspace_manifest(
                        needed_realm_certificate_timestamp,
                        needed_common_certificate_timestamp,
                        realm_id,
                        key_index,
                        expected_author,
                        expected_version,
                        expected_timestamp,
                        &blob,
                    )
                    .await
                    .map(ChildManifest::Folder)
            } else {
                certificates_ops
                    .validate_child_manifest(
                        needed_realm_certificate_timestamp,
                        needed_common_certificate_timestamp,
                        realm_id,
                        key_index,
                        vlob_id,
                        expected_author,
                        expected_version,
                        expected_timestamp,
                        &blob,
                    )
                    .await
            };

            let manifest = outcome.map_err(map_validate_versions_manifest_error)?;
            manifests.push(manifest);
        }
    }

    Ok(manifests)
}

fn map_validate_versions_manifest_error(
    err: CertifValidateManifestError,
) -> ServerFetchVersionsManifestError {
    match err {
        CertifValidateManifestError::Offline(e) => ServerFetchVersionsManifestError::Offline(e),
        CertifValidateManifestError::Stopped => ServerFetchVersionsManifestError::Stopped,
        CertifValidateManifestError::NotAllowed => ServerFetchVersionsManifestError::NoRealmAccess,
        CertifValidateManifestError::RealmDeleted => ServerFetchVersionsManifestError::RealmDeleted,
        CertifValidateManifestError::InvalidManifest(err) => {
            ServerFetchVersionsManifestError::InvalidManifest(err)
        }
        CertifValidateManifestError::InvalidCertificate(err) => {
            ServerFetchVersionsManifestError::InvalidCertificate(err)
        }
        CertifValidateManifestError::InvalidKeysBundle(err) => {
            ServerFetchVersionsManifestError::InvalidKeysBundle(err)
        }
        CertifValidateManifestError::Internal(err) => err.context("Cannot validate vlob").into(),
    }
}

struct VlobVersionsData {
    needed_common_certificate_timestamp: DateTime,
    needed_realm_certificate_timestamp: DateTime,
    /// Taken verbatim from `vlob_read_batch`'s server response.
    ///
    /// Fields are: vlob ID, key index, author, version, created on, blob
    ///
    /// Not it would be tempting to introduce a dedicated type to improve readability
    /// here, but this is not worth it since this type is private and only used in a
    /// single place to split code into two functions (so no matter what we will have
    /// a loop dealing with this tuple type).
    items: Vec<(VlobID, IndexInt, DeviceID, VersionInt, DateTime, Bytes)>,
}

async fn fetch_versions_vlob(
    cmds: &AuthenticatedCmds,
    realm_id: VlobID,
    items: impl Iterator<Item = (VlobID, VersionInt)>,
) -> Result<VlobVersionsData, ServerFetchVersionsManifestError> {
    use authenticated_cmds::latest::vlob_read_versions::{Rep, Req};

    let req = Req {
        realm_id,
        items: items.collect(),
    };

    let rep = cmds.send(req).await?;

    match rep {
        Rep::Ok { needed_common_certificate_timestamp, needed_realm_certificate_timestamp, items } => {
            Ok(VlobVersionsData {
                needed_common_certificate_timestamp,
                needed_realm_certificate_timestamp,
                items,
            })
        },
        // Expected errors
        Rep::AuthorNotAllowed => Err(ServerFetchVersionsManifestError::NoRealmAccess),
        Rep::RealmNotFound => Err(ServerFetchVersionsManifestError::RealmNotFound),
        Rep::RealmDeleted => Err(ServerFetchVersionsManifestError::RealmDeleted),
        // Unexpected errors :(
        rep @ (
            // One item is too many ???? Really ????
            Rep::TooManyElements |
            // Don't know what to do with this status :/
            Rep::UnknownStatus { .. }
        ) => {
            Err(anyhow::anyhow!("Unexpected server response: {:?}", rep).into())
        },
    }
}
