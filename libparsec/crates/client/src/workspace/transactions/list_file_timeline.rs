// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use libparsec_client_connection::ConnectionError;
use libparsec_types::prelude::*;

use crate::{
    certif::{InvalidCertificateError, InvalidKeysBundleError, InvalidManifestError},
    server_fetch::{
        ServerFetchManifestError, ServerFetchVersionsManifestError, VLOB_READ_BATCH_MAX_ITEMS,
        server_fetch_child_manifest, server_fetch_manifest_versions,
    },
    workspace::{WorkspaceOps, store::GetManifestError},
};

/// An event in the history of a file, as returned by `WorkspaceOps::list_file_timeline`.
///
/// A file is identified by its entry ID, however importing a file (or saving it
/// atomically from an application through the mountpoint) replaces the entry by
/// a new one with the same name. Hence the timeline follows those replacements
/// and can contain entries with different `entry_id`.
///
/// Renames are not part of the timeline (the name is stored in the parent folder
/// manifest, not in the file manifest).
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FileTimelineEntry {
    /// First version of the oldest entry in the replacement chain.
    Created {
        /// When this version was synced (i.e. the manifest timestamp).
        timestamp: DateTime,
        author: DeviceID,
        entry_id: VlobID,
        version: VersionInt,
        /// When the change was made on the author's device.
        updated: DateTime,
        size: SizeInt,
    },
    /// The entry took the place of another entry with the same name (typically
    /// a file imported with the "replace" policy).
    ///
    /// `timestamp`, `author` and `updated` come from the parent folder manifest
    /// version that did the replacement, `version` and `size` are those of the
    /// new entry at that time.
    Replaced {
        timestamp: DateTime,
        author: DeviceID,
        entry_id: VlobID,
        version: VersionInt,
        updated: DateTime,
        size: SizeInt,
        previous_entry_id: VlobID,
        previous_size: SizeInt,
    },
    /// A new version of the file manifest has been synced.
    ///
    /// Both `previous_size` and `previous_parent` can be `None` (e.g. the file has
    /// been saved with identical content), or both can be `Some` (content modified
    /// and moved before the sync occurred).
    Modified {
        timestamp: DateTime,
        author: DeviceID,
        entry_id: VlobID,
        version: VersionInt,
        updated: DateTime,
        size: SizeInt,
        /// Set if the content of the file has changed
        previous_size: Option<SizeInt>,
        /// Set if the file has been moved to another folder
        previous_parent: Option<VlobID>,
    },
}

#[derive(Debug, thiserror::Error)]
pub enum WorkspaceListFileTimelineError {
    #[error("Cannot communicate with the server: {0}")]
    Offline(#[from] ConnectionError),
    #[error("Component has stopped")]
    Stopped,
    #[error("Entry doesn't exist")]
    EntryNotFound,
    #[error("Entry is a folder")]
    EntryIsFolder,
    #[error("Not allowed to access this realm")]
    NoRealmAccess,
    #[error("The workspace's realm has been deleted on the server")]
    RealmDeleted,
    #[error(transparent)]
    InvalidKeysBundle(#[from] Box<InvalidKeysBundleError>),
    #[error(transparent)]
    InvalidCertificate(#[from] Box<InvalidCertificateError>),
    #[error(transparent)]
    InvalidManifest(#[from] Box<InvalidManifestError>),
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

/// List the synced history of a file, ordered by timestamp (oldest first).
///
/// Returns an empty list if the file has never been synced. Any manifest that
/// cannot be fetched or validated makes the whole call fail: we never return
/// a partial timeline.
pub(crate) async fn list_file_timeline(
    ops: &WorkspaceOps,
    entry_id: VlobID,
) -> Result<Vec<FileTimelineEntry>, WorkspaceListFileTimelineError> {
    // 1) Local checks: is it a file, and has it ever been synced?
    //
    // `get_manifest` only reaches the server if the entry is not in the local
    // storage, so folders and placeholders are handled without any request.

    let local_manifest = ops
        .store
        .get_manifest(entry_id)
        .await
        .map_err(|err| match err {
            GetManifestError::Offline(e) => WorkspaceListFileTimelineError::Offline(e),
            GetManifestError::Stopped => WorkspaceListFileTimelineError::Stopped,
            GetManifestError::EntryNotFound => WorkspaceListFileTimelineError::EntryNotFound,
            GetManifestError::NoRealmAccess => WorkspaceListFileTimelineError::NoRealmAccess,
            GetManifestError::RealmDeleted => WorkspaceListFileTimelineError::RealmDeleted,
            GetManifestError::InvalidKeysBundle(err) => {
                WorkspaceListFileTimelineError::InvalidKeysBundle(err)
            }
            GetManifestError::InvalidCertificate(err) => {
                WorkspaceListFileTimelineError::InvalidCertificate(err)
            }
            GetManifestError::InvalidManifest(err) => {
                WorkspaceListFileTimelineError::InvalidManifest(err)
            }
            GetManifestError::Internal(err) => err.context("cannot get manifest").into(),
        })?;

    let local_manifest = match local_manifest {
        ArcLocalChildManifest::File(manifest) => manifest,
        // Note the workspace root is always in the cache as a folder
        ArcLocalChildManifest::Folder(_) => {
            return Err(WorkspaceListFileTimelineError::EntryIsFolder);
        }
    };

    // Version 0 means the file has never been synced, hence it has no history
    // on the server.
    if local_manifest.base.version == 0 {
        return Ok(vec![]);
    }

    // 2) Get the latest version from the server
    //
    // The local manifest may be outdated (i.e. the server knows more recent
    // versions that haven't been fetched by the inbound sync yet), and the
    // timeline must contain everything that has been synced.

    let latest = server_fetch_child_manifest(
        &ops.cmds,
        &ops.certificates_ops,
        ops.realm_id,
        entry_id,
        None,
    )
    .await
    .map_err(map_server_fetch_manifest_error)?;

    let latest = match latest {
        ChildManifest::File(manifest) => manifest,
        // An entry cannot change its type, our local storage says it's a file
        ChildManifest::Folder(_) => {
            return Err(anyhow::anyhow!(
                "Entry {entry_id} is a file locally but a folder on the server"
            )
            .into());
        }
    };

    // 3) Fetch all the versions of the file

    let versions = fetch_file_versions(ops, latest).await?;

    // TODO: steps 4 & 5, find the entry replaced by this one (if any) and
    // prepend its history (recursively), with a `Replaced` entry at the junction.

    // 4) Build the timeline

    let mut timeline = Vec::with_capacity(versions.len());
    let mut versions = versions.iter();
    if let Some(first) = versions.next() {
        timeline.push(created_entry(first));
        let mut previous = first;
        for current in versions {
            timeline.push(modified_entry(previous, current));
            previous = current;
        }
    }

    Ok(timeline)
}

/// Fetch all the versions of a file (i.e. `1..=latest.version`), ordered by version.
///
/// `latest` is the latest version (already fetched by the caller), so it is not
/// fetched again.
///
/// Note `latest.version` comes from the server, so nothing is allocated based on
/// it: versions are requested chunk by chunk, and we stop at the first error
/// (e.g. a version the server doesn't have).
async fn fetch_file_versions(
    ops: &WorkspaceOps,
    latest: FileManifest,
) -> Result<Vec<FileManifest>, WorkspaceListFileTimelineError> {
    let entry_id = latest.id;
    let mut versions = vec![];

    // `1..latest.version` since the latest version is already known
    let mut chunk_start: VersionInt = 1;
    while chunk_start < latest.version {
        let chunk_end = chunk_start
            .saturating_add(VLOB_READ_BATCH_MAX_ITEMS as VersionInt)
            .min(latest.version);
        let chunk: Vec<VersionInt> = (chunk_start..chunk_end).collect();
        chunk_start = chunk_end;

        let manifests = server_fetch_manifest_versions(
            &ops.cmds,
            &ops.certificates_ops,
            ops.realm_id,
            entry_id,
            &chunk,
        )
        .await
        .map_err(map_server_fetch_versions_manifest_error)?;

        for manifest in manifests {
            match manifest {
                ChildManifest::File(manifest) => versions.push(manifest),
                // An entry cannot change its type
                ChildManifest::Folder(manifest) => {
                    return Err(anyhow::anyhow!(
                        "Version {} of file {entry_id} is a folder",
                        manifest.version
                    )
                    .into());
                }
            }
        }
    }

    versions.push(latest);

    Ok(versions)
}

fn created_entry(manifest: &FileManifest) -> FileTimelineEntry {
    FileTimelineEntry::Created {
        timestamp: manifest.timestamp,
        author: manifest.author,
        entry_id: manifest.id,
        version: manifest.version,
        updated: manifest.updated,
        size: manifest.size,
    }
}

fn modified_entry(previous: &FileManifest, current: &FileManifest) -> FileTimelineEntry {
    // Blocks are compared (and not only the size) to detect modifications that
    // keep the same size. The size is also compared since blocks full of zeros
    // are omitted, so extending a file with zeros only changes its size.
    let content_changed = previous.blocks != current.blocks || previous.size != current.size;
    let moved = previous.parent != current.parent;

    FileTimelineEntry::Modified {
        timestamp: current.timestamp,
        author: current.author,
        entry_id: current.id,
        version: current.version,
        updated: current.updated,
        size: current.size,
        previous_size: content_changed.then_some(previous.size),
        previous_parent: moved.then_some(previous.parent),
    }
}

fn map_server_fetch_manifest_error(
    err: ServerFetchManifestError,
) -> WorkspaceListFileTimelineError {
    match err {
        ServerFetchManifestError::Offline(e) => WorkspaceListFileTimelineError::Offline(e),
        ServerFetchManifestError::Stopped => WorkspaceListFileTimelineError::Stopped,
        ServerFetchManifestError::NoRealmAccess => WorkspaceListFileTimelineError::NoRealmAccess,
        ServerFetchManifestError::RealmDeleted => WorkspaceListFileTimelineError::RealmDeleted,
        ServerFetchManifestError::InvalidKeysBundle(err) => {
            WorkspaceListFileTimelineError::InvalidKeysBundle(err)
        }
        ServerFetchManifestError::InvalidCertificate(err) => {
            WorkspaceListFileTimelineError::InvalidCertificate(err)
        }
        ServerFetchManifestError::InvalidManifest(err) => {
            WorkspaceListFileTimelineError::InvalidManifest(err)
        }
        // We only fetch entries we know have been synced (i.e. version > 0
        // locally), so the server not knowing them is not expected.
        err
        @ (ServerFetchManifestError::VlobNotFound | ServerFetchManifestError::RealmNotFound) => {
            anyhow::anyhow!("Synced entry unknown to the server: {err}").into()
        }
        ServerFetchManifestError::Internal(err) => err.context("cannot fetch from server").into(),
    }
}

fn map_server_fetch_versions_manifest_error(
    err: ServerFetchVersionsManifestError,
) -> WorkspaceListFileTimelineError {
    match err {
        ServerFetchVersionsManifestError::Offline(e) => WorkspaceListFileTimelineError::Offline(e),
        ServerFetchVersionsManifestError::Stopped => WorkspaceListFileTimelineError::Stopped,
        ServerFetchVersionsManifestError::NoRealmAccess => {
            WorkspaceListFileTimelineError::NoRealmAccess
        }
        ServerFetchVersionsManifestError::RealmDeleted => {
            WorkspaceListFileTimelineError::RealmDeleted
        }
        ServerFetchVersionsManifestError::InvalidKeysBundle(err) => {
            WorkspaceListFileTimelineError::InvalidKeysBundle(err)
        }
        ServerFetchVersionsManifestError::InvalidCertificate(err) => {
            WorkspaceListFileTimelineError::InvalidCertificate(err)
        }
        ServerFetchVersionsManifestError::InvalidManifest(err) => {
            WorkspaceListFileTimelineError::InvalidManifest(err)
        }
        // We already got this entry from the server, so its realm exists
        err @ ServerFetchVersionsManifestError::RealmNotFound => {
            anyhow::anyhow!("Realm unknown to the server: {err}").into()
        }
        ServerFetchVersionsManifestError::Internal(err) => {
            err.context("cannot fetch versions from server").into()
        }
    }
}
