// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use std::sync::{Arc, Mutex};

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
        WorkspaceEditicsPersistDocumentError, WorkspaceOps,
    },
};

const UPDATE_LOCK_ACQUIRE_NO_TIMEOUT: Duration = Duration::MAX;

#[parsec_test(testbed = "minimal_client_ready")]
async fn ok(
    #[values(
        "single_persist",
        "inbound_sync_needed",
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
        .editics_persist_document(
            wksp1_bar_txt_id,
            first_editics_timestamp,
            FIRST_CONTENT,
            UPDATE_LOCK_ACQUIRE_NO_TIMEOUT,
        )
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
        // The second persist operation's outbound sync hits a version conflict,
        // so an inbound sync is needed before the upload can be retried.
        "inbound_sync_needed" => {
            let second_editics_timestamp: DateTime = "2021-01-11T00:00:00Z".parse().unwrap();

            // Craft the concurrent version 3 of the file manifest. Note the
            // inbound sync's merge considers the remote changes as ours (given
            // the manifest is authored by our own device) and hence keeps our
            // local (Editics) changes on top of the new base.
            let mut remote_v3_manifest = match wksp1_ops
                .store
                .get_manifest(wksp1_bar_txt_id)
                .await
                .unwrap()
            {
                ArcLocalChildManifest::File(manifest) => manifest.base.clone(),
                ArcLocalChildManifest::Folder(manifest) => {
                    panic!("Expected file, got {manifest:?}")
                }
            };
            remote_v3_manifest.version = 3;
            let remote_v3_blob: Bytes = {
                let signed = remote_v3_manifest.dump_and_sign(&alice.signing_key);
                key_derivation
                    .derive_secret_key_from_uuid(*wksp1_bar_txt_id)
                    .encrypt(&signed)
                    .into()
            };
            let last_common_certificate_timestamp = env.get_last_common_certificate_timestamp();
            let last_realm_certificate_timestamp =
                env.get_last_realm_certificate_timestamp(wksp1_id);

            // The file manifest base now only refers to the block of the new content
            expected_base_blocks.lock().unwrap().clear();

            test_register_sequence_of_send_hooks!(
                &env.discriminant_dir,
                // 0) No fetch last workspace keys bundle: already done by previous persist
                // 1) `block_create`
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
                // 2) `vlob_update` is rejected given the concurrent modification
                move |req: authenticated_cmds::latest::vlob_update::Req| {
                    p_assert_eq!(req.key_index, key_index);
                    p_assert_eq!(req.vlob_id, wksp1_bar_txt_id);
                    p_assert_eq!(req.version, 3);
                    authenticated_cmds::latest::vlob_update::Rep::BadVlobVersion
                },
                // 3) `vlob_read_batch`: the inbound sync fetches the concurrent version
                move |req: authenticated_cmds::latest::vlob_read_batch::Req| {
                    p_assert_eq!(req.at, None);
                    p_assert_eq!(req.realm_id, wksp1_id);
                    p_assert_eq!(req.vlobs, [wksp1_bar_txt_id]);
                    authenticated_cmds::latest::vlob_read_batch::Rep::Ok {
                        items: vec![(
                            wksp1_bar_txt_id,
                            key_index,
                            remote_v3_manifest.author,
                            remote_v3_manifest.version,
                            remote_v3_manifest.timestamp,
                            remote_v3_blob,
                        )],
                        needed_common_certificate_timestamp: last_common_certificate_timestamp,
                        needed_realm_certificate_timestamp: last_realm_certificate_timestamp,
                    }
                },
                // 4) `vlob_update` again, this time based on the concurrent version
                move |req: authenticated_cmds::latest::vlob_update::Req| {
                    p_assert_eq!(req.key_index, key_index);
                    p_assert_eq!(req.vlob_id, wksp1_bar_txt_id);
                    p_assert_eq!(req.version, 4);
                    authenticated_cmds::latest::vlob_update::Rep::Ok {}
                },
            );

            let outcome = wksp1_ops
                .editics_persist_document(
                    wksp1_bar_txt_id,
                    second_editics_timestamp,
                    SECOND_CONTENT,
                    UPDATE_LOCK_ACQUIRE_NO_TIMEOUT,
                )
                .await
                .unwrap();
            p_assert_matches!(outcome, EditicsPersistDocumentOutcome::Done);

            (SECOND_CONTENT, second_editics_timestamp, 4)
        }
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
                    UPDATE_LOCK_ACQUIRE_NO_TIMEOUT,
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
                    UPDATE_LOCK_ACQUIRE_NO_TIMEOUT,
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
        .editics_persist_document(
            tmp_file_id,
            DateTime::now(),
            b"<content>",
            UPDATE_LOCK_ACQUIRE_NO_TIMEOUT,
        )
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
        .editics_persist_document(
            entry_id,
            DateTime::now(),
            b"<content>",
            UPDATE_LOCK_ACQUIRE_NO_TIMEOUT,
        )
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
        .editics_persist_document(
            wksp1_bar_txt_id,
            DateTime::now(),
            b"<content>",
            UPDATE_LOCK_ACQUIRE_NO_TIMEOUT,
        )
        .await;

    p_assert_matches!(
        outcome,
        Err(WorkspaceEditicsPersistDocumentError::ReadOnlyRealm)
    );

    wksp1_ops.stop().await.unwrap();
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn update_lock_acquire_timeout(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let alice = env.local_device("alice@dev1");
    let wksp1_ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    const CONTENT: &[u8] = b"<content>";
    const UPDATE_LOCK_ACQUIRE_TIMEOUT: Duration = Duration::minutes(1);

    alice.time_provider.mock_time_faster(10_000.0);

    // 1) Open the file in write mode, which takes the file's update lock

    let fd = wksp1_ops
        .open_file_by_id(wksp1_bar_txt_id, OpenOptions::read_write())
        .await
        .unwrap();

    // 2) The persist operation cannot take the file's update lock, so it times out

    p_assert_matches!(
        wksp1_ops
            .editics_persist_document(
                wksp1_bar_txt_id,
                DateTime::now(),
                CONTENT,
                UPDATE_LOCK_ACQUIRE_TIMEOUT,
            )
            .await,
        Err(WorkspaceEditicsPersistDocumentError::EntryIsBusy)
    );

    // 3) Closing the write file descriptor releases the file's update lock,
    // so persist operation can now succeed.

    wksp1_ops.fd_close(fd).await.unwrap();

    let expected_base_blocks = std::sync::Arc::new(std::sync::Mutex::new(vec![]));
    let (key_derivation, key_index) = env.get_last_realm_key(wksp1_id);
    test_register_sequence_of_send_hooks!(
        &env.discriminant_dir,
        test_send_hook_realm_get_keys_bundle!(env, alice.user_id, wksp1_id),
        {
            let expected_base_blocks = expected_base_blocks.clone();
            let key_derivation = key_derivation.to_owned();
            move |req: authenticated_cmds::latest::block_create::Req| {
                p_assert_eq!(req.realm_id, wksp1_id);
                p_assert_eq!(req.key_index, key_index);
                let key = key_derivation.derive_secret_key_from_uuid(*req.block_id);
                p_assert_eq!(key.decrypt(&req.block).unwrap(), CONTENT);
                expected_base_blocks.lock().unwrap().push(BlockAccess {
                    id: req.block_id,
                    offset: 0,
                    size: (CONTENT.len() as u64).try_into().unwrap(),
                    digest: HashDigest::from_data(CONTENT),
                });
                authenticated_cmds::latest::block_create::Rep::Ok {}
            }
        },
        move |req: authenticated_cmds::latest::vlob_update::Req| {
            p_assert_eq!(req.key_index, key_index);
            p_assert_eq!(req.vlob_id, wksp1_bar_txt_id);
            p_assert_eq!(req.version, 2);
            authenticated_cmds::latest::vlob_update::Rep::Ok {}
        },
    );

    let outcome = wksp1_ops
        .editics_persist_document(
            wksp1_bar_txt_id,
            DateTime::now(),
            CONTENT,
            UPDATE_LOCK_ACQUIRE_TIMEOUT,
        )
        .await
        .unwrap();
    p_assert_matches!(outcome, EditicsPersistDocumentOutcome::Done);

    // 4) Check the final state of the file

    let manifest = match wksp1_ops
        .store
        .get_manifest(wksp1_bar_txt_id)
        .await
        .unwrap()
    {
        ArcLocalChildManifest::File(m) => m,
        ArcLocalChildManifest::Folder(m) => panic!("Expected file, got {m:?}"),
    };

    p_assert_eq!(manifest.need_sync, false);
    p_assert_eq!(manifest.base.version, 2);
    p_assert_eq!(manifest.size, CONTENT.len() as SizeInt);
    p_assert_eq!(manifest.base.blocks, *expected_base_blocks.lock().unwrap());
    p_assert_matches!(manifest.content_origin, FileContentOrigin::Editics { .. });

    wksp1_ops.stop().await.unwrap();
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn busy_entry_during_sync(
    #[values("outbound_sync", "inbound_sync")] kind: &str,
    env: &TestbedEnv,
) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let alice = env.local_device("alice@dev1");
    let wksp1_ops = Arc::new(workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await);

    const CONTENT: &[u8] = b"<content>";
    const UPDATE_LOCK_ACQUIRE_TIMEOUT: Duration = Duration::minutes(1);

    alice.time_provider.mock_time_faster(10_000.0);

    let concurrent_update_lock_injection_point = match kind {
        "outbound_sync" => libparsec_tests_fixtures::Moment::OutboundSyncLocalRetrieved,
        "inbound_sync" => {
            // Mock request done during outbound sync to hit a version conflict
            // triggering the need for inbound sync.
            // Note the inbound sync won't do any request since it will early
            // return due to the file update lock being concurrently taken.
            test_register_sequence_of_send_hooks!(
                &env.discriminant_dir,
                // 1) Fetch last workspace keys bundle to encrypt the new manifest
                test_send_hook_realm_get_keys_bundle!(env, alice.user_id, wksp1_id),
                // 2) `block_create`
                move |_req: authenticated_cmds::latest::block_create::Req| {
                    authenticated_cmds::latest::block_create::Rep::Ok {}
                },
                // 3) First attempt: `vlob_update` is rejected given a concurrent modification
                move |req: authenticated_cmds::latest::vlob_update::Req| {
                    p_assert_eq!(req.vlob_id, wksp1_bar_txt_id);
                    p_assert_eq!(req.version, 2);
                    authenticated_cmds::latest::vlob_update::Rep::BadVlobVersion
                },
                // 4) Second attempt: the realm keys bundle is cached and the file already
                //    reshaped, so the upload is directly retried (and rejected again)
                move |req: authenticated_cmds::latest::vlob_update::Req| {
                    p_assert_eq!(req.vlob_id, wksp1_bar_txt_id);
                    p_assert_eq!(req.version, 2);
                    authenticated_cmds::latest::vlob_update::Rep::BadVlobVersion
                },
                // 5) Third attempt: same as the second one
                move |req: authenticated_cmds::latest::vlob_update::Req| {
                    p_assert_eq!(req.vlob_id, wksp1_bar_txt_id);
                    p_assert_eq!(req.version, 2);
                    authenticated_cmds::latest::vlob_update::Rep::BadVlobVersion
                },
            );
            libparsec_tests_fixtures::Moment::EditicsPersistDocumentInboundSyncNeeded
        }
        unknown => panic!("Unknown kind: {unknown}"),
    };

    // In this test, the file update lock is always available during the local
    // overwrite operation, but then it gets locked when the outbound/inbound sync
    // is attempted (and then released before the next attempt at local overwrite).

    fn _inject_concurrent_update_lock_hook(
        ops: Arc<WorkspaceOps>,
        entry_id: VlobID,
        moment: libparsec_tests_fixtures::Moment,
        fd_slot: Arc<Mutex<Option<FileDescriptor>>>,
    ) {
        libparsec_tests_fixtures::moment_inject_hook(moment, {
            let ops = ops.clone();
            let fd_slot = fd_slot.clone();
            async move {
                let fd = ops
                    .open_file_by_id(entry_id, OpenOptions::read_write())
                    .await
                    .unwrap();
                {
                    let mut guard = fd_slot.lock().unwrap();
                    assert!(guard.is_none());
                    *guard = Some(fd);
                }
                // Re-arm the hook for the next persist attempt
                _inject_concurrent_update_lock_hook(ops, entry_id, moment, fd_slot);
            }
        });
    }

    fn _inject_release_concurrent_update_lock_on_busy_retry_hook(
        ops: Arc<WorkspaceOps>,
        fd_slot: Arc<Mutex<Option<FileDescriptor>>>,
    ) {
        libparsec_tests_fixtures::moment_inject_hook(
            libparsec_tests_fixtures::Moment::EditicsPersistDocumentOnBusyRetry,
            {
                let ops = ops.clone();
                let fd_slot = fd_slot.clone();
                async move {
                    let fd = {
                        let mut guard = fd_slot.lock().unwrap();
                        guard
                            .take()
                            .expect("The file update lock must have been taken")
                    };
                    ops.fd_close(fd).await.unwrap();
                    // Re-arm the hook for the next busy retry
                    _inject_release_concurrent_update_lock_on_busy_retry_hook(ops, fd_slot);
                }
            },
        );
    }

    let fd_slot: Arc<Mutex<Option<FileDescriptor>>> = Arc::new(Mutex::new(None));
    _inject_concurrent_update_lock_hook(
        wksp1_ops.clone(),
        wksp1_bar_txt_id,
        concurrent_update_lock_injection_point,
        fd_slot.clone(),
    );
    _inject_release_concurrent_update_lock_on_busy_retry_hook(wksp1_ops.clone(), fd_slot);

    p_assert_matches!(
        wksp1_ops
            .editics_persist_document(
                wksp1_bar_txt_id,
                DateTime::now(),
                CONTENT,
                UPDATE_LOCK_ACQUIRE_TIMEOUT,
            )
            .await,
        Err(WorkspaceEditicsPersistDocumentError::EntryIsBusy)
    );

    wksp1_ops.stop().await.unwrap();
}
