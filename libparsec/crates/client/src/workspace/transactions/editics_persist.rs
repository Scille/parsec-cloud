// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use std::sync::Arc;

use libparsec_client_connection::ConnectionError;
use libparsec_platform_async::select2_biased;
use libparsec_types::prelude::*;

use crate::{
    EventWorkspaceOpsOutboundSyncNeeded, InvalidBlockAccessError, InvalidKeysBundleError,
    certif::{InvalidCertificateError, InvalidManifestError},
    workspace::{
        InboundSyncOutcome, OutboundSyncOutcome, WorkspaceOps, WorkspaceSyncError,
        store::{ForUpdateFileError, WorkspaceStoreOperationError},
        transactions::{prepare_resize, prepare_write},
    },
};

#[derive(Debug, thiserror::Error)]
pub enum WorkspaceEditicsPersistDocumentError {
    /// Two possibilities:
    /// - The file's update lock could not be obtained fast enough. This is typically
    ///   due to another process keeping the file opened in write mode in the mountpoint.
    /// - The file's update lock keep being taken&released which prevent outbound/inbound
    ///   sync from completing.
    #[error("Concurrent access keep the file busy for too long")]
    EntryIsBusy,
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
    /// File content has been successfully overwritten locally and outbound synced.
    ///
    /// Note the file content may also correspond to a more recent Editics snapshot
    /// than the one provided to the persist operation (i.e. a concurrent persist
    /// operation with a more recent Editics timestamp has superseded it), in which
    /// case this more recent snapshot is the one that has been kept and outbound
    /// synced.
    Done,
    /// Our file is under a confined path, so the persist has been done in local
    /// only (no outbound sync).
    ///
    /// A collaborative Editics session on a confined file is not supposed to
    /// happen (as a confined file is not synchronized, so nobody else should see
    /// its changes).
    /// Reaching this outcome means the file became confined while the Editics
    /// session was already open (e.g. the user moved it under a folder matching
    /// the prevent sync pattern).
    /// In this case the caller should close the Editics collaborative session,
    /// otherwise it will end up in a strange situation where the session's document
    /// content no longer match the actual file content (since the persist is
    /// assigned on a single client that won't do an outbound sync).
    ///
    /// Note the caller is expected to detect this situation early on, typically
    /// by monitoring the workspace file while the collaborative Editics session
    /// is open.
    Confined,
    /// Unreachable means the file has been removed from the workspace:
    /// - The file itself got removed.
    /// - A parent of the file got removed.
    /// - The entry has become a folder. This is never supposed to happen, however
    ///   a buggy/malicious client is able to do this.
    /// - The entry ID never existed in the first place. This is unlikely since
    ///   Editics starts by loading the file!
    /// - The entry ID no longer exists, e.g. the entry was a placeholder that got
    ///   removed before getting synchronized.
    ///
    /// Like for `Confined`, the caller should close the Editics collaborative
    /// session (and is expected to detect this situation early on).
    Unreachable,
}

pub(crate) async fn editics_persist_document(
    ops: &WorkspaceOps,
    entry_id: VlobID,
    timestamp: DateTime,
    content: &[u8],
    update_lock_acquire_timeout: Duration,
) -> Result<EditicsPersistDocumentOutcome, WorkspaceEditicsPersistDocumentError> {
    const ON_BUSY_RETRY_ATTEMPTS: usize = 3;
    const ON_BUSY_RETRY_BACKOFF: Duration = Duration::milliseconds(50);
    'attempt: for attempt in 0..ON_BUSY_RETRY_ATTEMPTS {
        // Without a backoff, the tight retry loop would burn through all its
        // attempts in microseconds while the concurrent operation holding the
        // entry (typically a short sync or move) only needs a few milliseconds
        // to complete.
        if attempt > 0 {
            ops.device.time_provider.sleep(ON_BUSY_RETRY_BACKOFF).await;
            log::debug!(
                "Workspace {}: retrying ({}/{}) editics persist {entry_id}",
                ops.realm_id,
                attempt,
                ON_BUSY_RETRY_ATTEMPTS - 1,
            );
            #[cfg(test)]
            libparsec_tests_fixtures::moment_define_inject_point(
                libparsec_tests_fixtures::Moment::EditicsPersistDocumentOnBusyRetry,
            )
            .await;
        }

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

        if let Some(early_success) = overwrite_file_content(
            ops,
            entry_id,
            timestamp,
            content,
            update_lock_acquire_timeout,
        )
        .await?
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
            log::debug!(
                "Workspace {}: outbound sync {entry_id}, outcome: {outcome:?}",
                ops.realm_id,
            );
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
                    #[cfg(test)]
                    libparsec_tests_fixtures::moment_define_inject_point(
                        libparsec_tests_fixtures::Moment::EditicsPersistDocumentInboundSyncNeeded,
                    )
                    .await;
                    let outcome = ops.inbound_sync(entry_id).await?;
                    log::debug!(
                        "Workspace {}: inbound sync {entry_id}, outcome: {outcome:?}",
                        ops.realm_id
                    );
                    match outcome {
                        InboundSyncOutcome::Updated
                        // Concurrent inbound sync occurred ?
                        | InboundSyncOutcome::NoChange => {
                            // Inbound sync done, retry the outbound sync
                            continue 'sync;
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

    // Multiple attempts come from the fact the entry gets concurrently locked
    // for update, so we consider this error
    Err(WorkspaceEditicsPersistDocumentError::EntryIsBusy)
}

async fn overwrite_file_content(
    ops: &WorkspaceOps,
    entry_id: VlobID,
    timestamp: DateTime,
    content: &[u8],
    update_lock_acquire_timeout: Duration,
) -> Result<Option<EditicsPersistDocumentOutcome>, WorkspaceEditicsPersistDocumentError> {
    // Overwriting the file content requires the file's update lock, which
    // is typically taken for a short duration, but can also be taken for an
    // arbitrary duration (i.e. while the file is opened in write mode in the
    // mountpoint). Hence we give up if this lock cannot be acquired fast enough.
    let (updater, mut manifest) = select2_biased!(
        outcome = ops.store.for_update_file(entry_id, true) => match outcome {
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
                    ForUpdateFileError::Stopped => {
                        Err(WorkspaceEditicsPersistDocumentError::Stopped)
                    }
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
        },
        _ = ops.device.time_provider.sleep(update_lock_acquire_timeout) => {
            return Err(WorkspaceEditicsPersistDocumentError::EntryIsBusy);
        },
    );

    // From now on the file's update lock is taken and won't be released on drop!
    // So `updater.close()` must be explicitly called before any return.

    // Ensure the current file content is not a more recent Editics snapshot (
    // e.g. due to an inbound sync while we were waiting for the file's update
    // lock).
    if let FileContentOrigin::Editics {
        timestamp: existing_timestamp,
    } = &manifest.content_origin
        && *existing_timestamp >= timestamp
    {
        updater.close(&ops.store);

        // Current file content is a more recent Editics snapshot, this can be due to:
        // A. Another client that has done a persist operation and we have inbound synced.
        // B. A concurrent persist operation on our client.
        //
        // In case B, the concurrent persist might be done (i.e. file has been
        // outbound synced), under way (file is still need sync, but will get
        // outbound synced soon), or even cancelled (the caller lose patience).
        // So we shouldn't early return with `Ok(Some(Done))` here, otherwise we
        // wouldn't guarantee the Editics snapshot has been outbound synced.
        return Ok(None);
    }

    let (write_operations, removed_chunks) = {
        let size = content.len() as u64;
        let manifest = Arc::make_mut(&mut manifest);
        let (write_operations, mut removed_chunks) = prepare_write(
            manifest,
            size,
            0,
            timestamp,
            FileContentOrigin::Editics { timestamp },
        );
        if manifest.size != size {
            let more_removed_ids = prepare_resize(
                manifest,
                size,
                timestamp,
                FileContentOrigin::Editics { timestamp },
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

    let update_outcome = updater
        .update_file_manifest_and_continue(
            &ops.store,
            manifest,
            new_chunks.into_iter(),
            removed_chunks.into_iter(),
        )
        .await;

    // Always release the file's update lock: `FileUpdater` doesn't release it
    // on drop, so skipping `close` would leave the file locked forever.
    updater.close(&ops.store);

    update_outcome.map_err(|err| match err {
        WorkspaceStoreOperationError::Stopped => WorkspaceEditicsPersistDocumentError::Stopped,
        WorkspaceStoreOperationError::Internal(err) => err.into(),
    })?;

    let event = EventWorkspaceOpsOutboundSyncNeeded {
        realm_id: ops.realm_id,
        entry_id,
    };
    ops.event_bus.send(&event);

    Ok(None)
}
