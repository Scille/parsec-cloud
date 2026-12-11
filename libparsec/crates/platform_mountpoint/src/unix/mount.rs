// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

#[cfg(target_os = "macos")]
use std::os::macos::fs::MetadataExt;

#[cfg(target_os = "linux")]
use std::os::linux::fs::MetadataExt;

use std::{
    ffi::CString,
    io::ErrorKind,
    os::unix::ffi::OsStrExt,
    path::{Path, PathBuf},
    process::Command,
    sync::Arc,
};

use libparsec_client::MountpointMountStrategy;
use libparsec_types::prelude::*;

#[derive(Debug)]
pub struct Mountpoint {
    path: std::path::PathBuf,
    session_loop: Option<fuser::BackgroundSession>,
}

/// Maximum time given to the FUSE session to complete its teardown when
/// unmounting a mountpoint, before finishing the teardown in the background
/// instead.
const FUSE_SESSION_JOIN_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(5);

impl Mountpoint {
    pub fn path(&self) -> &std::path::Path {
        &self.path
    }

    pub fn to_os_path(&self, parsec_path: &FsPath) -> std::path::PathBuf {
        let mut path = self.path.to_owned();
        path.extend(parsec_path.parts().iter().map(|part| part.as_ref()));
        path
    }

    pub async fn mount(
        ops: Arc<libparsec_client::workspace::WorkspaceOps>,
    ) -> anyhow::Result<Self> {
        let (workspace_name, is_read_only) = ops.get_workspace_external_info(|info| {
            (info.entry.name.clone(), info.entry.is_read_only())
        });
        log::debug!("Mount workspace {workspace_name} (read only={is_read_only})");
        let filesystem = super::filesystem::Filesystem::new(
            ops.clone(),
            tokio::runtime::Handle::current(),
            is_read_only,
        );
        Self::do_mount(
            &ops.config().mountpoint_mount_strategy,
            filesystem,
            workspace_name,
            is_read_only,
        )
        .await
    }

    pub async fn mount_history(
        ops: Arc<libparsec_client::workspace_history::WorkspaceHistoryOps>,
        mountpoint_name_hint: EntryName,
    ) -> anyhow::Result<Self> {
        let filesystem =
            super::history::Filesystem::new(ops.clone(), tokio::runtime::Handle::current());
        Self::do_mount(
            &ops.config().mountpoint_mount_strategy,
            filesystem,
            mountpoint_name_hint,
            true,
        )
        .await
    }

    async fn do_mount<FS: fuser::Filesystem + Send + 'static>(
        mount_strategy: &MountpointMountStrategy,
        filesystem: FS,
        workspace_name: EntryName,
        is_read_only: bool,
    ) -> anyhow::Result<Self> {
        let mountpoint_base_dir = match mount_strategy {
            MountpointMountStrategy::Directory { base_dir } => base_dir.clone(),
            MountpointMountStrategy::DriveLetter => {
                return Err(anyhow::anyhow!("Mount strategy not supported !"));
            }
            MountpointMountStrategy::Disabled => return Err(anyhow::anyhow!("Mount disabled !")),
        };

        let mount_path = create_suitable_mountpoint_dir(&mountpoint_base_dir, &workspace_name)
            .await
            .map(|(p, _)| p)
            .context("cannot create mountpoint dir")?;

        Self::do_mount_at_path(mount_path, workspace_name, filesystem, is_read_only).await
    }

    pub async fn mount_at_path(
        ops: Arc<libparsec_client::workspace::WorkspaceOps>,
        path: PathBuf,
    ) -> anyhow::Result<Self> {
        let (workspace_name, is_read_only) = ops.get_workspace_external_info(|info| {
            (info.entry.name.clone(), info.entry.is_read_only())
        });
        log::debug!("Mount workspace {workspace_name} (read only={is_read_only})");
        let filesystem = super::filesystem::Filesystem::new(
            ops,
            tokio::runtime::Handle::current(),
            is_read_only,
        );
        Self::do_mount_at_path(path, workspace_name, filesystem, is_read_only).await
    }

    async fn do_mount_at_path<FS: fuser::Filesystem + Send + 'static>(
        mount_path: PathBuf,
        workspace_name: EntryName,
        filesystem: FS,
        is_read_only: bool,
    ) -> anyhow::Result<Self> {
        let initial_st_dev = tokio::fs::metadata(&mount_path).await?.st_dev();

        // Mount operation consist of blocking code, so run it in a thread
        tokio::task::spawn_blocking(move || {
            log::debug!("Will mount {workspace_name} at {}", mount_path.display());

            let session_config = {
                let mut cfg = fuser::Config::default();
                cfg.mount_options = vec![
                    fuser::MountOption::FSName("parsec".into()),
                    #[cfg(target_os = "macos")]
                    fuser::MountOption::CUSTOM(format!("volname={workspace_name}")),
                    fuser::MountOption::DefaultPermissions,
                    fuser::MountOption::NoSuid,
                    fuser::MountOption::Async,
                    #[cfg(not(skip_fuse_atime_option))]
                    fuser::MountOption::Atime,
                    #[cfg(skip_fuse_atime_option)]
                    fuser::MountOption::NoAtime,
                    fuser::MountOption::Exec,
                    // TODO: Should detect and re-mount when the workspace switched between read-only and read-write
                    if is_read_only {
                        fuser::MountOption::RO
                    } else {
                        fuser::MountOption::RW
                    },
                    fuser::MountOption::NoDev,
                ];
                cfg.acl = cfg_select! {
                    target_os = "macos" => fuser::SessionACL::All,
                    _ => fuser::SessionACL::Owner,
                };
                cfg.n_threads = Some(1);
                cfg.clone_fd = true;
                cfg
            };

            let session = fuser::Session::new(filesystem, &mount_path, &session_config)
                .context("creating fuser session")?;

            let session_loop = session.spawn().context("starting fuser session")?;

            // Poll the FS to check if the mountpoint has appeared
            // (`st_dev` is the device number of the filesystem, hence it will change after unmounting)
            // Notes:
            // - We only wait for a limited amount of time to avoid ending up in a deadlock
            //   given this part is more of a best-effort mechanism to try to have the mountpoint ready
            //   when our function returns.
            // - Root folder of the workspace is guaranteed to be available in local, so we can
            //   consider the poll operation always resolves fast (i.e. no manifest need to be
            //   fetched from the server).

            for _ in 0..100 {
                log::debug!("polling for the start...");
                if let Ok(new_st_dev) = std::fs::metadata(&mount_path).map(|stat| stat.st_dev())
                    && new_st_dev != initial_st_dev
                {
                    break;
                }
                std::thread::sleep(std::time::Duration::from_millis(30));
            }
            log::info!("mountpoint is ready at '{}'!", mount_path.display());

            Ok(Mountpoint {
                path: mount_path,
                session_loop: Some(session_loop),
            })
        })
        .await
        .context("cannot run mount task")?
    }

    pub async fn unmount(self) -> anyhow::Result<()> {
        self.unmount_with_options(crate::UnmountOptions { remove_dir: true })
            .await
    }

    pub async fn unmount_with_options(
        mut self,
        options: crate::UnmountOptions,
    ) -> anyhow::Result<()> {
        // Unmount operation consist of blocking code, so run it in a thread
        tokio::task::spawn_blocking(move || {
            if let Some(session_loop) = self.session_loop.take() {
                match unmount_session_and_join(
                    session_loop,
                    &self.path,
                    Some(FUSE_SESSION_JOIN_TIMEOUT),
                ) {
                    // Note: the `TimedOut` outcome is not an error, the FUSE session
                    // teardown is simply left finishing in the background (the
                    // session exits by itself once the last file descriptor on
                    // the unmounted filesystem is closed).
                    UnmountOutcome::Unmounted | UnmountOutcome::TimedOut => (),
                    UnmountOutcome::Failed(err) => return Err(err),
                }
            }

            // We do the same as WinFSP: remove the directory.
            // (and given this is more of a nice to have feature, we ignore any error)
            if options.remove_dir {
                let _ = std::fs::remove_dir(&self.path);
            }

            Ok(())
        })
        .await
        .context("cannot run unmount task")?
    }
}

impl Drop for Mountpoint {
    fn drop(&mut self) {
        if let Some(session_loop) = self.session_loop.take() {
            // `unmount` hasn't been called, the two reasons for that are:
            // - a panic occurred
            // - WorkspaceOps is stopped from libparsec high level API (in that case,
            //   all the workspace's mountpoints are dropped as a fast-close mechanism)
            //
            // In both cases, we must unmount the filesystem in best effort (i.e. we
            // cannot do anything if errors occur) and we shouldn't block if the umount
            // gets stuck.
            match unmount_session_and_join(session_loop, &self.path, None) {
                UnmountOutcome::Unmounted => (),
                UnmountOutcome::TimedOut => log::warn!(
                    "FUSE session for mountpoint '{}' is still in use, its teardown \
                     will finish in the background",
                    self.path.display()
                ),
                UnmountOutcome::Failed(e) => {
                    log::warn!("Failed to unmount and join fuser session: {e}");
                }
            }

            // We do the same as WinFSP: remove the directory.
            let _ = std::fs::remove_dir(&self.path);
        }
    }
}

/// Outcome of unmounting a FUSE mountpoint and joining its session.
#[derive(Debug)]
enum UnmountOutcome {
    /// The mountpoint has been unmounted and the FUSE session has exited (or,
    /// on a fire-and-forget unmount, its teardown has been left finishing in
    /// the background).
    Unmounted,
    /// The mountpoint has been (lazily) unmounted, but the FUSE session was
    /// still running when the join timeout was reached (i.e. the unmounted
    /// filesystem is still in use, e.g. a document left open by the user);
    /// its teardown is left finishing in the background (the session exits by
    /// itself once the last file descriptor is closed).
    TimedOut,
    /// The mountpoint could not be unmounted, or the FUSE session exited with
    /// an error.
    Failed(anyhow::Error),
}

/// Unmount the FUSE filesystem in a way that cannot block forever, bounded by
/// `join_timeout`.
///
/// Note: contrary to Linux (see below), the mountpoint is not unmounted
/// separately here: fuser's `umount_and_join` already handles the unmount
/// (a force unmount on macOS) and is itself bounded (i.e. it gives up on
/// joining the session thread after a few seconds and returns an error when
/// the filesystem is still in use).
#[cfg(target_os = "macos")]
fn unmount_session_and_join(
    session_loop: fuser::BackgroundSession,
    _mountpoint_path: &Path,
    join_timeout: Option<std::time::Duration>,
) -> UnmountOutcome {
    let (session_stopped_tx, session_stopped_rx) = std::sync::mpsc::channel::<anyhow::Result<()>>();
    std::thread::spawn(move || {
        let outcome = session_loop
            .umount_and_join()
            .context("cannot unmount and join fuser session");
        let _ = session_stopped_tx.send(outcome);
    });

    let Some(join_timeout) = join_timeout else {
        // Fire-and-forget: the unmount and the FUSE session join are left
        // finishing in the background.
        return UnmountOutcome::Unmounted;
    };

    match session_stopped_rx.recv_timeout(join_timeout) {
        // The FUSE session exited as expected, report the outcome
        Ok(Ok(())) => UnmountOutcome::Unmounted,
        Ok(Err(err)) => UnmountOutcome::Failed(err),
        // The FUSE session is still running (i.e. the unmounted filesystem
        // is still in use), let its join finish in the background (the session
        // will exit by itself once the last file descriptor is closed).
        Err(_) => {
            log::warn!(
                "FUSE session is still in use (i.e. open file descriptors on the \
                 unmounted filesystem), its teardown will finish in the background"
            );
            UnmountOutcome::TimedOut
        }
    }
}

/// Unmount the FUSE filesystem in a way that cannot block forever when the
/// mountpoint is busy (i.e. some file descriptors are still open in the
/// mounted workspace, e.g. a document left open by the user):
#[cfg(target_os = "linux")]
fn unmount_session_and_join(
    session_loop: fuser::BackgroundSession,
    mountpoint_path: &Path,
    join_timeout: Option<std::time::Duration>,
) -> UnmountOutcome {
    // 1) Lazily unmount the mountpoint (never blocks)
    // This should release the mountpoint from the namespace right away (the
    // filesystem keeps serving the already opened file descriptors from the
    // now detached mount, and the FUSE session exits by itself once the last
    // one is closed).

    if let Err(err) = unmount_mountpoint_path(mountpoint_path) {
        // This should not happen (i.e. we have been able to mount in the first
        // place, so the unmount helper should be available too), but just in
        // case fallback on the regular unmount+join (which is blocking, but
        // there is nothing better to do here).
        log::warn!("Cannot lazily unmount {}: {err}", mountpoint_path.display());
        return match session_loop.umount_and_join() {
            Ok(()) => UnmountOutcome::Unmounted,
            Err(err) => UnmountOutcome::Failed(
                anyhow::Error::new(err).context("cannot unmount and join fuser session"),
            ),
        };
    }

    // 2) Join the FUSE session without blocking forever

    let (session_stopped_tx, session_stopped_rx) = std::sync::mpsc::channel::<anyhow::Result<()>>();
    std::thread::spawn(move || {
        let outcome = session_loop
            .umount_and_join()
            .context("cannot unmount and join fuser session");
        let _ = session_stopped_tx.send(outcome);
    });

    let Some(join_timeout) = join_timeout else {
        // Fire-and-forget: the FUSE session exits by itself once the last
        // file descriptor on the (now detached) mount is closed.
        return UnmountOutcome::Unmounted;
    };

    match session_stopped_rx.recv_timeout(join_timeout) {
        // The FUSE session exited as expected, report the outcome
        Ok(Ok(())) => UnmountOutcome::Unmounted,
        Ok(Err(err)) => UnmountOutcome::Failed(err),
        // The FUSE session is still running (i.e. the lazily unmounted
        // filesystem is still in use), let its join finish in the background
        // (the session will exit by itself once the last file descriptor is
        // closed).
        Err(_) => {
            log::warn!(
                "FUSE session for mountpoint '{}' is still in use (i.e. open file \
                 descriptors on the lazily unmounted filesystem), its teardown will \
                 finish in the background",
                mountpoint_path.display()
            );
            UnmountOutcome::TimedOut
        }
    }
}

/// Best effort unmount of a mountpoint path, without any FUSE session handle
/// (i.e. typically a mountpoint leftover from a previous Parsec process that
/// crashed without properly unmounting).
///
/// The unmount is lazy whenever possible, so it succeeds even when the mountpoint
///  is busy: the mountpoint is immediately released from the namespace, and the
///  FUSE filesystem keeps serving the already opened file descriptors from the
/// (now detached) mount until the last one is closed (at which point the FUSE
/// session exits by itself).
fn unmount_mountpoint_path(mountpoint_path: &Path) -> anyhow::Result<()> {
    // 1) Try to do the unmount ourselves with the unmount syscall
    //
    // Note: this only works when running as root (or with the appropriate
    // capabilities), otherwise it fails with `EPERM` and we have to rely on
    // the setuid-root `fusermount` helper (as `fuser` itself does).
    let c_mountpoint_path = CString::new(mountpoint_path.as_os_str().as_bytes())
        .map_err(|_| anyhow::anyhow!("Invalid mountpoint path"))?;
    // SAFETY: the unmount syscall takes a NUL-terminated path (which `CString`
    // guarantees) and a constant flags value, so there is nothing here that
    // could lead to undefined behavior.
    #[cfg(target_os = "linux")]
    let unmount_result = unsafe { libc::umount2(c_mountpoint_path.as_ptr(), libc::MNT_DETACH) };
    #[cfg(target_os = "macos")]
    let unmount_result = unsafe { libc::unmount(c_mountpoint_path.as_ptr(), libc::MNT_FORCE) };
    if unmount_result == 0 {
        return Ok(());
    }
    let unmount_syscall_error = std::io::Error::last_os_error();

    // 2) Otherwise rely on the setuid-root `fusermount` helper in lazy mode
    #[cfg(target_os = "linux")]
    {
        match Command::new("fusermount")
            .arg("-uz")
            .arg(mountpoint_path)
            .status()
        {
            Ok(status) if status.success() => return Ok(()),
            // The helper is not available, try the next strategy
            Err(err) if err.kind() == ErrorKind::NotFound => (),
            // The helper exists but cannot be executed
            Err(err) => return Err(anyhow::anyhow!("Cannot execute fusermount: {err}")),
            Ok(status) => log::warn!(
                "Bad exit status when lazily unmounting {} with fusermount: {status}",
                mountpoint_path.display()
            ),
        }
    }

    // 3) Last resort: the regular `umount` command
    match Command::new("umount").arg(mountpoint_path).status() {
        Ok(status) if status.success() => Ok(()),
        Ok(status) => Err(anyhow::anyhow!(
            "Cannot unmount {}: umount exited with status {status} \
             (unmount syscall error: {unmount_syscall_error})",
            mountpoint_path.display(),
        )),
        Err(err) => Err(anyhow::anyhow!(
            "Cannot unmount {}: unmount syscall error: {unmount_syscall_error}, \
             umount command error: {err}",
            mountpoint_path.display(),
        )),
    }
}

/// Cleanup mountpoint base directory
///
/// This routine ensures the base mountpoint directory does not contain
/// regular empty directories or artifacts from previously mounted workspaces.
///
/// To prevent data loss, non-empty directories are left untouched.
///
/// Essentially, the following is applied to entries in the base mountpoint dir:
/// - Regular file --> skip
/// - Regular empty directory --> remove
/// - Regular non-empty directory --> skip
/// - Directory of a valid mountpoint (empty or not) --> skip
/// - Directory of an invalid mountpoint (artifact) --> unmount + remove
///
/// A directory is considered an artifact when their metadata (stat) cannot be
/// obtained. This is typically the case when Parsec app crashes and workspaces
/// are not properly unmounted.
pub async fn clean_base_mountpoint_dir(
    mountpoint_base_path: std::path::PathBuf,
) -> anyhow::Result<(), libparsec_types::anyhow::Error> {
    log::trace!("Starting clean_base_mountpoint_dir");

    // Check if path is not empty
    if mountpoint_base_path.components().next().is_none() {
        log::error!(
            "Base home dir cleanup, invalid path: {}",
            mountpoint_base_path.display()
        );
        return Ok(());
    }

    tokio::task::spawn_blocking(move || {
        // Obtain metadata for base mountpoint dir and iterate over its entries.
        //
        // Note that if metadata or read fail on base mountpoint dir there is no
        // much we can do so errors are propagated.
        let base_metadata = std::fs::metadata(&mountpoint_base_path)?;
        for entry in std::fs::read_dir(&mountpoint_base_path)?
            .flatten()
        {
            let entry_path = entry.path();
            log::debug!("Base home dir cleanup, processing: {}", entry_path.display());

            let ws_metadata = match std::fs::metadata(&entry_path) {
                Ok(ws_metadata) => ws_metadata,
                Err(_) => {
                    // If dir metadata cannot be obtained, it is most likely
                    // an artifact from a previously mounted workspace
                    // (e.g. Parsec crashed without properly unmounting).
                    // The only way to remove it is to manually force unmount.
                    log::debug!("Base home dir cleanup, unmounting: {}", entry_path.display());
                    if let Err(err) = unmount_mountpoint_path(&entry_path) {
                        log::warn!(
                            "Failed to unmount path {}: {err}, skipping ...",
                            entry_path.display()
                        );
                        continue;
                    }

                    // Now that is unmounted, it should be safe to obtain metadata
                    match std::fs::metadata(&entry_path){
                        Ok(ws_metadata) => ws_metadata,
                        Err(err) =>
                        {
                            // Ouch... still an error, let's just skip this directory.
                            log::warn!(
                                "Base home dir cleanup, failed to get metadata after unmount: {} ({err})",
                                entry_path.display()
                            );
                            continue;
                        }
                    }
                }
            };

            // Skip if not a directory
            // NOTE: this filter cannot be applied during the for entry iterator (above)
            //       because is_dir depends on obtaining entry metadata which, as seen
            //       above, will fail on artifacts (and therefore skip them!)
            if !entry_path.is_dir(){
                continue;
            }

            // Only regular directories should be considered (that is, directories that do
            // not correspond to a valid workspace mountpoint!). For that, their device
            // must be equal to the base mountpoint directory.
            if ws_metadata.st_dev() == base_metadata.st_dev() {
                if std::fs::read_dir(&entry_path)?.next().is_none() {
                    // Empty directory, safe to remove it!
                    if let Err(err) = std::fs::remove_dir(&entry_path) {
                        log::error!(
                            "Base home dir cleanup, could not remove empty directory: {} ({err})",
                            entry_path.display(),
                        );
                    }
                } else {
                    // Non-empty directory likely means it was created by the user.
                    // Let's skip it to prevent data loss.
                    log::warn!(
                        "Base home dir cleanup, skipping non-empty directory: {}",
                        entry_path.display(),
                    );
                }
            }
        }
        Ok(())
    })
    .await
    .context("cannot run clean_base_mountpoint_dir task")?
}

/// Find a suitable path to mount the workspace.
///
/// The checks performed here are not atomic (and the mount operation is not
/// itself atomic anyway), hence there are still some edge-cases where the
/// mountpoint can crash due to concurrent changes on the mountpoint path.
async fn create_suitable_mountpoint_dir(
    base_mountpoint_path: &std::path::Path,
    workspace_name: &EntryName,
) -> anyhow::Result<(std::path::PathBuf, u64)> {
    log::trace!("Starting create_suitable_mountpoint_dir");
    // In case of hard crash, it's possible the FUSE mountpoint is still mounted
    // but points to nothing. In such case any FS operation on it will fail.
    // For this reason, we cannot consider FS errors as rare & unexpected and let
    // them bubble up. Instead we accept them and try to mount somewhere else.
    macro_rules! ok_or_continue {
        ($outcome:expr) => {
            if let Ok(outcome) = $outcome {
                outcome
            } else {
                continue;
            }
        };
    }

    //`EntryName` format is fully compatible with UNIX path format, so we should always
    // be able to convert workspace name into a single component relative path.
    assert!(
        // `Some(...)` means the path is a relative one with a single component, (while
        // `None` would have meant the path is an absolute one with a single component).
        Path::new(workspace_name.as_ref()).parent() == Some(Path::new("")),
        "Workspace name `{workspace_name:?}` cannot form a valid path item"
    );

    tokio::fs::create_dir_all(base_mountpoint_path).await?;
    let base_st_dev = std::fs::metadata(base_mountpoint_path)?.st_dev();

    for attempt in 1.. {
        let mountpoint_path = if attempt == 1 {
            base_mountpoint_path.join(workspace_name.as_ref())
        } else {
            base_mountpoint_path.join(format!("{workspace_name} ({attempt})"))
        };

        // On POSIX systems, mounting target must exists
        ok_or_continue!(
            tokio::fs::create_dir_all(&mountpoint_path)
                .await
                .inspect_err(|e| log::warn!(
                    "Failed to create directory for mount path '{}': {e}",
                    mountpoint_path.display()
                ))
        );

        let initial_st_dev = ok_or_continue!(tokio::fs::metadata(&mountpoint_path).await).st_dev();

        if initial_st_dev != base_st_dev {
            log::warn!(
                "Mount path '{}' seems to be already in use, will look for another",
                mountpoint_path.display()
            );
            continue;
        }

        if ok_or_continue!(tokio::fs::read_dir(&mountpoint_path).await)
            .next_entry()
            .await?
            .is_some()
        {
            log::warn!("Mount path '{}' is not empty", mountpoint_path.display());
            continue;
        }

        return Ok((mountpoint_path, initial_st_dev));
    }

    unreachable!()
}
