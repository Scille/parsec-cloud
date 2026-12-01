// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use std::sync::Arc;

pub use libparsec_client::workspace::{
    CryptpadSessionKeys, EntryStat, FileStat, FileTimelineEntry, FileTimelineMove, MoveEntryMode,
    OpenOptions, WorkspaceCreateFileError, WorkspaceCreateFolderError,
    WorkspaceDecryptEditicsError, WorkspaceDecryptPathAddrError, WorkspaceEncryptEditicsError,
    WorkspaceFdCloseError, WorkspaceFdFlushError, WorkspaceFdReadError, WorkspaceFdResizeError,
    WorkspaceFdStatError, WorkspaceFdWriteError, WorkspaceGeneratePathAddrError,
    WorkspaceIsFileContentLocalError, WorkspaceListFileTimelineError, WorkspaceMoveEntryError,
    WorkspaceOpenFileError, WorkspaceRegisterCryptpadSessionError, WorkspaceRemoveEntryError,
    WorkspaceSaveAndSyncFileWithOriginError, WorkspaceStatEntryError,
    WorkspaceStatFolderChildrenError, WorkspaceWatchEntryOneShotError,
};
use libparsec_platform_async::event::{Event, EventListener};
use libparsec_types::prelude::*;

use crate::{
    ParsecWorkspacePathAddrAndRedirectionURL,
    handle::{
        FilterCloseHandle, Handle, HandleItem, borrow_from_handle, filter_close_handles,
        register_handle_with_init, take_and_close_handle,
    },
};

fn borrow_workspace(workspace: Handle) -> anyhow::Result<Arc<libparsec_client::WorkspaceOps>> {
    borrow_from_handle(workspace, |x| match x {
        HandleItem::Workspace { workspace_ops, .. } => Some(workspace_ops.clone()),
        _ => None,
    })
}

/*
 * Client start workspace
 */

#[derive(Debug, thiserror::Error)]
pub enum ClientStartWorkspaceError {
    #[error("Workspace not found")]
    WorkspaceNotFound,
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

impl From<libparsec_client::ClientStartWorkspaceError> for ClientStartWorkspaceError {
    fn from(value: libparsec_client::ClientStartWorkspaceError) -> Self {
        match value {
            libparsec_client::ClientStartWorkspaceError::WorkspaceNotFound => {
                ClientStartWorkspaceError::WorkspaceNotFound
            }
            libparsec_client::ClientStartWorkspaceError::Internal(e) => {
                ClientStartWorkspaceError::Internal(e)
            }
        }
    }
}

pub async fn client_start_workspace(
    client: Handle,
    realm_id: VlobID,
) -> Result<Handle, ClientStartWorkspaceError> {
    // 1. Check if the workspace isn't already started (or starting)

    enum RegisterFailed {
        AlreadyRegistered(Handle),
        ConcurrentRegister(EventListener),
    }
    let initializing = loop {
        let outcome = register_handle_with_init(
            HandleItem::StartingWorkspace {
                client,
                realm_id,
                to_wake_on_done: vec![],
            },
            |handle, item| match item {
                HandleItem::Workspace {
                    client: x_client,
                    workspace_ops: x_workspace_ops,
                    ..
                } if *x_client == client && x_workspace_ops.realm_id() == realm_id => {
                    Err(RegisterFailed::AlreadyRegistered(handle))
                }
                HandleItem::StartingWorkspace {
                    client: x_client,
                    realm_id: x_realm_id,
                    to_wake_on_done,
                } if *x_client == client && *x_realm_id == realm_id => {
                    let event = Event::new();
                    let listener = event.listen();
                    to_wake_on_done.push(event);
                    Err(RegisterFailed::ConcurrentRegister(listener))
                }
                _ => Ok(()),
            },
        );

        match outcome {
            Ok(initializing) => break initializing,
            Err(RegisterFailed::AlreadyRegistered(handle)) => {
                // Go idempotent here
                return Ok(handle);
            }
            // Wait for concurrent operation to finish before retrying
            Err(RegisterFailed::ConcurrentRegister(listener)) => listener.await,
        }
    };

    // 2. Actually start the workspace

    let client_handle = client;
    let client = borrow_from_handle(client_handle, |x| match x {
        HandleItem::Client { client, .. } => Some(client.clone()),
        _ => None,
    })?;

    let workspace_ops = client.start_workspace(realm_id).await?;

    // 3. Finally register the workspace to get a handle

    let workspace_handle = initializing.initialized(move |item: &mut HandleItem| {
        let starting = std::mem::replace(
            item,
            HandleItem::Workspace {
                client: client_handle,
                workspace_ops,
            },
        );
        match starting {
            HandleItem::StartingWorkspace {
                to_wake_on_done, ..
            } => {
                for event in to_wake_on_done {
                    event.notify(usize::MAX);
                }
            }
            _ => unreachable!(),
        }
    });

    Ok(workspace_handle)
}

/*
 * Stop workspace
 */

#[derive(Debug, thiserror::Error)]
pub enum WorkspaceStopError {
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

pub async fn workspace_stop(workspace: Handle) -> Result<(), WorkspaceStopError> {
    let workspace_handle = workspace;

    let (client_handle, realm_id) = take_and_close_handle(workspace_handle, |x| match *x {
        HandleItem::Workspace {
            client,
            workspace_ops,
            ..
        } => Ok((client, workspace_ops.realm_id())),
        // Note we consider an error if the handle is in `HandleItem::StartingWorkspace` state
        // this is because at that point this is not a legit use of the handle given it
        // has never been yet provided to the caller in the first place !
        // On top of that it simplifies the start logic (given it guarantees nothing will
        // concurrently close the handle)
        _ => Err(x),
    })?;

    let client = borrow_from_handle(client_handle, |x| match x {
        HandleItem::Client { client, .. } => Some(client.clone()),
        _ => None,
    })?;

    client.stop_workspace(realm_id).await;

    // Finally cleanup the handles related to the workspace's mountpoints
    // (Note the mountpoints are automatically unmounted when the handle item is dropped).
    loop {
        let mut maybe_wait = None;
        filter_close_handles(client_handle, |x| match x {
            HandleItem::Mountpoint {
                workspace: x_workspace,
                ..
            } if *x_workspace == workspace_handle => FilterCloseHandle::Close,
            // If something is still starting, it will most likely won't go very far
            // (all workspace ops now are stopped), but we have to wait for it anyway
            HandleItem::StartingMountpoint {
                workspace: x_workspace,
                to_wake_on_done,
                ..
            } if *x_workspace == workspace_handle => {
                if maybe_wait.is_none() {
                    let event = Event::new();
                    let listener = event.listen();
                    to_wake_on_done.push(event);
                    maybe_wait = Some(listener);
                }
                FilterCloseHandle::Keep
            }
            _ => FilterCloseHandle::Keep,
        });
        // Note there is no risk (in theory it least !) to end up in an infinite
        // loop here: the workspace's handle is closed so no new workspace mount
        // commands can be issued and we only process the remaining ones.
        match maybe_wait {
            Some(listener) => listener.await,
            None => break,
        }
    }

    Ok(())
}

/*
 * Info on workspace
 */

#[derive(Debug, thiserror::Error)]
pub enum WorkspaceInfoError {
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

#[derive(Debug)]
pub struct StartedWorkspaceInfo {
    pub client: Handle,
    pub id: VlobID,
    pub name: EntryName,
    pub name_origin: CertificateBasedInfoOrigin,
    pub self_role: RealmRole,
    pub self_role_origin: CertificateBasedInfoOrigin,
    pub archiving_configuration: RealmArchivingConfiguration,
    pub archiving_configuration_origin: CertificateBasedInfoOrigin,
    pub mountpoints: Vec<(Handle, std::path::PathBuf)>,
}

pub async fn workspace_info(workspace: Handle) -> Result<StartedWorkspaceInfo, WorkspaceInfoError> {
    let workspace_handle = workspace;
    let (client_handle, workspace) = borrow_from_handle(workspace_handle, |x| match x {
        HandleItem::Workspace {
            client,
            workspace_ops,
            ..
        } => Some((*client, workspace_ops.clone())),
        _ => None,
    })?;

    let entry = workspace.get_workspace_external_info(|info| info.entry.clone());

    #[cfg(target_arch = "wasm32")]
    let mountpoints = vec![];
    #[cfg(not(target_arch = "wasm32"))]
    let mountpoints = {
        let mut mountpoints = vec![];
        crate::handle::iter_opened_handles(|mountpoint_handle, x| match x {
            HandleItem::Mountpoint {
                workspace: x_workspace,
                mountpoint,
                ..
            } if *x_workspace == workspace_handle => {
                mountpoints.push((mountpoint_handle, mountpoint.path().to_owned()));
            }
            _ => (),
        });
        mountpoints
    };

    Ok(StartedWorkspaceInfo {
        client: client_handle,
        id: workspace.realm_id(),
        name: entry.name,
        name_origin: entry.name_origin,
        self_role: entry.role,
        self_role_origin: entry.role_origin,
        archiving_configuration: entry
            .archiving_configuration
            .unwrap_or(RealmArchivingConfiguration::Available),
        archiving_configuration_origin: entry
            .archiving_configuration_origin
            .unwrap_or(CertificateBasedInfoOrigin::Placeholder),
        mountpoints,
    })
}

/*
 * Mount workspace
 */

#[derive(Debug, thiserror::Error)]
pub enum WorkspaceMountError {
    #[error("Mountpoint is disabled")]
    Disabled,
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

#[cfg(target_arch = "wasm32")]
pub async fn workspace_mount(
    _workspace: Handle,
) -> Result<(Handle, std::path::PathBuf), WorkspaceMountError> {
    Err(WorkspaceMountError::Internal(anyhow::anyhow!(
        "Not available in web"
    )))
}

#[cfg(not(target_arch = "wasm32"))]
pub async fn workspace_mount(
    workspace: Handle,
) -> Result<(Handle, std::path::PathBuf), WorkspaceMountError> {
    let workspace_handle = workspace;
    let (client_handle, workspace) = borrow_from_handle(workspace_handle, |x| match x {
        HandleItem::Workspace {
            client,
            workspace_ops,
            ..
        } => Some((*client, workspace_ops.clone())),
        _ => None,
    })?;

    if matches!(
        workspace.config().mountpoint_mount_strategy,
        libparsec_client::MountpointMountStrategy::Disabled
    ) {
        return Err(WorkspaceMountError::Disabled);
    }

    // 1. Check if the mountpoint isn't already started (or starting)

    enum RegisterFailed {
        AlreadyRegistered((Handle, std::path::PathBuf)),
        ConcurrentRegister(EventListener),
    }
    let initializing = loop {
        let outcome = register_handle_with_init(
            HandleItem::StartingMountpoint {
                client: client_handle,
                workspace: workspace_handle,
                to_wake_on_done: vec![],
            },
            // We don't check if the mountpoint path is already used in the precondition,
            // this is because if that's the case the mount operation will simply fail
            |handle, item| match item {
                HandleItem::Mountpoint {
                    workspace: x_workspace,
                    mountpoint: x_mountpoint,
                    ..
                } if *x_workspace == workspace_handle => Err(RegisterFailed::AlreadyRegistered((
                    handle,
                    x_mountpoint.path().to_owned(),
                ))),
                HandleItem::StartingMountpoint {
                    workspace: x_workspace,
                    to_wake_on_done,
                    ..
                } if *x_workspace == workspace_handle => {
                    let event = Event::new();
                    let listener = event.listen();
                    to_wake_on_done.push(event);
                    Err(RegisterFailed::ConcurrentRegister(listener))
                }
                _ => Ok(()),
            },
        );

        match outcome {
            Ok(initializing) => break initializing,
            Err(RegisterFailed::AlreadyRegistered((handle, mountpoint_path))) => {
                // Go idempotent here
                return Ok((handle, mountpoint_path));
            }
            // Wait for concurrent operation to finish before retrying
            Err(RegisterFailed::ConcurrentRegister(listener)) => listener.await,
        }
    };

    // 2. Actually do the mount

    let mountpoint = libparsec_platform_mountpoint::Mountpoint::mount(workspace).await?;

    // 3. Finally register the mountpoint to get a handle

    let mountpoint_path = mountpoint.path().to_owned();
    let mountpoint_handle = initializing.initialized(move |item: &mut HandleItem| {
        let starting = std::mem::replace(
            item,
            HandleItem::Mountpoint {
                client: client_handle,
                workspace: workspace_handle,
                mountpoint,
            },
        );
        match starting {
            HandleItem::StartingMountpoint {
                to_wake_on_done, ..
            } => {
                for event in to_wake_on_done {
                    event.notify(usize::MAX);
                }
            }
            _ => unreachable!(),
        }
    });

    Ok((mountpoint_handle, mountpoint_path))
}

/*
 * Unmount workspace
 */

#[derive(Debug, thiserror::Error)]
pub enum MountpointUnmountError {
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

#[cfg(target_arch = "wasm32")]
pub async fn mountpoint_unmount(_mountpoint: Handle) -> Result<(), MountpointUnmountError> {
    Err(MountpointUnmountError::Internal(anyhow::anyhow!(
        "Not available in web"
    )))
}

#[cfg(not(target_arch = "wasm32"))]
pub async fn mountpoint_unmount(mountpoint: Handle) -> Result<(), MountpointUnmountError> {
    let mountpoint = take_and_close_handle(mountpoint, |x| match *x {
        HandleItem::Mountpoint { mountpoint, .. } => Ok(mountpoint),
        // Note we consider an error if the handle is in `HandleItem::StartingMountpoint` state
        // this is because at that point this is not a legit use of the handle given it
        // has never been yet provided to the caller in the first place !
        // On top of that it simplifies the start logic (given it guarantees nothing will
        // concurrently close the handle)
        _ => Err(x),
    })?;

    mountpoint
        .unmount()
        .await
        .map_err(MountpointUnmountError::Internal)
}

/*
 * Get file path in mountpoint
 */

#[derive(Debug, thiserror::Error)]
pub enum MountpointToOsPathError {
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

#[cfg(target_arch = "wasm32")]
pub async fn mountpoint_to_os_path(
    _mountpoint: Handle,
    _parsec_path: FsPath,
) -> Result<std::path::PathBuf, MountpointToOsPathError> {
    Err(MountpointToOsPathError::Internal(anyhow::anyhow!(
        "Not available in web"
    )))
}

#[cfg(not(target_arch = "wasm32"))]
pub async fn mountpoint_to_os_path(
    mountpoint: Handle,
    parsec_path: FsPath,
) -> Result<std::path::PathBuf, MountpointToOsPathError> {
    borrow_from_handle(mountpoint, |x| match x {
        HandleItem::Mountpoint { mountpoint, .. } => Some(mountpoint.to_os_path(&parsec_path)),
        _ => None,
    })
    .map_err(MountpointToOsPathError::Internal)
}

/*
 * Workspace FS operations
 */

pub async fn workspace_stat_entry(
    workspace: Handle,
    path: &FsPath,
) -> Result<EntryStat, WorkspaceStatEntryError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.stat_entry(path).await
}

pub async fn workspace_stat_entry_by_id(
    workspace: Handle,
    entry_id: VlobID,
) -> Result<EntryStat, WorkspaceStatEntryError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.stat_entry_by_id(entry_id).await
}

pub async fn workspace_stat_entry_by_id_ignore_confinement_point(
    workspace: Handle,
    entry_id: VlobID,
) -> Result<EntryStat, WorkspaceStatEntryError> {
    let workspace = borrow_workspace(workspace)?;

    workspace
        .stat_entry_by_id_ignore_confinement_point(entry_id)
        .await
}

/*
 * List the history of a file
 */

pub async fn workspace_list_file_timeline(
    workspace: Handle,
    entry_id: VlobID,
) -> Result<Vec<FileTimelineEntry>, WorkspaceListFileTimelineError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.list_file_timeline(entry_id).await
}

pub async fn workspace_watch_entry_oneshot(
    workspace: Handle,
    path: FsPath,
) -> Result<VlobID, WorkspaceWatchEntryOneShotError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.watch_entry_oneshot(&path).await
}

pub async fn workspace_stat_folder_children(
    workspace: Handle,
    path: &FsPath,
) -> Result<Vec<(EntryName, EntryStat)>, WorkspaceStatFolderChildrenError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.stat_folder_children(path).await
}

pub async fn workspace_stat_folder_children_by_id(
    workspace: Handle,
    entry_id: VlobID,
) -> Result<Vec<(EntryName, EntryStat)>, WorkspaceStatFolderChildrenError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.stat_folder_children_by_id(entry_id).await
}

pub async fn workspace_move_entry(
    workspace: Handle,
    src: FsPath,
    dst: FsPath,
    mode: MoveEntryMode,
) -> Result<(), WorkspaceMoveEntryError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.move_entry(src, dst, mode).await
}

pub async fn workspace_rename_entry_by_id(
    workspace: Handle,
    src_parent_id: VlobID,
    src_name: EntryName,
    dst_name: EntryName,
    mode: MoveEntryMode,
) -> Result<(), WorkspaceMoveEntryError> {
    let workspace = borrow_workspace(workspace)?;

    workspace
        .rename_entry_by_id(src_parent_id, src_name, dst_name, mode)
        .await
}

pub async fn workspace_create_folder(
    workspace: Handle,
    path: FsPath,
) -> Result<VlobID, WorkspaceCreateFolderError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.create_folder(path).await
}

pub async fn workspace_create_folder_all(
    workspace: Handle,
    path: FsPath,
) -> Result<VlobID, WorkspaceCreateFolderError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.create_folder_all(path).await
}

pub async fn workspace_create_file(
    workspace: Handle,
    path: FsPath,
) -> Result<VlobID, WorkspaceCreateFileError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.create_file(path).await
}

pub async fn workspace_remove_entry(
    workspace: Handle,
    path: FsPath,
) -> Result<(), WorkspaceRemoveEntryError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.remove_entry(path).await
}

pub async fn workspace_remove_file(
    workspace: Handle,
    path: FsPath,
) -> Result<(), WorkspaceRemoveEntryError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.remove_file(path).await
}

pub async fn workspace_remove_folder(
    workspace: Handle,
    path: FsPath,
) -> Result<(), WorkspaceRemoveEntryError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.remove_folder(path).await
}

pub async fn workspace_remove_folder_all(
    workspace: Handle,
    path: FsPath,
) -> Result<(), WorkspaceRemoveEntryError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.remove_folder_all(path).await
}

pub async fn workspace_is_file_content_local(
    workspace: Handle,
    path: FsPath,
) -> Result<bool, WorkspaceIsFileContentLocalError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.is_file_content_local(path).await
}

pub async fn workspace_open_file(
    workspace: Handle,
    path: FsPath,
    mode: OpenOptions,
) -> Result<FileDescriptor, WorkspaceOpenFileError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.open_file(path, mode).await
}

pub async fn workspace_open_file_by_id(
    workspace: Handle,
    entry_id: VlobID,
    mode: OpenOptions,
) -> Result<FileDescriptor, WorkspaceOpenFileError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.open_file_by_id(entry_id, mode).await
}

pub async fn workspace_open_file_and_get_id(
    workspace: Handle,
    path: FsPath,
    mode: OpenOptions,
) -> Result<(FileDescriptor, VlobID), WorkspaceOpenFileError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.open_file_and_get_id(path, mode).await
}

pub async fn workspace_fd_close(
    workspace: Handle,
    fd: FileDescriptor,
) -> Result<(), WorkspaceFdCloseError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.fd_close(fd).await
}

pub async fn workspace_fd_stat(
    workspace: Handle,
    fd: FileDescriptor,
) -> Result<FileStat, WorkspaceFdStatError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.fd_stat(fd).await
}

pub async fn workspace_fd_flush(
    workspace: Handle,
    fd: FileDescriptor,
) -> Result<(), WorkspaceFdFlushError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.fd_flush(fd).await
}

pub async fn workspace_fd_read(
    workspace: Handle,
    fd: FileDescriptor,
    offset: u64,
    size: u64,
) -> Result<Vec<u8>, WorkspaceFdReadError> {
    let workspace = borrow_workspace(workspace)?;

    let mut buf = Vec::with_capacity(size as usize);
    workspace.fd_read(fd, offset, size, &mut buf).await?;
    Ok(buf)
}

pub async fn workspace_fd_resize(
    workspace: Handle,
    fd: FileDescriptor,
    length: u64,
    truncate_only: bool,
) -> Result<(), WorkspaceFdResizeError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.fd_resize(fd, length, truncate_only).await
}

pub async fn workspace_fd_write(
    workspace: Handle,
    fd: FileDescriptor,
    offset: u64,
    data: &[u8],
) -> Result<u64, WorkspaceFdWriteError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.fd_write(fd, offset, data).await
}

pub async fn workspace_fd_write_constrained_io(
    workspace: Handle,
    fd: FileDescriptor,
    offset: u64,
    data: &[u8],
) -> Result<u64, WorkspaceFdWriteError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.fd_write_constrained_io(fd, offset, data).await
}

pub async fn workspace_fd_write_start_eof(
    workspace: Handle,
    fd: FileDescriptor,
    data: &[u8],
) -> Result<u64, WorkspaceFdWriteError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.fd_write_start_eof(fd, data).await
}

pub async fn workspace_generate_path_addr(
    workspace: Handle,
    path: &FsPath,
) -> Result<ParsecWorkspacePathAddrAndRedirectionURL, WorkspaceGeneratePathAddrError> {
    let workspace = borrow_workspace(workspace)?;

    let addr = workspace.generate_path_addr(path).await?;
    Ok((addr.clone(), addr.to_http_redirection_url()))
}

pub async fn workspace_decrypt_path_addr(
    workspace: Handle,
    link: &ParsecWorkspacePathAddr,
) -> Result<FsPath, WorkspaceDecryptPathAddrError> {
    let workspace = borrow_workspace(workspace)?;

    workspace.decrypt_path_addr(link).await
}

pub async fn workspace_register_cryptpad_session(
    workspace: Handle,
    document_id: VlobID,
    candidate_edit_key: String,
    candidate_view_key: String,
) -> Result<CryptpadSessionKeys, WorkspaceRegisterCryptpadSessionError> {
    let workspace = borrow_workspace(workspace)?;

    workspace
        .register_cryptpad_session(document_id, candidate_edit_key, candidate_view_key)
        .await
}

pub type WorkspaceSaveAndSyncFileWithCryptpadError = WorkspaceSaveAndSyncFileWithOriginError;

pub async fn workspace_save_and_sync_file_with_cryptpad(
    workspace: Handle,
    entry_id: VlobID,
    cryptpad_session_channel_id: String,
    cryptpad_session_timestamp: DateTime,
    content: &[u8],
) -> Result<(), WorkspaceSaveAndSyncFileWithCryptpadError> {
    let workspace = borrow_workspace(workspace)?;

    workspace
        .save_and_sync_file_with_origin(
            entry_id,
            FileManifestOrigin::Cryptpad {
                channel_id: cryptpad_session_channel_id,
                timestamp: cryptpad_session_timestamp,
            },
            content,
        )
        .await
}

/*
 * Editics
 */

pub async fn workspace_editics_encrypt_batch(
    workspace: Handle,
    document: VlobID,
    flat_cleartexts: &[u8],
    offsets: &[u32],
) -> Result<(IndexInt, Vec<u8>, Vec<u32>), WorkspaceEncryptEditicsError> {
    let workspace = borrow_workspace(workspace)?;

    workspace
        .editics_encrypt_batch(document, flat_cleartexts, offsets)
        .await
}

pub async fn workspace_editics_decrypt_batch(
    workspace: Handle,
    document: VlobID,
    key_index: IndexInt,
    flat_ciphertexts: &[u8],
    offsets: &[u32],
) -> Result<(Vec<u8>, Vec<u32>), WorkspaceDecryptEditicsError> {
    let workspace = borrow_workspace(workspace)?;

    workspace
        .editics_decrypt_batch(document, key_index, flat_ciphertexts, offsets)
        .await
}

#[derive(Debug, thiserror::Error)]
pub enum WorkspaceEditicsGenerateAuthTokenError {
    #[error("Component has stopped")]
    Stopped,
    #[error(transparent)]
    Internal(#[from] anyhow::Error),
}

pub fn workspace_editics_generate_auth_token(
    workspace: Handle,
    document: VlobID,
) -> Result<String, WorkspaceEditicsGenerateAuthTokenError> {
    let workspace = borrow_workspace(workspace)?;

    Ok(libparsec_client_connection::editics_generate_auth_token(
        workspace.device(),
        workspace.realm_id(),
        document,
    ))
}

pub struct WorkspaceEditicsPreparedDocumentSession {
    pub organization_id: OrganizationID,
    pub realm_id: VlobID,
    pub document_id: VlobID,
    pub editics_server_url: Option<String>,
}

pub type WorkspaceEditicsPreparedDocumentSessionError = WorkspaceStatEntryError;

pub async fn workspace_editics_prepare_document_session(
    workspace: Handle,
    path: FsPath,
) -> Result<WorkspaceEditicsPreparedDocumentSession, WorkspaceEditicsPreparedDocumentSessionError> {
    let (client_handle, workspace) = borrow_from_handle(workspace, |x| match x {
        HandleItem::Workspace {
            client,
            workspace_ops,
            ..
        } => Some((*client, workspace_ops.clone())),
        _ => None,
    })?;
    let client = borrow_from_handle(client_handle, |x| match x {
        HandleItem::Client { client, .. } => Some(client.clone()),
        _ => None,
    })?;

    let organization_id = client.organization_id().to_owned();
    let realm_id = workspace.realm_id();
    let document_id = workspace.stat_entry(&path).await?.id();

    let editics_server_url = {
        let editics_server_urls = client.server_organization_config().editics_server_urls;
        match editics_server_urls.len() {
            // Editics disabled on server side
            0 => None,
            // Single editics server: no sharding
            1 => Some(
                editics_server_urls
                    .into_iter()
                    .next()
                    .expect("already checked"),
            ),
            // Multiple editics server: run the sharding algorithm
            editics_server_urls_count => {
                let index = editics_compute_sharding_index(
                    editics_server_urls_count
                        .try_into()
                        .expect("already checked"),
                    &organization_id,
                    realm_id,
                    document_id,
                );
                Some(
                    editics_server_urls
                        .into_iter()
                        .nth(index)
                        .expect("already checked"),
                )
            }
        }
    };

    Ok(WorkspaceEditicsPreparedDocumentSession {
        organization_id,
        realm_id,
        document_id,
        editics_server_url,
    })
}
