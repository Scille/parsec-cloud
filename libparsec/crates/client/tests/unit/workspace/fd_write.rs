// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

// TODO: test write buffer under constrained_io

use std::sync::Arc;

use libparsec_tests_fixtures::prelude::*;
use libparsec_types::prelude::*;

use super::utils::{restart_workspace_ops, workspace_ops_factory};
use crate::{
    EventWorkspaceOpsOutboundSyncNeeded, WorkspaceOps,
    workspace::{EntryStat, OpenOptions, WorkspaceFdWriteError},
};

async fn open_for_read(ops: &WorkspaceOps, file_id: VlobID) -> FileDescriptor {
    let options = OpenOptions {
        read: true,
        write: false,
        truncate: false,
        create: false,
        create_new: false,
    };
    ops.open_file_by_id(file_id, options).await.unwrap()
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn ok(
    #[values(
    // "file_does_not_exist",
    "file_exists_offset_too_high",
    // "file_exists_overwrite",
    // "file_exists_truncate",
)]
    kind: &str,
    env: &TestbedEnv,
) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id.to_owned()).await;

    // 1) Open the file and do the write

    let (options, path, offset, expected_content) = {
        let mut options = OpenOptions {
            read: false,
            write: true,
            truncate: false,
            create: false,
            create_new: false,
        };
        match kind {
            "file_does_not_exist" => {
                options.create = true;
                (options, "/new.txt", 0, b"new".as_ref())
            }
            "file_exists_offset_too_high" => {
                (options, "/bar.txt", 13, b"hello world\x00\x00new".as_ref())
            }
            // cspell:disable-next-line
            "file_exists_overwrite" => (options, "/bar.txt", 0, b"newlo world".as_ref()),
            "file_exists_truncate" => {
                options.truncate = true;
                (options, "/bar.txt", 0, b"new".as_ref())
            }
            unknown => panic!("Unknown kind: {unknown}"),
        }
    };
    let (fd1, file_id) = ops
        .open_file_and_get_id(path.parse().unwrap(), options)
        .await
        .unwrap();
    p_assert_eq!(fd1.0, 1);

    let mut spy = ops.event_bus.spy.start_expecting();

    let written = ops.fd_write(fd1, offset, b"new").await.unwrap();
    p_assert_eq!(written, 3);

    spy.assert_no_events(); // Event is only triggered on file close

    // 2) Check the file contains the expected content

    let fd2 = open_for_read(&ops, file_id).await;
    p_assert_eq!(fd2.0, 2);
    let mut buf = Vec::with_capacity(expected_content.len());
    let read = ops
        .fd_read(fd2, 0, expected_content.len() as u64, &mut buf)
        .await
        .unwrap();
    p_assert_eq!(buf, expected_content);
    p_assert_eq!(read, expected_content.len() as u64);

    // 3) Ensure the write is not tied to file descriptor not being closed

    ops.fd_close(fd1).await.unwrap();
    ops.fd_close(fd2).await.unwrap();
    // All file descriptors are closed: now the event is broadcasted !
    spy.assert_next(|e: &EventWorkspaceOpsOutboundSyncNeeded| {
        p_assert_eq!(e.realm_id, wksp1_id);
        p_assert_eq!(e.entry_id, file_id);
    });

    let fd3 = open_for_read(&ops, file_id).await;
    p_assert_eq!(fd3.0, 3);
    let mut buf = Vec::with_capacity(expected_content.len());
    let read = ops
        .fd_read(fd3, 0, expected_content.len() as u64, &mut buf)
        .await
        .unwrap();
    p_assert_eq!(buf, expected_content);
    p_assert_eq!(read, expected_content.len() as u64);

    ops.fd_close(fd3).await.unwrap();

    // 4) Restart the workspace to ensure the write is persistent

    let ops = restart_workspace_ops(ops).await;

    let fd4 = open_for_read(&ops, file_id).await;
    p_assert_eq!(fd4.0, 1); // New ops, so file descriptor counter is reset
    let mut buf = Vec::with_capacity(expected_content.len());
    let read = ops
        .fd_read(fd4, 0, expected_content.len() as u64, &mut buf)
        .await
        .unwrap();
    p_assert_eq!(buf, expected_content);
    p_assert_eq!(read, expected_content.len() as u64);

    ops.fd_close(fd4).await.unwrap();

    ops.stop().await.unwrap();
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn cursor_not_in_write_mode(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id.to_owned()).await;

    let spy = ops.event_bus.spy.start_expecting();

    let options = OpenOptions {
        read: false,
        write: false,
        truncate: false,
        create: false,
        create_new: false,
    };
    let fd = ops
        .open_file_by_id(wksp1_bar_txt_id, options)
        .await
        .unwrap();
    p_assert_eq!(fd.0, 1);

    let err = ops.fd_write(fd, 0, b"foo").await.unwrap_err();
    spy.assert_no_events();
    p_assert_matches!(err, WorkspaceFdWriteError::NotInWriteMode);

    ops.fd_close(fd).await.unwrap();
    ops.stop().await.unwrap();
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn unknown_file_descriptor(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id.to_owned()).await;

    let spy = ops.event_bus.spy.start_expecting();

    let err = ops
        .fd_write(FileDescriptor(1), 0, b"foo")
        .await
        .unwrap_err();
    spy.assert_no_events();
    p_assert_matches!(err, WorkspaceFdWriteError::BadFileDescriptor);

    ops.stop().await.unwrap();
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn write_zero(
    #[values(
        "write_at_offset_3",
        "write_at_end",
        "write_after_end",
        "write_at_start_and_constrained_io",
        "write_zero_at_end_and_constrained_io",
        "write_data_at_end_and_constrained_io",
        "write_zero_after_end_and_constrained_io",
        "write_data_after_end_and_constrained_io",
        "write_start_eof"
    )]
    kind: &str,
    env: &TestbedEnv,
) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");
    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id.to_owned()).await;

    let options = OpenOptions {
        read: false,
        write: true,
        truncate: false,
        create: false,
        create_new: false,
    };
    let fd = ops
        .open_file_by_id(wksp1_bar_txt_id, options)
        .await
        .unwrap();

    let spy = ops.event_bus.spy.start_expecting();
    let size = match ops.stat_entry_by_id(wksp1_bar_txt_id).await.unwrap() {
        EntryStat::File { size, .. } => size,
        EntryStat::Folder { .. } => unreachable!(),
    };

    match kind {
        "write_at_offset_3" => {
            let written = ops.fd_write(fd, 3, b"").await.unwrap();
            p_assert_eq!(written, 0);
        }
        "write_at_end" => {
            let written = ops.fd_write(fd, size, b"").await.unwrap();
            p_assert_eq!(written, 0);
        }
        "write_after_end" => {
            let written = ops.fd_write(fd, 1000, b"").await.unwrap();
            p_assert_eq!(written, 0);
        }
        "write_at_start_and_constrained_io" => {
            let written = ops.fd_write_constrained_io(fd, 0, b"").await.unwrap();
            p_assert_eq!(written, 0);
        }
        "write_zero_at_end_and_constrained_io" => {
            let written = ops.fd_write_constrained_io(fd, size, b"").await.unwrap();
            p_assert_eq!(written, 0);
        }
        "write_data_at_end_and_constrained_io" => {
            let written = ops
                .fd_write_constrained_io(fd, size, b"abcdef")
                .await
                .unwrap();
            p_assert_eq!(written, 0);
        }
        "write_zero_after_end_and_constrained_io" => {
            let written = ops.fd_write_constrained_io(fd, 1000, b"").await.unwrap();
            p_assert_eq!(written, 0);
        }
        "write_data_after_end_and_constrained_io" => {
            let written = ops
                .fd_write_constrained_io(fd, 1000, b"abcdef")
                .await
                .unwrap();
            p_assert_eq!(written, 0);
        }
        "write_start_eof" => {
            let written = ops.fd_write_start_eof(fd, b"").await.unwrap();
            p_assert_eq!(written, 0);
        }
        unknown => panic!("Unknown kind: {unknown}"),
    }

    ops.fd_close(fd).await.unwrap();
    spy.assert_no_events();

    ops.stop().await.unwrap();
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn write_data(
    #[values(
        "write_at_end",
        "overwrite",
        "constrained_io_overwrite",
        "constrained_io_partial",
        "write_start_eof"
    )]
    kind: &str,
    env: &TestbedEnv,
) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");
    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id.to_owned()).await;

    let options = OpenOptions {
        read: false,
        write: true,
        truncate: false,
        create: false,
        create_new: false,
    };
    let fd = ops
        .open_file_by_id(wksp1_bar_txt_id, options)
        .await
        .unwrap();

    let mut spy = ops.event_bus.spy.start_expecting();
    let size = match ops.stat_entry_by_id(wksp1_bar_txt_id).await.unwrap() {
        EntryStat::File { size, .. } => size,
        EntryStat::Folder { .. } => unreachable!(),
    };

    let expected_content = match kind {
        "write_at_end" => {
            // cspell:disable-next-line
            let written = ops.fd_write(fd, size, b"abcdef").await.unwrap();
            p_assert_eq!(written, 6);
            // cspell:disable-next-line
            b"hello worldabcdef".as_ref()
        }
        "overwrite" => {
            // cspell:disable-next-line
            let written = ops.fd_write(fd, 0, b"abcdef").await.unwrap();
            p_assert_eq!(written, 6);
            // cspell:disable-next-line
            b"abcdefworld".as_ref()
        }
        "constrained_io_overwrite" => {
            // cspell:disable-next-line
            let written = ops.fd_write_constrained_io(fd, 3, b"abcdef").await.unwrap();
            p_assert_eq!(written, 6);
            // cspell:disable-next-line
            b"helabcdefld".as_ref()
        }
        "constrained_io_partial" => {
            // cspell:disable-next-line
            let written = ops.fd_write_constrained_io(fd, 8, b"abcdef").await.unwrap();
            p_assert_eq!(written, 3);
            // cspell:disable-next-line
            b"hello woabc".as_ref()
        }
        "write_start_eof" => {
            // cspell:disable-next-line
            let written = ops.fd_write_start_eof(fd, b"abcdef").await.unwrap();
            p_assert_eq!(written, 6);
            // cspell:disable-next-line
            b"hello worldabcdef".as_ref()
        }
        unknown => panic!("Unknown kind: {unknown}"),
    };

    ops.fd_close(fd).await.unwrap();
    spy.assert_next(|e: &EventWorkspaceOpsOutboundSyncNeeded| {
        p_assert_eq!(e.realm_id, wksp1_id);
        p_assert_eq!(e.entry_id, wksp1_bar_txt_id);
    });

    let fd = open_for_read(&ops, wksp1_bar_txt_id).await;
    let mut content = vec![];
    ops.fd_read(fd, 0, (expected_content.len() * 2) as u64, &mut content)
        .await
        .unwrap();
    p_assert_eq!(content, expected_content);

    ops.stop().await.unwrap();
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn plain_modification_resets_stale_origin(
    #[values("plain_write", "resize", "truncate_on_open", "read_only_open")] kind: &str,
    env: &TestbedEnv,
) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let origin = FileManifestOrigin::Editics {
        timestamp: "2021-01-01T00:00:00Z".parse().unwrap(),
    };

    // 1) Customize testbed: `/bar.txt` has been saved from an Editics
    // collaborative document session, so its local manifest (and its base)
    // carry the corresponding origin.

    env.customize(|builder| {
        builder
            .workspace_data_storage_local_file_manifest_create_or_update(
                "alice@dev1",
                wksp1_id,
                wksp1_bar_txt_id,
                wksp1_id,
            )
            .customize(|e| {
                let manifest = Arc::make_mut(&mut e.local_manifest);
                manifest.origin = origin.clone();
                manifest.base.origin = origin.clone();
            });
    })
    .await;

    // 2) Modify the file through a regular (i.e. non collaborative session) operation

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id.to_owned()).await;

    let write_options = OpenOptions {
        read: false,
        write: true,
        truncate: false,
        create: false,
        create_new: false,
    };
    match kind {
        "plain_write" => {
            let fd = ops
                .open_file_by_id(wksp1_bar_txt_id, write_options)
                .await
                .unwrap();
            ops.fd_write(fd, 0, b"new content").await.unwrap();
            ops.fd_close(fd).await.unwrap();
        }
        "resize" => {
            let fd = ops
                .open_file_by_id(wksp1_bar_txt_id, write_options)
                .await
                .unwrap();
            ops.fd_resize(fd, 2, false).await.unwrap();
            ops.fd_close(fd).await.unwrap();
        }
        "truncate_on_open" => {
            let options = OpenOptions {
                truncate: true,
                ..write_options
            };
            let fd = ops
                .open_file_by_id(wksp1_bar_txt_id, options)
                .await
                .unwrap();
            ops.fd_close(fd).await.unwrap();
        }
        // Control: a read-only open doesn't modify the content, the origin is kept
        "read_only_open" => {
            let fd = open_for_read(&ops, wksp1_bar_txt_id).await;
            ops.fd_close(fd).await.unwrap();
        }
        unknown => panic!("Unknown kind: {unknown}"),
    }

    // 3) Check the origin of the stored manifest

    let manifest = match ops.store.get_manifest(wksp1_bar_txt_id).await.unwrap() {
        ArcLocalChildManifest::File(m) => m,
        m => panic!("Expected file, got: {m:?}"),
    };
    match kind {
        "read_only_open" => p_assert_eq!(manifest.origin, origin),
        // Any content modification resets the stale origin, otherwise it would
        // be carried over to the new manifest version and could cause a sync
        // conflict to be wrongly resolved in favor of an older collaborative
        // session save (see `merge_local_file_manifest`).
        _ => p_assert_eq!(manifest.origin, FileManifestOrigin::Default),
    }

    ops.stop().await.unwrap();
}
