// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use std::{os::fd::AsRawFd, path::PathBuf, sync::Arc};

use libparsec_client::WorkspaceOps;
use libparsec_tests_fixtures::{TestbedEnv, TmpPath, tmp_path};
use libparsec_tests_lite::{p_assert_eq, parsec_test};

use crate::operations::utils::mount_and_test;

#[parsec_test(testbed = "minimal_client_ready")]
async fn poll_falls_back_to_ready(tmp_path: TmpPath, env: &TestbedEnv) {
    mount_and_test!(
        env,
        &tmp_path,
        |_client, _wksp1_ops: Arc<WorkspaceOps>, mountpoint_path: PathBuf| async move {
            let file_path = mountpoint_path.join("bar.txt");
            tokio::fs::write(&file_path, b"hello").await.unwrap();

            // Ensure the synchronous libc::poll syscall cannot stall a single-threaded Tokio test
            // executor while the FUSE background thread processes the FUSE_POLL request.
            tokio::task::spawn_blocking(move || {
                let file = std::fs::File::open(&file_path).unwrap();
                let mut pfd = libc::pollfd {
                    fd: file.as_raw_fd(),
                    events: libc::POLLIN | libc::POLLOUT,
                    revents: 0,
                };

                // First call triggers `FUSE_POLL` -> `ENOSYS`; the kernel caches this
                // and falls back to reporting the regular file as immediately ready.
                // Second call verifies subsequent polls continue succeeding via fallback.
                for _ in 0..2 {
                    pfd.revents = 0;
                    #[expect(clippy::undocumented_unsafe_blocks)]
                    let ret = unsafe { libc::poll(&mut pfd, 1, 100) };
                    p_assert_eq!(ret, 1);

                    // Checking revents:
                    // - confirm the kernel reports the file as readable and writable (POLLIN | POLLOUT)
                    p_assert_eq!(
                        pfd.revents & (libc::POLLIN | libc::POLLOUT),
                        libc::POLLIN | libc::POLLOUT
                    );
                    // - with no error or invalid-descriptor flags (POLLERR | POLLHUP | POLLNVAL).
                    p_assert_eq!(
                        pfd.revents & (libc::POLLERR | libc::POLLHUP | libc::POLLNVAL),
                        0
                    );
                }
            })
            .await
            .unwrap();
        }
    );
}
