// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use std::sync::Arc;

use libparsec_client_connection::ConnectionError;
use libparsec_types::prelude::*;

use crate::{
    InvalidBlockAccessError, InvalidKeysBundleError,
    certif::{InvalidCertificateError, InvalidManifestError},
    workspace::{
        InboundSyncOutcome, OutboundSyncOutcome, WorkspaceOps, WorkspaceSyncError,
        store::{ForUpdateFileError, WorkspaceStoreOperationError},
        transactions::{prepare_resize, prepare_write},
    },
};

#[derive(Debug, thiserror::Error)]
pub enum WorkspaceEditicsPersistDocumentError {
    #[error("Cannot communicate with the server: {0}")]
    Offline(#[from] ConnectionError),
    #[error("Component has stopped")]
    Stopped,
    #[error("Only have read access on this workspace")]
    ReadOnlyRealm,
    #[error("Not allowed to access this realm")]
    NoRealmAccess,
    #[error("The workspace's realm hasn't been created yet on server")]
    NoRealm,
    #[error("The workspace's realm has been archived")]
    RealmArchived,
    #[error("The workspace's realm has been deleted on the server")]
    RealmDeleted,
    #[error("The workspace's realm doesn't have any key yet")]
    NoKey,
    #[error("Block access is temporary unavailable on the server")]
    ServerBlockstoreUnavailable,
    #[error(transparent)]
    InvalidKeysBundle(#[from] Box<InvalidKeysBundleError>),
    #[error(transparent)]
    InvalidCertificate(#[from] Box<InvalidCertificateError>),
    #[error(transparent)]
    InvalidManifest(#[from] Box<InvalidManifestError>),
    #[error(transparent)]
    InvalidBlockAccess(#[from] Box<InvalidBlockAccessError>),
    #[error(
        "Our clock ({client_timestamp}) and the server's one ({server_timestamp}) are too far apart"
    )]
    TimestampOutOfBallpark {
        server_timestamp: DateTime,
        client_timestamp: DateTime,
        ballpark_client_early_offset: f64,
        ballpark_client_late_offset: f64,
    },
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

impl From<WorkspaceSyncError> for WorkspaceEditicsPersistDocumentError {
    fn from(value: WorkspaceSyncError) -> Self {
        match value {
            WorkspaceSyncError::Offline(err) => WorkspaceEditicsPersistDocumentError::Offline(err),
            WorkspaceSyncError::ServerBlockstoreUnavailable => {
                WorkspaceEditicsPersistDocumentError::ServerBlockstoreUnavailable
            }
            WorkspaceSyncError::Stopped => WorkspaceEditicsPersistDocumentError::Stopped,
            WorkspaceSyncError::NotAllowed => {
                // In theory this could also correspond to a `ReadOnlyRealm`, we go KISS here
                WorkspaceEditicsPersistDocumentError::NoRealmAccess
            }
            WorkspaceSyncError::NoKey => WorkspaceEditicsPersistDocumentError::NoKey,
            WorkspaceSyncError::NoRealm => WorkspaceEditicsPersistDocumentError::NoRealm,
            WorkspaceSyncError::RealmArchived => {
                WorkspaceEditicsPersistDocumentError::RealmArchived
            }
            WorkspaceSyncError::RealmDeleted => WorkspaceEditicsPersistDocumentError::RealmDeleted,
            WorkspaceSyncError::InvalidManifest(err) => {
                WorkspaceEditicsPersistDocumentError::InvalidManifest(err)
            }
            WorkspaceSyncError::InvalidBlockAccess(err) => {
                WorkspaceEditicsPersistDocumentError::InvalidBlockAccess(err)
            }
            WorkspaceSyncError::InvalidKeysBundle(err) => {
                WorkspaceEditicsPersistDocumentError::InvalidKeysBundle(err)
            }
            WorkspaceSyncError::InvalidCertificate(err) => {
                WorkspaceEditicsPersistDocumentError::InvalidCertificate(err)
            }
            WorkspaceSyncError::TimestampOutOfBallpark {
                server_timestamp,
                client_timestamp,
                ballpark_client_early_offset,
                ballpark_client_late_offset,
            } => WorkspaceEditicsPersistDocumentError::TimestampOutOfBallpark {
                server_timestamp,
                client_timestamp,
                ballpark_client_early_offset,
                ballpark_client_late_offset,
            },
            WorkspaceSyncError::Internal(err) => err.into(),
        }
    }
}

#[derive(Debug)]
pub enum EditicsPersistDocumentOutcome {
    Done,
    /// Unreachable means the file has been removed from the workspace:
    /// - The file itself got removed.
    /// - A parent of the file got removed.
    /// - The entry has become a folder. This is never supposed to happen, however
    ///   a buggy/malicious client is able to do this.
    /// - The entry ID never existed in the first place. This is unlikely since
    ///   Editics starts by loading the file!
    /// - The entry ID no longer exist, e.g. the entry was a placeholder that got
    ///   removed before getting synchronized.
    ///
    /// In any case, the best solution for this would be to restore the file at its
    /// original location and overwrite its manifest.
    /// We don't do that in `editics_persist_document` (and instead return this error)
    /// since this is tricky:
    /// - A folder in the path might have been replaced by a file
    /// - Multiple parents might have been removed.
    /// - We need to lock both parent & child atomically (but currently
    ///   this is only possible if we have a valid path leading to them...)
    ///
    /// TODO: Implement file restore directly in `editics_persist_document`
    Unreachable,
    /// Our file is under a confined path, so the persist has been done in local
    /// only (no outbound sync).
    ///
    /// Note collaborative Editics of confined file is allowed since a file can
    /// switch to/from confined status at any time.
    ///
    /// In theory a collaborative Editics session on a confined file should only
    /// have a single participant (nobody else can access this file since is not
    /// synchronized!).
    ///
    /// However there is still some edge cases:
    /// 1. File is synchronized.
    /// 2. File becomes confined.
    /// 3. Two clients want to edit the file:
    ///   - Outside of Editics, each client keep it own changes on the file.
    ///   - In Editics, both client will end up in the same collaborative session
    ///     on the server. On top of that saving is going to be half-broken since
    ///     the server ask one of the participant to persist the document, but
    ///     the file in the workspace is confined so it won't be synchronized (
    ///     hence the other client will "lose" the change whenever the collaborative
    ///     session ends).
    ///
    /// TODO: we might limit this issue by only opening confined path in offline mode.
    /// This way, if the file end up being confined is means we should restore its
    /// original path.
    Confined,
}

pub(crate) async fn editics_persist_document(
    ops: &WorkspaceOps,
    entry_id: VlobID,
    timestamp: DateTime,
    content: &[u8],
) -> Result<EditicsPersistDocumentOutcome, WorkspaceEditicsPersistDocumentError> {
    const ON_BUSY_RETRY_ATTEMPTS: usize = 5;
    'attempt: for _ in 0..ON_BUSY_RETRY_ATTEMPTS {
        // 1) Access control

        {
            let guard = ops
                .workspace_external_info
                .lock()
                .expect("mutex is poisoned");
            if guard.entry.is_read_only() {
                return Err(WorkspaceEditicsPersistDocumentError::ReadOnlyRealm);
            }
        }

        // 2) Overwrite the content of the file

        if let Some(early_success) =
            overwrite_file_content(ops, entry_id, timestamp, content).await?
        {
            return Ok(early_success);
        }

        #[cfg(test)]
        libparsec_tests_fixtures::moment_define_inject_point(
            libparsec_tests_fixtures::Moment::EditicsPersistDocumentLocalOverwritten,
        )
        .await;

        // We have dropped the file's update lock, so in theory a concurrent write
        // could modify its content before we synchronize it.
        // This is considered okay though since outbound sync operation is not atomic
        // anyway (in order to give priority over local operations on the file).

        // 3) Synchronize the content of the file

        'sync: loop {
            let outcome = ops.outbound_sync(entry_id).await?;

            match outcome {
                OutboundSyncOutcome::Done => return Ok(EditicsPersistDocumentOutcome::Done),
                OutboundSyncOutcome::EntryIsUnreachable => {
                    return Ok(EditicsPersistDocumentOutcome::Unreachable);
                }
                OutboundSyncOutcome::EntryIsConfined { .. } => {
                    return Ok(EditicsPersistDocumentOutcome::Confined);
                }
                // Busy entry means a concurrent content write or file move occurred.
                // We consider Editics change more important so just retry from the
                // start to pretend we arrived after this concurrent change.
                OutboundSyncOutcome::EntryIsBusy => continue 'attempt,
                OutboundSyncOutcome::InboundSyncNeeded => {
                    let outcome = ops.inbound_sync(entry_id).await?;

                    match outcome {
                        InboundSyncOutcome::Updated
                        // Concurrent inbound sync occurred ?
                        | InboundSyncOutcome::NoChange => {
                            // Inbound sync done, retry the outbound sync
                            continue 'sync
                        },
                        // Busy entry means a concurrent content write or file move occurred.
                        InboundSyncOutcome::EntryIsBusy => continue 'attempt,
                        InboundSyncOutcome::EntryIsConfined { .. } => {
                            return Ok(EditicsPersistDocumentOutcome::Confined);
                        }
                    }
                }
            }
        }
    }

    Err(anyhow::anyhow!(format!(
        "Too many concurrent modifications (tried {ON_BUSY_RETRY_ATTEMPTS} times)"
    ))
    .into())
}

async fn overwrite_file_content(
    ops: &WorkspaceOps,
    entry_id: VlobID,
    timestamp: DateTime,
    content: &[u8],
) -> Result<Option<EditicsPersistDocumentOutcome>, WorkspaceEditicsPersistDocumentError> {
    // A word about waiting to get the update lock on the file: most of the time
    // this lock it taken for a short duration, unless when opening in write mode
    // where it is taken for an arbitrary duration (i.e. until closed).
    // So we might wait forever here, but this is "fine":
    // - A file opened in write mode is likely to get modified, which may corrupt
    //   the content we plan on putting into it.
    // - The caller is expected to simply cancel this operation if it waits too long.
    let (updater, mut manifest) = match ops.store.for_update_file(entry_id, true).await {
        Ok(ok) => ok,
        Err(err) => {
            return match err {
                // Early return due to invalid entry
                ForUpdateFileError::EntryNotFound => {
                    Ok(Some(EditicsPersistDocumentOutcome::Unreachable))
                }
                ForUpdateFileError::EntryNotAFile { .. } => {
                    Ok(Some(EditicsPersistDocumentOutcome::Unreachable))
                }
                // Actual errors
                ForUpdateFileError::Offline(err) => {
                    Err(WorkspaceEditicsPersistDocumentError::Offline(err))
                }
                ForUpdateFileError::Stopped => Err(WorkspaceEditicsPersistDocumentError::Stopped),
                ForUpdateFileError::NoRealmAccess => {
                    Err(WorkspaceEditicsPersistDocumentError::NoRealmAccess)
                }
                ForUpdateFileError::RealmDeleted => {
                    Err(WorkspaceEditicsPersistDocumentError::RealmDeleted)
                }
                ForUpdateFileError::InvalidKeysBundle(err) => {
                    Err(WorkspaceEditicsPersistDocumentError::InvalidKeysBundle(err))
                }
                ForUpdateFileError::InvalidCertificate(err) => Err(
                    WorkspaceEditicsPersistDocumentError::InvalidCertificate(err),
                ),
                ForUpdateFileError::InvalidManifest(err) => {
                    Err(WorkspaceEditicsPersistDocumentError::InvalidManifest(err))
                }
                ForUpdateFileError::Internal(err) => Err(err.into()),
                ForUpdateFileError::WouldBlock => unreachable!(), // We use wait=true
            };
        }
    };

    let (write_operations, removed_chunks) = {
        let size = content.len() as u64;
        let manifest = Arc::make_mut(&mut manifest);
        let (write_operations, mut removed_chunks) = prepare_write(
            manifest,
            size,
            0,
            timestamp,
            FileManifestOrigin::Editics { timestamp },
        );
        if manifest.size != size {
            let more_removed_ids = prepare_resize(
                manifest,
                size,
                timestamp,
                FileManifestOrigin::Editics { timestamp },
            );
            removed_chunks.extend(more_removed_ids);
        }
        (write_operations, removed_chunks)
    };

    let mut new_chunks = vec![];
    for write_operation in write_operations {
        let chunk_start = write_operation.chunk_view.start;
        let chunk_stop = write_operation.chunk_view.stop.get();
        // TODO: replace this by a check when building `Chunk`
        assert!(chunk_start <= chunk_stop);

        let chunk_data_start = write_operation.offset;
        let chunk_data_stop = {
            write_operation
                .offset
                .checked_add_unsigned(chunk_stop - chunk_start)
                .expect("overflow !")
        };
        // Since we write with offset=0, all write operations are entirely composed
        // of data from the content (chunk_data_start < 0 occurs when the offset is
        // further than the end of the file, in which case zeroes filler data have
        // to be added before the content).
        assert!(chunk_data_start >= 0);
        let chunk_data = &content[chunk_data_start as usize..chunk_data_stop as usize];
        new_chunks.push((write_operation.chunk_view.id, chunk_data));
    }

    updater
        .update_file_manifest_and_continue(
            &ops.store,
            manifest,
            new_chunks.into_iter(),
            removed_chunks.into_iter(),
        )
        .await
        .map_err(|err| match err {
            WorkspaceStoreOperationError::Stopped => WorkspaceEditicsPersistDocumentError::Stopped,
            WorkspaceStoreOperationError::Internal(err) => err.into(),
        })?;

    updater.close(&ops.store);
    Ok(None)
}
