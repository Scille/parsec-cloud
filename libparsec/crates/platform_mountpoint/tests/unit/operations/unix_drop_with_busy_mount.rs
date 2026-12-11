// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use std::time::Duration;

use libparsec_tests_fixtures::prelude::*;
use libparsec_types::prelude::*;

use super::utils::start_client_with_mountpoint_base_dir;
use crate::Mountpoint;

// The multi-threaded tokio runtime is required here, given the test thread
// does blocking FUSE filesystem calls (e.g. `std::fs::File::create` on the
// mountpoint) whose handling needs the tokio runtime to keep running.
#[parsec_test(testbed = "minimal_client_ready", tokio_flavor = "multi_thread")]
async fn drop_with_busy_mountpoint_should_not_hang(tmp_path: TmpPath, env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let mountpoint_base_dir = tmp_path.join("base");
    let client =
        start_client_with_mountpoint_base_dir(env, mountpoint_base_dir, "alice@dev1").await;
    let wksp1_ops = client.start_workspace(wksp1_id).await.unwrap();

    let mountpoint = Mountpoint::mount(wksp1_ops).await.unwrap();
    let mountpoint_path = mountpoint.path().to_owned();

    // Keep file descriptors open on the mounted filesystem (a handle on the
    // mountpoint root directory and a newly created file), so the mountpoint
    // is busy and cannot be unmounted.
    let busy_dir_fd = std::fs::File::open(&mountpoint_path).unwrap();
    let busy_file_fd = std::fs::File::create(mountpoint_path.join("busy.txt")).unwrap();

    // Sanity check: the mountpoint is indeed busy, i.e. a regular unmount
    // fails (otherwise this test would silently pass without testing anything)
    assert!(
        !std::process::Command::new("fusermount")
            // Don't pass `-z` (i.e. lazy mode) to fail on busy mountpoint
            .args(["-u", mountpoint_path.to_str().unwrap()])
            .status()
            .unwrap()
            .success(),
    );

    // Drop the mountpoint in a separate thread, as `client_stop` does when it
    // closes the client's related handles (note the drop is a blocking
    // operation that does not require any async runtime).
    let (dropped_tx, dropped_rx) = std::sync::mpsc::channel::<()>();
    std::thread::spawn(move || {
        drop(mountpoint);
        let _ = dropped_tx.send(());
    });

    match dropped_rx.recv_timeout(Duration::from_secs(10)) {
        Ok(()) => {
            // `Mountpoint::drop` properly handled the busy mountpoint \o/
        }
        Err(_) => {
            // Best effort cleanup so the test process can terminate: close the
            // busy file descriptors and lazy-unmount, which unblocks the stuck
            // `umount_and_join` in the drop thread.
            drop(busy_file_fd);
            drop(busy_dir_fd);
            let _ = std::process::Command::new("fusermount")
                .args(["-uz", mountpoint_path.to_str().unwrap()])
                .status();
            panic!(
                "Mountpoint::drop did not complete within 10s: the FUSE unmount hangs \
                 forever on a busy mountpoint"
            );
        }
    }
}
