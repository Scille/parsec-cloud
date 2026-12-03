// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use std::collections::{HashMap, HashSet};

use libparsec_client_connection::ConnectionError;
use libparsec_types::prelude::*;

use crate::{
    certif::{InvalidCertificateError, InvalidKeysBundleError, InvalidManifestError},
    server_fetch::{
        ServerFetchManifestError, ServerFetchVersionsManifestError, VLOB_READ_BATCH_MAX_ITEMS,
        server_fetch_child_manifest, server_fetch_child_manifests, server_fetch_manifest_versions,
        server_fetch_workspace_manifest,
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
        /// When the file was created on the author's device (the sync can
        /// occur much later).
        occurred_at: DateTime,
        size: SizeInt,
    },
    /// The entry took the place of another entry with the same name (typically
    /// a file imported with the "replace" policy).
    ///
    /// `timestamp`, `author` and `occurred_at` come from the parent folder manifest
    /// version that did the replacement, `version` and `size` are those of the
    /// new entry at that time.
    Replaced {
        timestamp: DateTime,
        author: DeviceID,
        entry_id: VlobID,
        version: VersionInt,
        occurred_at: DateTime,
        size: SizeInt,
        previous_entry_id: VlobID,
        previous_size: SizeInt,
    },
    /// A new version of the file manifest has been synced.
    ///
    /// Both `previous_size` and `moved` can be `None` (e.g. the file has been
    /// saved with identical content), or both can be `Some` (content modified
    /// and moved before the sync occurred).
    Modified {
        timestamp: DateTime,
        author: DeviceID,
        entry_id: VlobID,
        version: VersionInt,
        /// When the last change before the sync was made on the author's device.
        occurred_at: DateTime,
        size: SizeInt,
        /// Set if the content of the file has changed
        previous_size: Option<SizeInt>,
        /// Set if the file has been moved to another folder
        moved: Option<FileTimelineMove>,
    },
}

/// The folders involved in a move, see `FileTimelineEntry::Modified`.
///
/// Names are those of the folders at the time of the move. They are `None` if
/// the folder is the workspace root (it has no name of its own), or if the name
/// could not be determined (e.g. the folder was not known to the server yet):
/// they are only there for display, so this doesn't make the whole timeline fail.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FileTimelineMove {
    pub previous_parent: VlobID,
    pub previous_parent_name: Option<EntryName>,
    pub parent: VlobID,
    pub parent_name: Option<EntryName>,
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

    // 4) Follow the replacements back to the oldest entry
    //
    // Each link of the chain is an entry with the versions that are part of
    // the file's history, and the replacement that made it take the place of
    // the previous entry (`None` for the oldest entry).

    let mut chain = vec![];
    let mut visited = HashSet::from([entry_id]);
    let mut current = versions;
    loop {
        let mut replacement = find_replacement(ops, &current).await?;

        let previous_versions = match &replacement {
            None => None,
            Some(replacement) => {
                // Should not occur with a valid history (an entry cannot replace
                // itself), but the server is not trusted: avoid looping forever.
                if !visited.insert(replacement.previous_entry_id) {
                    return Err(anyhow::anyhow!(
                        "Entry {} appears twice in the replacement chain",
                        replacement.previous_entry_id
                    )
                    .into());
                }
                fetch_replaced_entry_versions(ops, replacement).await?
            }
        };

        let previous_versions = match (&replacement, previous_versions) {
            (Some(replacement), Some(mut previous_versions)) => {
                let at = replacement.folder.timestamp;
                // Versions of the entry made before the replacement belong to
                // another file from the user's point of view (e.g. the GUI's
                // temporary file).
                current.drain(..version_index_at(&current, at));
                // Versions of the replaced entry made after the replacement (i.e.
                // by a device not aware of it yet) are no longer part of the
                // file's history.
                previous_versions.truncate(version_index_at(&previous_versions, at) + 1);
                Some(previous_versions)
            }
            // The replaced entry is a folder: from the user's point of view, this
            // is not the history of the same file.
            (Some(_), None) => {
                replacement = None;
                None
            }
            (None, _) => None,
        };

        chain.push(ChainLink {
            versions: current,
            replacement,
        });

        match previous_versions {
            Some(previous_versions) => current = previous_versions,
            None => break,
        }
    }

    // From the oldest entry to the requested one
    chain.reverse();

    // 5) Build the timeline

    let mut timeline = vec![];
    // Last version of the previous entry in the chain
    let mut previous_entry_last: Option<&FileManifest> = None;

    for link in &chain {
        let Some((first, rest)) = link.versions.split_first() else {
            continue;
        };

        timeline.push(match (&link.replacement, previous_entry_last) {
            (Some(replacement), Some(previous)) => replaced_entry(replacement, first, previous),
            _ => created_entry(first),
        });
        let mut previous = first;
        for current in rest {
            timeline.push(modified_entry(previous, current));
            previous = current;
        }

        previous_entry_last = Some(previous);
    }

    // 6) Resolve the names of the folders involved in moves

    for entry in timeline.iter_mut() {
        if let FileTimelineEntry::Modified {
            timestamp,
            moved: Some(moved),
            ..
        } = entry
        {
            let mut names =
                fetch_folder_names(ops, &[moved.previous_parent, moved.parent], *timestamp).await?;
            moved.previous_parent_name = names.remove(&moved.previous_parent);
            moved.parent_name = names.remove(&moved.parent);
        }
    }

    Ok(timeline)
}

/// An entry of the replacement chain, see `list_file_timeline`.
struct ChainLink {
    /// The versions of the entry that are part of the file's history (i.e.
    /// between the replacements), ordered by version. Never empty.
    versions: Vec<FileManifest>,
    /// How the entry took the place of the previous one in the chain.
    replacement: Option<Replacement>,
}

/// Index of the version in effect at `timestamp` (i.e. the last version synced
/// at or before it), or `0` if all the versions have been synced after it.
fn version_index_at(versions: &[FileManifest], timestamp: DateTime) -> usize {
    versions
        .partition_point(|version| version.timestamp <= timestamp)
        .saturating_sub(1)
}

/// Fetch all the versions of the entry replaced in `replacement`.
///
/// Returns `None` if the replaced entry is a folder.
async fn fetch_replaced_entry_versions(
    ops: &WorkspaceOps,
    replacement: &Replacement,
) -> Result<Option<Vec<FileManifest>>, WorkspaceListFileTimelineError> {
    let entry_id = replacement.previous_entry_id;

    let latest = server_fetch_child_manifest(
        &ops.cmds,
        &ops.certificates_ops,
        ops.realm_id,
        entry_id,
        None,
    )
    .await
    .map_err(|err| match err {
        // The folder version references an entry unknown to the server
        ServerFetchManifestError::VlobNotFound => {
            let folder = &replacement.previous_folder;
            WorkspaceListFileTimelineError::InvalidManifest(Box::new(
                InvalidManifestError::NonExistentChild {
                    realm: ops.realm_id,
                    vlob: folder.id,
                    version: folder.version,
                    author: folder.author,
                    timestamp: folder.timestamp,
                    child: entry_id,
                },
            ))
        }
        err => map_server_fetch_manifest_error(err),
    })?;

    match latest {
        ChildManifest::File(latest) => fetch_file_versions(ops, latest).await.map(Some),
        ChildManifest::Folder(_) => Ok(None),
    }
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

/// `new` is the version of the new entry at the time of the replacement, and
/// `previous` the last version of the replaced entry.
fn replaced_entry(
    replacement: &Replacement,
    new: &FileManifest,
    previous: &FileManifest,
) -> FileTimelineEntry {
    FileTimelineEntry::Replaced {
        timestamp: replacement.folder.timestamp,
        author: replacement.folder.author,
        entry_id: new.id,
        version: new.version,
        occurred_at: replacement.folder.updated,
        size: new.size,
        previous_entry_id: previous.id,
        previous_size: previous.size,
    }
}

fn created_entry(manifest: &FileManifest) -> FileTimelineEntry {
    FileTimelineEntry::Created {
        timestamp: manifest.timestamp,
        author: manifest.author,
        entry_id: manifest.id,
        version: manifest.version,
        occurred_at: manifest.created,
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
        occurred_at: current.updated,
        size: current.size,
        previous_size: content_changed.then_some(previous.size),
        // Folder names are resolved afterward, as it requires server requests
        moved: moved.then_some(FileTimelineMove {
            previous_parent: previous.parent,
            previous_parent_name: None,
            parent: current.parent,
            parent_name: None,
        }),
    }
}

/*
 * Replacement detection
 */

/// Number of folder versions fetched around the anchor when searching for the
/// version where an entry appears.
///
/// The folder is normally synced right after the entry, so the version we are
/// looking for is a few versions away from the anchor. It can only be further
/// if many concurrent changes occurred in the folder in the meantime, in which
/// case the replacement is not detected: this bounds the cost of the search
/// (otherwise a folder never containing the entry would be fully fetched).
const SEARCH_WINDOW: VersionInt = 10;

/// The entry has taken the place of another entry with the same name.
#[derive(Debug)]
struct Replacement {
    /// The parent folder version that did the replacement (i.e. the first version
    /// of the folder containing the entry).
    folder: FolderManifest,
    /// The folder version right before `folder`.
    previous_folder: FolderManifest,
    /// The entry under the same name in `previous_folder`.
    previous_entry_id: VlobID,
}

/// Where an entry first appears in a folder.
struct Appearance {
    /// First version of the folder containing the entry.
    folder: FolderManifest,
    /// The entry's name in `folder`.
    name: EntryName,
    /// The folder version right before `folder` (`None` if `folder` is version 1).
    before: Option<FolderManifest>,
}

/// Find the entry replaced by the file whose versions are `versions` (if any).
///
/// The file can have been moved between folders, so each parent the file has
/// had is searched in order, until the folder version where the file first
/// appears is found. If the previous version of this folder had another entry
/// under the same name, then the file has replaced it.
async fn find_replacement(
    ops: &WorkspaceOps,
    versions: &[FileManifest],
) -> Result<Option<Replacement>, WorkspaceListFileTimelineError> {
    let Some(entry_id) = versions.first().map(|v| v.id) else {
        return Ok(None);
    };

    // Split the versions into segments of consecutive versions with the same
    // parent, each segment starting at the timestamp of its first version.
    let mut segments: Vec<(VlobID, DateTime)> = vec![];
    for version in versions {
        if segments.last().map(|(parent, _)| *parent) != Some(version.parent) {
            segments.push((version.parent, version.timestamp));
        }
    }

    for (folder_id, start) in segments {
        let Some(appearance) =
            find_first_appearance_in_folder(ops, folder_id, entry_id, start).await?
        else {
            // The file has never been in this folder (e.g. it has been
            // created as a hidden temporary file, then moved elsewhere), or
            // not within the searched versions
            continue;
        };

        let Some(before) = appearance.before else {
            // The entry is in the folder since its creation
            return Ok(None);
        };

        return Ok(before
            .children
            .get(&appearance.name)
            .copied()
            .map(|previous_entry_id| Replacement {
                folder: appearance.folder,
                previous_folder: before,
                previous_entry_id,
            }));
    }

    Ok(None)
}

/// Find the first version of folder `folder_id` containing `entry_id`.
///
/// `start` is when the entry got `folder_id` as parent: it is used to find
/// a folder version close to the one we are looking for (the anchor), then
/// `SEARCH_WINDOW` versions are searched forward (or backward if the folder has
/// been synced before the entry).
///
/// Returns `None` if the entry doesn't appear in the searched versions.
async fn find_first_appearance_in_folder(
    ops: &WorkspaceOps,
    folder_id: VlobID,
    entry_id: VlobID,
    start: DateTime,
) -> Result<Option<Appearance>, WorkspaceListFileTimelineError> {
    let anchor = fetch_folder_at(ops, folder_id, Some(start)).await?;

    match anchor {
        // The folder has been synced before the entry: search backward for the
        // last version not containing the entry.
        Some(anchor) if find_child_name(&anchor, entry_id).is_some() => {
            search_backward(ops, folder_id, entry_id, anchor).await
        }
        // Regular case: search forward for the first version containing the entry.
        anchor => search_forward(ops, folder_id, entry_id, anchor).await,
    }
}

/// Search the `SEARCH_WINDOW` versions following `anchor`.
///
/// `anchor` is a version of the folder that doesn't contain the entry (or `None`
/// if the folder didn't exist at the time).
async fn search_forward(
    ops: &WorkspaceOps,
    folder_id: VlobID,
    entry_id: VlobID,
    anchor: Option<FolderManifest>,
) -> Result<Option<Appearance>, WorkspaceListFileTimelineError> {
    // The latest version is needed to not request versions that don't exist
    let Some(latest) = fetch_folder_at(ops, folder_id, None).await? else {
        // The folder doesn't exist on the server, so it cannot contain the entry
        return Ok(None);
    };

    let lo = anchor.as_ref().map(|a| a.version).unwrap_or(0) + 1;
    let hi = lo.saturating_add(SEARCH_WINDOW - 1).min(latest.version);
    if lo > hi {
        // The anchor is the latest version
        return Ok(None);
    }

    let mut before = anchor;
    for folder in fetch_folder_versions(ops, folder_id, lo, hi).await? {
        if let Some(name) = find_child_name(&folder, entry_id).cloned() {
            return Ok(Some(Appearance {
                folder,
                name,
                before,
            }));
        }
        before = Some(folder);
    }

    Ok(None)
}

/// Search the `SEARCH_WINDOW` versions preceding `anchor`.
///
/// `anchor` is a version of the folder that contains the entry.
async fn search_backward(
    ops: &WorkspaceOps,
    folder_id: VlobID,
    entry_id: VlobID,
    anchor: FolderManifest,
) -> Result<Option<Appearance>, WorkspaceListFileTimelineError> {
    let mut first_name = find_child_name(&anchor, entry_id)
        .cloned()
        .ok_or_else(|| anyhow::anyhow!("Anchor doesn't contain entry {entry_id}"))?;
    let mut first = anchor;

    if first.version > 1 {
        let hi = first.version - 1;
        let lo = hi.saturating_sub(SEARCH_WINDOW - 1).max(1);

        // From the most recent to the oldest
        for folder in fetch_folder_versions(ops, folder_id, lo, hi)
            .await?
            .into_iter()
            .rev()
        {
            match find_child_name(&folder, entry_id).cloned() {
                Some(name) => {
                    first_name = name;
                    first = folder;
                }
                None => {
                    return Ok(Some(Appearance {
                        folder: first,
                        name: first_name,
                        before: Some(folder),
                    }));
                }
            }
        }
    }

    if first.version == 1 {
        // The entry is in the folder since its version 1
        Ok(Some(Appearance {
            folder: first,
            name: first_name,
            before: None,
        }))
    } else {
        // The entry is in all the searched versions
        Ok(None)
    }
}

/*
 * Folder names
 */

/// Fetch the names of folders at a given time.
///
/// A folder's name is stored in its parent, so this needs two requests: one for
/// the folders (to know their parents), then one for their parents (plus one for
/// the workspace root if it is among them, as it is fetched differently).
///
/// Folders whose name cannot be determined (root, unknown to the server at that
/// time, invalid manifest, etc.) are missing from the result. Only errors
/// preventing any request (e.g. offline) are returned.
async fn fetch_folder_names(
    ops: &WorkspaceOps,
    folder_ids: &[VlobID],
    at: DateTime,
) -> Result<HashMap<VlobID, EntryName>, WorkspaceListFileTimelineError> {
    // The root has no name of its own (it is the workspace's name)
    let folder_ids: Vec<VlobID> = folder_ids
        .iter()
        .copied()
        .filter(|id| *id != ops.realm_id)
        .collect();
    if folder_ids.is_empty() {
        return Ok(HashMap::new());
    }

    // 1) The folders, to know their parents

    let folder_parents: Vec<(VlobID, VlobID)> = server_fetch_child_manifests(
        &ops.cmds,
        &ops.certificates_ops,
        ops.realm_id,
        &folder_ids,
        Some(at),
    )
    .await
    .map_err(map_server_fetch_manifest_error)?
    .into_iter()
    .filter_map(|(id, manifest)| match manifest {
        ChildManifest::Folder(folder) => Some((id, folder.parent)),
        ChildManifest::File(_) => None,
    })
    .collect();

    // 2) Their parents, to find the folders' names in their children

    let mut parents: HashMap<VlobID, FolderManifest> = HashMap::new();

    let mut parent_ids: Vec<VlobID> = folder_parents
        .iter()
        .map(|(_, parent_id)| *parent_id)
        .filter(|parent_id| *parent_id != ops.realm_id)
        .collect();
    parent_ids.sort();
    parent_ids.dedup();
    if !parent_ids.is_empty() {
        let manifests = server_fetch_child_manifests(
            &ops.cmds,
            &ops.certificates_ops,
            ops.realm_id,
            &parent_ids,
            Some(at),
        )
        .await
        .map_err(map_server_fetch_manifest_error)?;
        for (id, manifest) in manifests {
            if let ChildManifest::Folder(folder) = manifest {
                parents.insert(id, folder);
            }
        }
    }

    if folder_parents
        .iter()
        .any(|(_, parent_id)| *parent_id == ops.realm_id)
    {
        match server_fetch_workspace_manifest(
            &ops.cmds,
            &ops.certificates_ops,
            ops.realm_id,
            Some(at),
        )
        .await
        {
            Ok(root) => {
                parents.insert(ops.realm_id, root);
            }
            Err(
                err @ (ServerFetchManifestError::Offline(_)
                | ServerFetchManifestError::Stopped
                | ServerFetchManifestError::NoRealmAccess
                | ServerFetchManifestError::RealmDeleted),
            ) => return Err(map_server_fetch_manifest_error(err)),
            Err(err) => {
                log::warn!("Cannot fetch workspace manifest to resolve folder names: {err}");
            }
        }
    }

    Ok(folder_parents
        .into_iter()
        .filter_map(|(id, parent_id)| {
            let name = find_child_name(parents.get(&parent_id)?, id)?;
            Some((id, name.clone()))
        })
        .collect())
}

fn find_child_name(folder: &FolderManifest, entry_id: VlobID) -> Option<&EntryName> {
    folder
        .children
        .iter()
        .find(|(_, child_id)| **child_id == entry_id)
        .map(|(name, _)| name)
}

/// Fetch the version of a folder (or the workspace root) at a given time,
/// or its latest version if `at` is `None`.
///
/// Returns `None` if the folder didn't exist at that time.
async fn fetch_folder_at(
    ops: &WorkspaceOps,
    folder_id: VlobID,
    at: Option<DateTime>,
) -> Result<Option<FolderManifest>, WorkspaceListFileTimelineError> {
    let outcome = if folder_id == ops.realm_id {
        server_fetch_workspace_manifest(&ops.cmds, &ops.certificates_ops, ops.realm_id, at)
            .await
            .map(ChildManifest::Folder)
    } else {
        server_fetch_child_manifest(
            &ops.cmds,
            &ops.certificates_ops,
            ops.realm_id,
            folder_id,
            at,
        )
        .await
    };

    match outcome {
        Ok(ChildManifest::Folder(folder)) => Ok(Some(folder)),
        Ok(ChildManifest::File(_)) => {
            Err(anyhow::anyhow!("Parent {folder_id} is a file, not a folder").into())
        }
        Err(ServerFetchManifestError::VlobNotFound) => Ok(None),
        Err(err) => Err(map_server_fetch_manifest_error(err)),
    }
}

/// Fetch versions `lo..=hi` of a folder (or the workspace root).
///
/// The caller must keep the range within `VLOB_READ_BATCH_MAX_ITEMS`.
async fn fetch_folder_versions(
    ops: &WorkspaceOps,
    folder_id: VlobID,
    lo: VersionInt,
    hi: VersionInt,
) -> Result<Vec<FolderManifest>, WorkspaceListFileTimelineError> {
    let versions: Vec<VersionInt> = (lo..=hi).collect();

    let manifests = server_fetch_manifest_versions(
        &ops.cmds,
        &ops.certificates_ops,
        ops.realm_id,
        folder_id,
        &versions,
    )
    .await
    .map_err(map_server_fetch_versions_manifest_error)?;

    manifests
        .into_iter()
        .map(|manifest| match manifest {
            ChildManifest::Folder(folder) => Ok(folder),
            ChildManifest::File(file) => Err(anyhow::anyhow!(
                "Version {} of parent {folder_id} is a file, not a folder",
                file.version
            )
            .into()),
        })
        .collect()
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
