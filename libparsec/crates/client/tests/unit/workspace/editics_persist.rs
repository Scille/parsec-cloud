// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use std::sync::Arc;

use libparsec_client_connection::{
    protocol::authenticated_cmds, test_register_low_level_send_hook_default,
    test_register_send_hook, test_register_sequence_of_send_hooks,
    test_send_hook_realm_get_keys_bundle, test_send_hook_vlob_read_batch,
};
use libparsec_tests_fixtures::prelude::*;
use libparsec_types::prelude::*;

use super::utils::workspace_ops_factory;
use crate::{
    EventWorkspaceOpsOutboundSyncNeeded,
    workspace::{
        EditicsPersistDocumentOutcome, MoveEntryMode, OpenOptions,
        WorkspaceEditicsPersistDocumentError,
    },
};

#[parsec_test(testbed = "minimal_client_ready")]
async fn ok(
    #[values(
        "single_persist",
        "superseded_persist_with_older_timestamp",
        "superseded_persist_with_same_timestamp",
        "superseding_persist_with_more_recent_timestamp"
    )]
    kind: &str,
    env: &TestbedEnv,
) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let alice = env.local_device("alice@dev1");
    let wksp1_ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    const FIRST_CONTENT: &[u8] = b"<first content>";
    const SECOND_CONTENT: &[u8] = b"<second content>";
    let first_editics_timestamp: DateTime = "2021-01-10T00:00:00Z".parse().unwrap();

    // 1) Perform a first persist operation, mocking the server commands for
    // the outbound sync that occurs right after the save.

    let expected_base_blocks = std::sync::Arc::new(std::sync::Mutex::new(vec![]));
    let (key_derivation, key_index) = env.get_last_realm_key(wksp1_id);
    test_register_sequence_of_send_hooks!(
        &env.discriminant_dir,
        // 1) Fetch last workspace keys bundle to encrypt the new manifest
        test_send_hook_realm_get_keys_bundle!(env, alice.user_id, wksp1_id),
        // 2) `block_create`
        {
            let expected_base_blocks = expected_base_blocks.clone();
            let key_derivation = key_derivation.to_owned();
            move |req: authenticated_cmds::latest::block_create::Req| {
                p_assert_eq!(req.realm_id, wksp1_id);
                p_assert_eq!(req.key_index, key_index);
                let key = key_derivation.derive_secret_key_from_uuid(*req.block_id);
                p_assert_eq!(key.decrypt(&req.block).unwrap(), FIRST_CONTENT);
                expected_base_blocks.lock().unwrap().push(BlockAccess {
                    id: req.block_id,
                    offset: 0,
                    size: (FIRST_CONTENT.len() as u64).try_into().unwrap(),
                    digest: HashDigest::from_data(FIRST_CONTENT),
                });
                authenticated_cmds::latest::block_create::Rep::Ok {}
            }
        },
        // 3) `vlob_update` succeed on first try !
        move |req: authenticated_cmds::latest::vlob_update::Req| {
            p_assert_eq!(req.key_index, key_index);
            p_assert_eq!(req.vlob_id, wksp1_bar_txt_id);
            p_assert_eq!(req.version, 2);
            authenticated_cmds::latest::vlob_update::Rep::Ok {}
        },
    );

    // The persist operation must broadcast the `OutboundSyncNeeded` event as soon
    // as the local overwrite is done.
    let mut events_expect = wksp1_ops.event_bus.spy.start_expecting();
    libparsec_tests_fixtures::moment_inject_hook(
        libparsec_tests_fixtures::Moment::EditicsPersistDocumentLocalOverwritten,
        async move {
            events_expect.assert_next(|e: &EventWorkspaceOpsOutboundSyncNeeded| {
                p_assert_eq!(e.realm_id, wksp1_id);
                p_assert_eq!(e.entry_id, wksp1_bar_txt_id);
            });
        },
    );

    let outcome = wksp1_ops
        .editics_persist_document(wksp1_bar_txt_id, first_editics_timestamp, FIRST_CONTENT)
        .await
        .unwrap();
    p_assert_matches!(outcome, EditicsPersistDocumentOutcome::Done);

    // 2) Perform a kind specific second persist operation, returning the expected
    // final state of the file (i.e. content, Editics origin timestamp and base version).

    let (expected_content, expected_editics_timestamp, expected_base_version): (
        &[u8],
        DateTime,
        VersionInt,
    ) = match kind {
        // No second persist operation
        "single_persist" => (FIRST_CONTENT, first_editics_timestamp, 2),
        // The second persist operation's Editics timestamp is not more recent than
        // the first one, so it is expected to detect it has been superseded, and
        // hence to return early without modifying the file content nor contacting
        // the server.
        "superseded_persist_with_older_timestamp" | "superseded_persist_with_same_timestamp" => {
            let second_editics_timestamp = match kind {
                "superseded_persist_with_older_timestamp" => {
                    "2021-01-09T00:00:00Z".parse().unwrap()
                }
                "superseded_persist_with_same_timestamp" => first_editics_timestamp,
                unknown => unreachable!("Unexpected kind: {unknown}"),
            };

            // Tripwire: any unexpected server command should fail the test (note
            // a mismatching request type also ends up in a panic, see the send hook
            // implementation for the details).
            test_register_send_hook(
                &env.discriminant_dir,
                |_req: authenticated_cmds::latest::realm_get_keys_bundle::Req| {
                    panic!(
                        "No server command is expected given the Editics persist has been superseded"
                    )
                },
            );

            let outcome = wksp1_ops
                .editics_persist_document(
                    wksp1_bar_txt_id,
                    second_editics_timestamp,
                    SECOND_CONTENT,
                )
                .await
                .unwrap();
            p_assert_matches!(outcome, EditicsPersistDocumentOutcome::Done);

            // The tripwire has (as expected!) never been triggered, so reset the
            // send hook before the teardown: otherwise the connection would be
            // destroyed while still configured with a mock expected to be
            // triggered once (which fails the test).
            test_register_low_level_send_hook_default(&env.discriminant_dir);

            (FIRST_CONTENT, first_editics_timestamp, 2)
        }
        // The second persist operation's Editics timestamp is more recent than the
        // first one, so it is expected to overwrite the file content and outbound
        // sync it. Note the realm keys bundle is not fetched again given it has
        // been cached during the first persist operation's outbound sync.
        "superseding_persist_with_more_recent_timestamp" => {
            let second_editics_timestamp: DateTime = "2021-01-11T00:00:00Z".parse().unwrap();

            // The file manifest base now only refers to the block of the new content
            expected_base_blocks.lock().unwrap().clear();

            test_register_sequence_of_send_hooks!(
                &env.discriminant_dir,
                {
                    let expected_base_blocks = expected_base_blocks.clone();
                    let key_derivation = key_derivation.to_owned();
                    move |req: authenticated_cmds::latest::block_create::Req| {
                        p_assert_eq!(req.realm_id, wksp1_id);
                        p_assert_eq!(req.key_index, key_index);
                        let key = key_derivation.derive_secret_key_from_uuid(*req.block_id);
                        p_assert_eq!(key.decrypt(&req.block).unwrap(), SECOND_CONTENT);
                        expected_base_blocks.lock().unwrap().push(BlockAccess {
                            id: req.block_id,
                            offset: 0,
                            size: (SECOND_CONTENT.len() as u64).try_into().unwrap(),
                            digest: HashDigest::from_data(SECOND_CONTENT),
                        });
                        authenticated_cmds::latest::block_create::Rep::Ok {}
                    }
                },
                move |req: authenticated_cmds::latest::vlob_update::Req| {
                    p_assert_eq!(req.key_index, key_index);
                    p_assert_eq!(req.vlob_id, wksp1_bar_txt_id);
                    p_assert_eq!(req.version, 3);
                    authenticated_cmds::latest::vlob_update::Rep::Ok {}
                },
            );

            let outcome = wksp1_ops
                .editics_persist_document(
                    wksp1_bar_txt_id,
                    second_editics_timestamp,
                    SECOND_CONTENT,
                )
                .await
                .unwrap();
            p_assert_matches!(outcome, EditicsPersistDocumentOutcome::Done);

            (SECOND_CONTENT, second_editics_timestamp, 3)
        }
        unknown => panic!("Unknown kind: {unknown}"),
    };

    // 3) Check the outcome: the file has been overwritten with the expected
    // content, marked with the Editics origin, and immediately synced with
    // the server.

    let manifest = match wksp1_ops
        .store
        .get_manifest(wksp1_bar_txt_id)
        .await
        .unwrap()
    {
        ArcLocalChildManifest::File(m) => m,
        ArcLocalChildManifest::Folder(m) => panic!("Expected file, got {m:?}"),
    };

    let origin = FileContentOrigin::Editics {
        timestamp: expected_editics_timestamp,
    };

    p_assert_eq!(manifest.need_sync, false);
    p_assert_eq!(manifest.base.version, expected_base_version);
    p_assert_eq!(manifest.size, expected_content.len() as SizeInt);
    p_assert_eq!(manifest.content_origin, origin);
    p_assert_eq!(manifest.base.content_origin, origin);
    p_assert_eq!(manifest.base.blocks, *expected_base_blocks.lock().unwrap());

    // Check the actual content is the one expected

    let fd = wksp1_ops
        .open_file_by_id(wksp1_bar_txt_id, OpenOptions::read_only())
        .await
        .unwrap();
    let mut content = Vec::with_capacity(manifest.size as usize);
    wksp1_ops
        .fd_read(fd, 0, manifest.size, &mut content)
        .await
        .unwrap();
    p_assert_eq!(content, expected_content);
    wksp1_ops.fd_close(fd).await.unwrap();

    wksp1_ops.stop().await.unwrap();
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn confined_entry(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");

    let alice = env.local_device("alice@dev1");
    let wksp1_ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    // A `.tmp` file matches the prevent sync pattern used by the test factory
    let tmp_file_id = wksp1_ops
        .create_file("/confined.txt.tmp".parse().unwrap())
        .await
        .unwrap();

    let outcome = wksp1_ops
        .editics_persist_document(tmp_file_id, DateTime::now(), b"<content>")
        .await;

    p_assert_matches!(outcome, Ok(EditicsPersistDocumentOutcome::Confined));

    wksp1_ops.stop().await.unwrap();
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn unreachable_entry(
    #[values(
        "unknown_entry",
        "entry_with_deleted_parent",
        "entry_not_a_file",
        "entry_concurrently_deleted"
    )]
    kind: &str,
    env: &TestbedEnv,
) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");
    let wksp1_foo_id: VlobID = *env.template.get_stuff("wksp1_foo_id");

    let alice = env.local_device("alice@dev1");
    let wksp1_ops = Arc::new(workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await);

    let entry_id = match kind {
        "unknown_entry" => {
            let dummy_id = VlobID::default();
            test_register_send_hook(
                &env.discriminant_dir,
                test_send_hook_vlob_read_batch!(env, wksp1_id, dummy_id),
            );
            dummy_id
        }
        "entry_with_deleted_parent" => {
            wksp1_ops
                .move_entry(
                    "/bar.txt".parse().unwrap(),
                    "/foo/bar.txt".parse().unwrap(),
                    MoveEntryMode::CanReplace,
                )
                .await
                .unwrap();
            wksp1_ops
                .remove_folder_all("/foo".parse().unwrap())
                .await
                .unwrap();
            wksp1_bar_txt_id
        }
        "entry_not_a_file" => wksp1_foo_id,
        "entry_concurrently_deleted" => {
            let wksp1_ops = wksp1_ops.clone();
            libparsec_tests_fixtures::moment_inject_hook(
                Moment::EditicsPersistDocumentLocalOverwritten,
                async move {
                    wksp1_ops
                        .remove_file("/bar.txt".parse().unwrap())
                        .await
                        .unwrap();
                },
            );
            wksp1_bar_txt_id
        }
        unknown => panic!("Unknown kind: {unknown}"),
    };

    let outcome = wksp1_ops
        .editics_persist_document(entry_id, DateTime::now(), b"<content>")
        .await;

    p_assert_matches!(outcome, Ok(EditicsPersistDocumentOutcome::Unreachable));

    wksp1_ops.stop().await.unwrap();
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn no_write_access(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let alice = env.local_device("alice@dev1");
    let wksp1_ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;
    wksp1_ops.update_workspace_external_info(|info| {
        info.entry.role = RealmRole::Reader;
    });

    let outcome = wksp1_ops
        .editics_persist_document(wksp1_bar_txt_id, DateTime::now(), b"<content>")
        .await;

    p_assert_matches!(
        outcome,
        Err(WorkspaceEditicsPersistDocumentError::ReadOnlyRealm)
    );

    wksp1_ops.stop().await.unwrap();
}
