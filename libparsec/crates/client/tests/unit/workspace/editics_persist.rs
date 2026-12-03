// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

use std::sync::Arc;

use libparsec_client_connection::{
    protocol::authenticated_cmds, test_register_send_hook, test_register_sequence_of_send_hooks,
    test_send_hook_realm_get_keys_bundle, test_send_hook_vlob_read_batch,
};
use libparsec_tests_fixtures::prelude::*;
use libparsec_types::prelude::*;

use super::utils::workspace_ops_factory;
use crate::workspace::{
    EditicsPersistDocumentOutcome, MoveEntryMode, OpenOptions, WorkspaceEditicsPersistDocumentError,
};

#[parsec_test(testbed = "minimal_client_ready")]
async fn ok(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let alice = env.local_device("alice@dev1");
    let wksp1_ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    const NEW_CONTENT: &[u8] = b"<content>";
    let editics_timestamp: DateTime = "2021-01-10T00:00:00Z".parse().unwrap();

    // Mock server commands for the sync that occurs right after the save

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
                p_assert_eq!(key.decrypt(&req.block).unwrap(), NEW_CONTENT);
                expected_base_blocks.lock().unwrap().push(BlockAccess {
                    id: req.block_id,
                    offset: 0,
                    size: (NEW_CONTENT.len() as u64).try_into().unwrap(),
                    digest: HashDigest::from_data(NEW_CONTENT),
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

    let origin = FileManifestOrigin::Editics {
        timestamp: editics_timestamp,
    };

    wksp1_ops
        .editics_persist_document(wksp1_bar_txt_id, editics_timestamp, NEW_CONTENT)
        .await
        .unwrap();

    // Check the outcome: the file has been overwritten, marked with the Cryptpad
    // origin, and immediately synced with the server.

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
    p_assert_eq!(manifest.size, NEW_CONTENT.len() as SizeInt);
    p_assert_eq!(manifest.origin, origin,);
    p_assert_eq!(manifest.base.origin, origin,);
    p_assert_eq!(manifest.base.blocks, *expected_base_blocks.lock().unwrap());

    // Check the actual content is the one provided

    let fd = wksp1_ops
        .open_file_by_id(wksp1_bar_txt_id, OpenOptions::read_only())
        .await
        .unwrap();
    let mut content = Vec::with_capacity(manifest.size as usize);
    wksp1_ops
        .fd_read(fd, 0, manifest.size, &mut content)
        .await
        .unwrap();
    p_assert_eq!(content, NEW_CONTENT);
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
