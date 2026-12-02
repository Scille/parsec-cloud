// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use libparsec_client_connection::ConnectionError;
use libparsec_types::prelude::*;

use crate::{
    certif::{InvalidCertificateError, InvalidKeysBundleError, InvalidManifestError},
    workspace::WorkspaceOps,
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
    let _ = (ops, entry_id);
    todo!()
}
