// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

// Note: unless stated otherwise, Alice's local storage is NOT updated with the
// changes done in the tests (i.e. it only knows about the `minimal_client_ready`
// template data). This is on purpose: the timeline must be built from the server,
// not from what the client happens to have in its local storage.

use std::sync::Arc;

use libparsec_tests_fixtures::prelude::*;
use libparsec_types::prelude::*;

use super::utils::workspace_ops_factory;
use crate::workspace::{FileTimelineEntry, FileTimelineMove, WorkspaceListFileTimelineError};

/*
 * Helpers
 */

fn last_file_manifest(builder: &TestbedTemplateBuilder, entry_id: VlobID) -> Arc<FileManifest> {
    builder
        .events()
        .iter()
        .rev()
        .find_map(|e| match e {
            TestbedEvent::CreateOrUpdateFileManifestVlob(x) if x.manifest.id == entry_id => {
                Some(x.manifest.clone())
            }
            _ => None,
        })
        .unwrap_or_else(|| panic!("No file manifest for {entry_id}"))
}

fn created(manifest: &FileManifest) -> FileTimelineEntry {
    FileTimelineEntry::Created {
        timestamp: manifest.timestamp,
        author: manifest.author,
        entry_id: manifest.id,
        version: manifest.version,
        occurred_at: manifest.created,
        size: manifest.size,
    }
}

fn modified(
    manifest: &FileManifest,
    previous_size: Option<SizeInt>,
    moved: Option<FileTimelineMove>,
) -> FileTimelineEntry {
    FileTimelineEntry::Modified {
        timestamp: manifest.timestamp,
        author: manifest.author,
        entry_id: manifest.id,
        version: manifest.version,
        occurred_at: manifest.updated,
        size: manifest.size,
        previous_size,
        moved,
    }
}

/// Folder names are `None` for the workspace root.
fn file_move(
    previous_parent: VlobID,
    previous_parent_name: Option<&str>,
    parent: VlobID,
    parent_name: Option<&str>,
) -> Option<FileTimelineMove> {
    Some(FileTimelineMove {
        previous_parent,
        previous_parent_name: previous_parent_name.map(|name| name.parse().unwrap()),
        parent,
        parent_name: parent_name.map(|name| name.parse().unwrap()),
    })
}

/// `folder` is the parent folder manifest version that did the replacement,
/// `new` is the replacing entry manifest at that time and `previous` the last
/// manifest version of the replaced entry.
fn replaced(
    folder: &FolderManifest,
    new: &FileManifest,
    previous: &FileManifest,
) -> FileTimelineEntry {
    FileTimelineEntry::Replaced {
        timestamp: folder.timestamp,
        author: folder.author,
        entry_id: new.id,
        version: new.version,
        occurred_at: folder.updated,
        size: new.size,
        previous_entry_id: previous.id,
        previous_size: previous.size,
    }
}

/// Create a new version of `entry_id` with `content` as single block.
fn update_file_content(
    builder: &mut TestbedTemplateBuilder,
    author: &'static str,
    realm_id: VlobID,
    entry_id: VlobID,
    content: &'static [u8],
) -> Arc<FileManifest> {
    let block_access = builder
        .create_block(author, realm_id, content)
        .as_block_access(0);
    builder
        .create_or_update_file_manifest_vlob(author, realm_id, entry_id, None)
        .customize(|e| {
            let manifest = Arc::make_mut(&mut e.manifest);
            manifest.size = block_access.size.get();
            manifest.blocks = vec![block_access];
        })
        .map(|e| e.manifest.clone())
}

/// Create a brand new file (version 1, new entry ID) with `content` as single block.
///
/// Note the parent folder is not modified, so the file is not reachable yet
/// (this is what happens when the GUI uploads a temporary file before moving it).
fn create_file(
    builder: &mut TestbedTemplateBuilder,
    author: &'static str,
    realm_id: VlobID,
    parent_id: VlobID,
    content: &'static [u8],
) -> Arc<FileManifest> {
    let block_access = builder
        .create_block(author, realm_id, content)
        .as_block_access(0);
    builder
        .create_or_update_file_manifest_vlob(author, realm_id, None, parent_id)
        .customize(|e| {
            let manifest = Arc::make_mut(&mut e.manifest);
            manifest.size = block_access.size.get();
            manifest.blocks = vec![block_access];
        })
        .map(|e| e.manifest.clone())
}

/*
 * Simple history (no replacement)
 */

#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn single_version(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let expected = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            vec![created(&bar_v1)]
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(wksp1_bar_txt_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn content_modified_by_multiple_users(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let expected = env
        .customize(|builder| {
            builder.new_user("bob"); // bob@dev1
            builder.share_realm(wksp1_id, "bob", RealmRole::Contributor);
            builder.certificates_storage_fetch_certificates("alice@dev1");

            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            let bar_v2 =
                update_file_content(builder, "bob@dev1", wksp1_id, wksp1_bar_txt_id, b"v2");
            let bar_v3 =
                update_file_content(builder, "alice@dev1", wksp1_id, wksp1_bar_txt_id, b"v3 !!");

            vec![
                created(&bar_v1),
                modified(&bar_v2, Some(bar_v1.size), None),
                modified(&bar_v3, Some(bar_v2.size), None),
            ]
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(wksp1_bar_txt_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn content_modified_with_same_size(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let expected = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            // Same size as `hello world`, but different content
            let bar_v2 = update_file_content(
                builder,
                "alice@dev1",
                wksp1_id,
                wksp1_bar_txt_id,
                b"HELLO WORLD",
            );
            assert_eq!(bar_v1.size, bar_v2.size);

            // The content changed, so `previous_size` is set even if equal to `size`
            vec![created(&bar_v1), modified(&bar_v2, Some(bar_v1.size), None)]
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(wksp1_bar_txt_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn new_version_without_visible_change(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let expected = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            // Same blocks and same parent, only a new version
            let bar_v2 = builder
                .create_or_update_file_manifest_vlob("alice@dev1", wksp1_id, wksp1_bar_txt_id, None)
                .map(|e| e.manifest.clone());
            assert_eq!(bar_v1.blocks, bar_v2.blocks);

            vec![created(&bar_v1), modified(&bar_v2, None, None)]
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(wksp1_bar_txt_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn moved(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_foo_id: VlobID = *env.template.get_stuff("wksp1_foo_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let expected = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);

            // Move `/bar.txt` to `/foo/bar.txt`
            builder
                .create_or_update_folder_manifest_vlob("alice@dev1", wksp1_id, wksp1_foo_id, None)
                .customize_children([("bar.txt", Some(wksp1_bar_txt_id))].into_iter());
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", None)].into_iter());
            let bar_v2 = builder
                .create_or_update_file_manifest_vlob(
                    "alice@dev1",
                    wksp1_id,
                    wksp1_bar_txt_id,
                    wksp1_foo_id,
                )
                .map(|e| e.manifest.clone());

            vec![
                created(&bar_v1),
                modified(
                    &bar_v2,
                    None,
                    file_move(wksp1_id, None, wksp1_foo_id, Some("foo")),
                ),
            ]
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(wksp1_bar_txt_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn moved_and_modified_in_same_version(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_foo_id: VlobID = *env.template.get_stuff("wksp1_foo_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let expected = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);

            builder
                .create_or_update_folder_manifest_vlob("alice@dev1", wksp1_id, wksp1_foo_id, None)
                .customize_children([("bar.txt", Some(wksp1_bar_txt_id))].into_iter());
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", None)].into_iter());
            let block_access = builder
                .create_block("alice@dev1", wksp1_id, b"moved and modified".as_ref())
                .as_block_access(0);
            let bar_v2 = builder
                .create_or_update_file_manifest_vlob(
                    "alice@dev1",
                    wksp1_id,
                    wksp1_bar_txt_id,
                    wksp1_foo_id,
                )
                .customize(|e| {
                    let manifest = Arc::make_mut(&mut e.manifest);
                    manifest.size = block_access.size.get();
                    manifest.blocks = vec![block_access];
                })
                .map(|e| e.manifest.clone());

            vec![
                created(&bar_v1),
                modified(
                    &bar_v2,
                    Some(bar_v1.size),
                    file_move(wksp1_id, None, wksp1_foo_id, Some("foo")),
                ),
            ]
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(wksp1_bar_txt_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// Both folders have a name (i.e. none of them is the workspace root).
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn moved_between_child_folders(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_foo_id: VlobID = *env.template.get_stuff("wksp1_foo_id");
    let wksp1_foo_spam_id: VlobID = *env.template.get_stuff("wksp1_foo_spam_id");
    let wksp1_foo_egg_txt_id: VlobID = *env.template.get_stuff("wksp1_foo_egg_txt_id");

    let expected = env
        .customize(|builder| {
            let egg_v1 = last_file_manifest(builder, wksp1_foo_egg_txt_id);

            // Move `/foo/egg.txt` to `/foo/spam/egg.txt`
            builder
                .create_or_update_folder_manifest_vlob(
                    "alice@dev1",
                    wksp1_id,
                    wksp1_foo_spam_id,
                    None,
                )
                .customize_children([("egg.txt", Some(wksp1_foo_egg_txt_id))].into_iter());
            builder
                .create_or_update_folder_manifest_vlob("alice@dev1", wksp1_id, wksp1_foo_id, None)
                .customize_children([("egg.txt", None)].into_iter());
            let egg_v2 = builder
                .create_or_update_file_manifest_vlob(
                    "alice@dev1",
                    wksp1_id,
                    wksp1_foo_egg_txt_id,
                    wksp1_foo_spam_id,
                )
                .map(|e| e.manifest.clone());

            vec![
                created(&egg_v1),
                modified(
                    &egg_v2,
                    None,
                    file_move(wksp1_foo_id, Some("foo"), wksp1_foo_spam_id, Some("spam")),
                ),
            ]
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(wksp1_foo_egg_txt_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// The destination folder reached the server after the file's version: its name
/// cannot be determined at the time of the move, which is not an error.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn moved_to_folder_unknown_at_that_time(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let expected = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            let new_folder_id = builder.counters.next_entry_id();

            // Move `/bar.txt` to `/new/bar.txt`, the file being synced first
            let bar_v2 = builder
                .create_or_update_file_manifest_vlob(
                    "alice@dev1",
                    wksp1_id,
                    wksp1_bar_txt_id,
                    new_folder_id,
                )
                .map(|e| e.manifest.clone());
            builder
                .create_or_update_folder_manifest_vlob(
                    "alice@dev1",
                    wksp1_id,
                    new_folder_id,
                    wksp1_id,
                )
                .customize_children([("bar.txt", Some(wksp1_bar_txt_id))].into_iter());
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", None), ("new", Some(new_folder_id))].into_iter());

            vec![
                created(&bar_v1),
                modified(
                    &bar_v2,
                    None,
                    file_move(wksp1_id, None, new_folder_id, None),
                ),
            ]
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(wksp1_bar_txt_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/*
 * Replacements (i.e. the entry ID behind the name changes)
 */

/// What the GUI does on import with the "replace" policy: upload a new file,
/// then move it over the existing one.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_in_same_folder(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let (new_id, expected) = env
        .customize(|builder| {
            builder.new_user("bob"); // bob@dev1
            builder.share_realm(wksp1_id, "bob", RealmRole::Contributor);
            builder.certificates_storage_fetch_certificates("alice@dev1");

            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            let new_v1 = create_file(builder, "bob@dev1", wksp1_id, wksp1_id, b"imported");
            let root = builder
                .create_or_update_workspace_manifest_vlob("bob@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(new_v1.id))].into_iter())
                .map(|e| e.manifest.clone());

            (
                new_v1.id,
                vec![created(&bar_v1), replaced(&root, &new_v1, &bar_v1)],
            )
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);

    // The old entry still has its own history, which stops at the replacement
    // (being replaced is not an event in the old entry's own manifests)
    let timeline = ops.list_file_timeline(wksp1_bar_txt_id).await.unwrap();
    p_assert_eq!(timeline, expected[..1].to_vec());
}

#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_then_modified(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let (new_id, expected) = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            let bar_v2 =
                update_file_content(builder, "alice@dev1", wksp1_id, wksp1_bar_txt_id, b"bar v2");
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"imported");
            let root = builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(new_v1.id))].into_iter())
                .map(|e| e.manifest.clone());
            let new_v2 =
                update_file_content(builder, "alice@dev1", wksp1_id, new_v1.id, b"imported v2");

            (
                new_v1.id,
                vec![
                    created(&bar_v1),
                    modified(&bar_v2, Some(bar_v1.size), None),
                    // `previous_size` is the size of the last version of the replaced entry
                    replaced(&root, &new_v1, &bar_v2),
                    modified(&new_v2, Some(new_v1.size), None),
                ],
            )
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// The replaced entry gets a new version after the replacement (e.g. modified by
/// a device not aware of the replacement yet): this version is not part of the
/// new entry's timeline.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_entry_modified_after_replacement(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let (new_id, expected, bar_expected) = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            let bar_v2 =
                update_file_content(builder, "alice@dev1", wksp1_id, wksp1_bar_txt_id, b"bar v2");
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"imported");
            let root = builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(new_v1.id))].into_iter())
                .map(|e| e.manifest.clone());
            let bar_v3 = update_file_content(
                builder,
                "alice@dev1",
                wksp1_id,
                wksp1_bar_txt_id,
                b"bar modified after replacement",
            );

            (
                new_v1.id,
                vec![
                    created(&bar_v1),
                    modified(&bar_v2, Some(bar_v1.size), None),
                    // `previous_size` is the size of the replaced entry at the time
                    // of the replacement (i.e. `bar_v3` is ignored)
                    replaced(&root, &new_v1, &bar_v2),
                ],
                // The replaced entry's own timeline still contains all its versions
                vec![
                    created(&bar_v1),
                    modified(&bar_v2, Some(bar_v1.size), None),
                    modified(&bar_v3, Some(bar_v2.size), None),
                ],
            )
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);

    let timeline = ops.list_file_timeline(wksp1_bar_txt_id).await.unwrap();
    p_assert_eq!(timeline, bar_expected);
}

#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_multiple_times(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let (last_id, expected) = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);

            let first_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"first import");
            let root_v2 = builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(first_v1.id))].into_iter())
                .map(|e| e.manifest.clone());

            let second_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"second");
            let root_v3 = builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(second_v1.id))].into_iter())
                .map(|e| e.manifest.clone());

            (
                second_v1.id,
                vec![
                    created(&bar_v1),
                    replaced(&root_v2, &first_v1, &bar_v1),
                    replaced(&root_v3, &second_v1, &first_v1),
                ],
            )
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(last_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// Same as `replaced_in_same_folder`, but in a child folder (i.e. the parent is a
/// regular folder manifest, not the workspace manifest).
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_in_child_folder(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_foo_id: VlobID = *env.template.get_stuff("wksp1_foo_id");
    let wksp1_foo_egg_txt_id: VlobID = *env.template.get_stuff("wksp1_foo_egg_txt_id");

    let (new_id, expected) = env
        .customize(|builder| {
            let egg_v1 = last_file_manifest(builder, wksp1_foo_egg_txt_id);
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_foo_id, b"imported");
            let foo = builder
                .create_or_update_folder_manifest_vlob("alice@dev1", wksp1_id, wksp1_foo_id, None)
                .customize_children([("egg.txt", Some(new_v1.id))].into_iter())
                .map(|e| e.manifest.clone());

            (
                new_v1.id,
                vec![created(&egg_v1), replaced(&foo, &new_v1, &egg_v1)],
            )
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// The replaced entry has been moved before being replaced: the folder to look
/// into for the next link comes from the replaced entry's own manifests.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_after_being_moved(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_foo_id: VlobID = *env.template.get_stuff("wksp1_foo_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let (new_id, expected) = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);

            // Move `/bar.txt` to `/foo/bar.txt`
            builder
                .create_or_update_folder_manifest_vlob("alice@dev1", wksp1_id, wksp1_foo_id, None)
                .customize_children([("bar.txt", Some(wksp1_bar_txt_id))].into_iter());
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", None)].into_iter());
            let bar_v2 = builder
                .create_or_update_file_manifest_vlob(
                    "alice@dev1",
                    wksp1_id,
                    wksp1_bar_txt_id,
                    wksp1_foo_id,
                )
                .map(|e| e.manifest.clone());

            // Replace `/foo/bar.txt`
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_foo_id, b"imported");
            let foo = builder
                .create_or_update_folder_manifest_vlob("alice@dev1", wksp1_id, wksp1_foo_id, None)
                .customize_children([("bar.txt", Some(new_v1.id))].into_iter())
                .map(|e| e.manifest.clone());

            (
                new_v1.id,
                vec![
                    created(&bar_v1),
                    modified(
                        &bar_v2,
                        None,
                        file_move(wksp1_id, None, wksp1_foo_id, Some("foo")),
                    ),
                    replaced(&foo, &new_v1, &bar_v2),
                ],
            )
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// The replacing entry is created in a folder, then moved over an entry of
/// another folder. Its versions before the replacement are not part of the
/// timeline (they belong to another file from the user's point of view).
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_by_entry_from_another_folder(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_foo_id: VlobID = *env.template.get_stuff("wksp1_foo_id");
    let wksp1_foo_egg_txt_id: VlobID = *env.template.get_stuff("wksp1_foo_egg_txt_id");

    let (new_id, expected) = env
        .customize(|builder| {
            let egg_v1 = last_file_manifest(builder, wksp1_foo_egg_txt_id);

            // Created in `/` (without being referenced by it, like a temporary file)...
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"imported");
            // ...then moved over `/foo/egg.txt`
            let new_v2 = builder
                .create_or_update_file_manifest_vlob(
                    "alice@dev1",
                    wksp1_id,
                    new_v1.id,
                    wksp1_foo_id,
                )
                .map(|e| e.manifest.clone());
            let foo = builder
                .create_or_update_folder_manifest_vlob("alice@dev1", wksp1_id, wksp1_foo_id, None)
                .customize_children([("egg.txt", Some(new_v1.id))].into_iter())
                .map(|e| e.manifest.clone());

            (
                new_v1.id,
                vec![created(&egg_v1), replaced(&foo, &new_v2, &egg_v1)],
            )
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// The link is found using the name the entry had when it first appeared in its
/// parent, not its current name.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_then_renamed(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let (new_id, expected) = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"imported");
            let root = builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(new_v1.id))].into_iter())
                .map(|e| e.manifest.clone());
            // Rename `/bar.txt` to `/renamed.txt` (renames are not part of the timeline)
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children(
                    [("bar.txt", None), ("renamed.txt", Some(new_v1.id))].into_iter(),
                );

            (
                new_v1.id,
                vec![created(&bar_v1), replaced(&root, &new_v1, &bar_v1)],
            )
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// Many unrelated changes occur in the parent folder between the replacing entry's
/// first version and the replacement: the folder version doing the replacement is
/// far from the one at the entry's first version timestamp (but still within the
/// search window, i.e. 10 versions).
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_with_many_folder_versions_in_between(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let (new_id, expected) = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"imported");

            // 9 versions in between, so the replacement is the 10th version
            // after the anchor (the last one of the search window)
            add_unrelated_root_versions(builder, wksp1_id, 9);

            let root = builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(new_v1.id))].into_iter())
                .map(|e| e.manifest.clone());

            (
                new_v1.id,
                vec![created(&bar_v1), replaced(&root, &new_v1, &bar_v1)],
            )
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// The parent folder version referencing the new entry reached the server before
/// the new entry's first version: the replacement happens before the entry's
/// first version timestamp.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_with_parent_synced_before_child(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let (new_id, expected) = env
        .customize(|builder| {
            let bar_v1 = last_file_manifest(builder, wksp1_bar_txt_id);
            let new_id = builder.counters.next_entry_id();
            let root = builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(new_id))].into_iter())
                .map(|e| e.manifest.clone());
            let block_access = builder
                .create_block("alice@dev1", wksp1_id, b"imported".as_ref())
                .as_block_access(0);
            let new_v1 = builder
                .create_or_update_file_manifest_vlob("alice@dev1", wksp1_id, new_id, wksp1_id)
                .customize(|e| {
                    let manifest = Arc::make_mut(&mut e.manifest);
                    manifest.size = block_access.size.get();
                    manifest.blocks = vec![block_access];
                })
                .map(|e| e.manifest.clone());

            (
                new_id,
                vec![created(&bar_v1), replaced(&root, &new_v1, &bar_v1)],
            )
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// Add `count` unrelated files to the workspace root, one root version each.
fn add_unrelated_root_versions(
    builder: &mut TestbedTemplateBuilder,
    realm_id: VlobID,
    count: usize,
) {
    for i in 0..count {
        let other_id = builder
            .create_or_update_file_manifest_vlob("alice@dev1", realm_id, None, realm_id)
            .map(|e| e.manifest.id);
        let name: EntryName = format!("other{i}.txt").parse().unwrap();
        builder
            .create_or_update_workspace_manifest_vlob("alice@dev1", realm_id)
            .customize_children([(name, Some(other_id))].into_iter());
    }
}

/// Same as `replaced_with_many_folder_versions_in_between`, but the replacement
/// is beyond the search window (10 versions after the anchor): it is not detected,
/// so the timeline starts with the new entry.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_beyond_search_window_forward(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");

    let (new_id, expected) = env
        .customize(|builder| {
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"imported");

            // 10 versions in between, so the replacement is the 11th version
            // after the anchor
            add_unrelated_root_versions(builder, wksp1_id, 10);

            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(new_v1.id))].into_iter());

            (new_v1.id, vec![created(&new_v1)])
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// Same as `replaced_with_parent_synced_before_child`, but the replacement is
/// beyond the search window (more than 10 versions before the anchor): it is not
/// detected, so the timeline starts with the new entry.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_beyond_search_window_backward(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");

    let (new_id, expected) = env
        .customize(|builder| {
            let new_id = builder.counters.next_entry_id();
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(new_id))].into_iter());

            // 10 versions after the replacement: the anchor (root version at
            // `new_v1` timestamp) is 10 versions after the replacement, so the
            // window (the 10 versions before the anchor) only contains versions
            // referencing the new entry
            add_unrelated_root_versions(builder, wksp1_id, 10);

            let block_access = builder
                .create_block("alice@dev1", wksp1_id, b"imported".as_ref())
                .as_block_access(0);
            let new_v1 = builder
                .create_or_update_file_manifest_vlob("alice@dev1", wksp1_id, new_id, wksp1_id)
                .customize(|e| {
                    let manifest = Arc::make_mut(&mut e.manifest);
                    manifest.size = block_access.size.get();
                    manifest.blocks = vec![block_access];
                })
                .map(|e| e.manifest.clone());

            (new_id, vec![created(&new_v1)])
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// The name was free in the parent version right before the new entry appeared:
/// this is a new file, not a replacement.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn deleted_then_recreated_with_same_name(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");

    let (new_id, expected) = env
        .customize(|builder| {
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", None)].into_iter());
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"new bar");
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("bar.txt", Some(new_v1.id))].into_iter());

            (new_v1.id, vec![created(&new_v1)])
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/// A brand new file (no replacement involved) added to a folder.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn new_file_in_folder(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");

    let (new_id, expected) = env
        .customize(|builder| {
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"new");
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("new.txt", Some(new_v1.id))].into_iter());

            (new_v1.id, vec![created(&new_v1)])
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, expected);
}

/*
 * Not synced entries
 */

/// No server: this also checks no request is sent for a placeholder
/// (otherwise we would get an `Offline` error).
#[parsec_test(testbed = "minimal_client_ready")]
async fn never_synced_file(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let new_id = ops.create_file("/new.txt".parse().unwrap()).await.unwrap();

    let timeline = ops.list_file_timeline(new_id).await.unwrap();
    p_assert_eq!(timeline, vec![]);
}

/*
 * Errors
 */

/// No server: folders are detected from the local storage.
#[parsec_test(testbed = "minimal_client_ready")]
async fn entry_is_folder(#[values("root", "child_folder")] kind: &str, env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_foo_id: VlobID = *env.template.get_stuff("wksp1_foo_id");

    let entry_id = match kind {
        "root" => wksp1_id,
        "child_folder" => wksp1_foo_id,
        unknown => panic!("Unknown kind: {unknown}"),
    };

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let err = ops.list_file_timeline(entry_id).await.unwrap_err();
    p_assert_matches!(err, WorkspaceListFileTimelineError::EntryIsFolder);
}

#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn entry_not_found(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let err = ops.list_file_timeline(VlobID::default()).await.unwrap_err();
    p_assert_matches!(err, WorkspaceListFileTimelineError::EntryNotFound);
}

#[parsec_test(testbed = "minimal_client_ready")]
async fn offline(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");
    let wksp1_bar_txt_id: VlobID = *env.template.get_stuff("wksp1_bar_txt_id");

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let err = ops.list_file_timeline(wksp1_bar_txt_id).await.unwrap_err();
    p_assert_matches!(err, WorkspaceListFileTimelineError::Offline(_));
}

/// The parent folder references a replaced entry that doesn't exist on the server:
/// we fail instead of returning a partial timeline.
#[parsec_test(testbed = "minimal_client_ready", with_server)]
async fn replaced_entry_not_found(env: &TestbedEnv) {
    let wksp1_id: VlobID = *env.template.get_stuff("wksp1_id");

    let new_id = env
        .customize(|builder| {
            let ghost_id = builder.counters.next_entry_id();
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("ghost.txt", Some(ghost_id))].into_iter());
            let new_v1 = create_file(builder, "alice@dev1", wksp1_id, wksp1_id, b"imported");
            builder
                .create_or_update_workspace_manifest_vlob("alice@dev1", wksp1_id)
                .customize_children([("ghost.txt", Some(new_v1.id))].into_iter());

            new_v1.id
        })
        .await;

    let alice = env.local_device("alice@dev1");
    let ops = workspace_ops_factory(&env.discriminant_dir, &alice, wksp1_id).await;

    let err = ops.list_file_timeline(new_id).await.unwrap_err();
    p_assert_matches!(
        err,
        WorkspaceListFileTimelineError::Internal(err)
        if err.to_string().starts_with("Synced entry unknown to the server")
    );
}
