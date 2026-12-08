// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use std::sync::Arc;

use libparsec_tests_fixtures::prelude::*;
use libparsec_types::prelude::*;

use super::utils::workspace_ops_factory;
use crate::{
    EventWorkspaceOpsOutboundSyncNeeded, WorkspaceOps,
    workspace::{OpenOptions, WorkspaceFdResizeError},
};

#[parsec_test(testbed = "minimal_client_ready")]
async fn ok(#[values("shrink", "grow")] kind: &str, env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    // Give a custom origin to the file manifest, it should be overwritten by our write
    let origin = FileContentOrigin::Editics {
        timestamp: "2021-01-01T00:00:00Z".parse().unwrap(),
    };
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
                manifest.content_origin = origin.clone();
                manifest.base.content_origin = origin.clone();
            });
    })
    .await;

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

    let expected_content = match kind {
        "shrink" => {
            ops.fd_resize(fd, 1, false).await.unwrap();
            b"h".as_ref()
        }
        "grow" => {
            ops.fd_resize(fd, 15, false).await.unwrap();
            b"hello world\x00\x00\x00\x00".as_ref()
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

    // Check manifest origin has been overwritten
    p_assert_matches!(
        ops.store.get_manifest(wksp1_bar_txt_id).await.unwrap(),
        ArcLocalChildManifest::File(m) if m.content_origin == FileContentOrigin::Default
    );

    ops.stop().await.unwrap();
}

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

    let err = ops.fd_resize(fd, 0, false).await.unwrap_err();
    spy.assert_no_events();
    p_assert_matches!(err, WorkspaceFdResizeError::NotInWriteMode);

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
        .fd_resize(FileDescriptor(1), 0, false)
        .await
        .unwrap_err();
    spy.assert_no_events();
    p_assert_matches!(err, WorkspaceFdResizeError::BadFileDescriptor);

    ops.stop().await.unwrap();
}
