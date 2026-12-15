// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use std::sync::Arc;

use libparsec_types::prelude::*;

use crate::workspace::store::resolve_path::ResolvePathForReparentingError;
use libparsec_platform_storage::workspace::UpdateManifestData;

use super::per_manifest_update_lock::{
    ManifestUpdateClearCacheOnCancellation, ManifestUpdateLockGuard,
};

pub(super) type UpdateManifestsForReparentingError = super::WorkspaceStoreOperationError;
pub(crate) type ForUpdateReparentingError = ResolvePathForReparentingError;

pub(super) async fn resolve_path_for_update_reparenting<'a>(
    store: &'a super::WorkspaceStore,
    src_parent_path: &FsPath,
    src_child_name: &EntryName,
    dst_parent_path: &FsPath,
    // In most reparenting we don't even care if the destination exists given
    // it is simply overwritten by the source.
    // However this is not the case when doing an exchange between source and
    // destination, given in this case the destination's `parent` field must
    // also be modified.
    dst_child_name: Option<&EntryName>,
) -> Result<ReparentingUpdater<'a>, ForUpdateReparentingError> {
    let resolution = super::resolve_path::resolve_path_for_reparenting(
        store,
        src_parent_path,
        src_child_name,
        dst_parent_path,
        dst_child_name,
    )
    .await?;

    Ok(ReparentingUpdater {
        src_parent_manifest: resolution.src_parent_manifest,
        src_child_manifest: resolution.src_child_manifest,
        dst_parent_manifest: resolution.dst_parent_manifest,
        dst_child_manifest: resolution.dst_child_manifest,
        guards: ReparentingUpdaterGuards {
            store,
            _update_guards: (
                resolution.src_parent_update_lock_guard,
                resolution.src_child_update_lock_guard,
                resolution.dst_parent_update_lock_guard,
                resolution.dst_child_update_lock_guard,
            ),
        },
    })
}

pub(crate) struct ReparentingUpdater<'a> {
    pub src_parent_manifest: Arc<LocalFolderManifest>,
    pub src_child_manifest: ArcLocalChildManifest,
    pub dst_parent_manifest: Arc<LocalFolderManifest>,
    pub dst_child_manifest: Option<ArcLocalChildManifest>,
    guards: ReparentingUpdaterGuards<'a>,
}

struct ReparentingUpdaterGuards<'a> {
    store: &'a super::WorkspaceStore,
    _update_guards: (
        ManifestUpdateLockGuard,
        ManifestUpdateLockGuard,
        ManifestUpdateLockGuard,
        Option<ManifestUpdateLockGuard>,
    ),
}

impl ReparentingUpdater<'_> {
    pub(crate) async fn update_manifests(self) -> Result<(), UpdateManifestsForReparentingError> {
        // Note `guards` is only dropped at the end of the function, hence protecting
        // it against any concurrent operation.
        let ReparentingUpdater {
            src_parent_manifest,
            src_child_manifest,
            dst_parent_manifest,
            dst_child_manifest,
            guards,
        } = self;
        let store = guards.store;

        // 1) Insert in database

        let src_parent_update_data = UpdateManifestData {
            entry_id: src_parent_manifest.base.id,
            base_version: src_parent_manifest.base.version,
            need_sync: src_parent_manifest.need_sync,
            encrypted: src_parent_manifest.dump_and_encrypt(&store.device.local_symkey),
        };
        let src_child_update_data = match &src_child_manifest {
            ArcLocalChildManifest::File(src_child_manifest) => UpdateManifestData {
                entry_id: src_child_manifest.base.id,
                base_version: src_child_manifest.base.version,
                need_sync: src_child_manifest.need_sync,
                encrypted: src_child_manifest.dump_and_encrypt(&store.device.local_symkey),
            },
            ArcLocalChildManifest::Folder(src_child_manifest) => UpdateManifestData {
                entry_id: src_child_manifest.base.id,
                base_version: src_child_manifest.base.version,
                need_sync: src_child_manifest.need_sync,
                encrypted: src_child_manifest.dump_and_encrypt(&store.device.local_symkey),
            },
        };
        let dst_parent_update_data = UpdateManifestData {
            entry_id: dst_parent_manifest.base.id,
            base_version: dst_parent_manifest.base.version,
            need_sync: dst_parent_manifest.need_sync,
            encrypted: dst_parent_manifest.dump_and_encrypt(&store.device.local_symkey),
        };

        // Guard against a cancellation between the storage commit and the cache update
        // (which would leave the cache with outdated manifests).
        let clear_cache_on_cancellation = ManifestUpdateClearCacheOnCancellation::new_multiple(
            store,
            src_parent_manifest.base.id,
            Some(src_child_manifest.id()),
            Some(dst_parent_manifest.base.id),
            dst_child_manifest.as_ref().map(|manifest| manifest.id()),
        );

        match &dst_child_manifest {
            // 3 manifests to update
            None => {
                store
                    .data
                    .with_storage(|maybe_storage| async move {
                        let storage = maybe_storage
                            .as_mut()
                            .ok_or_else(|| UpdateManifestsForReparentingError::Stopped)?;

                        storage
                            .update_manifests(
                                [
                                    src_parent_update_data,
                                    src_child_update_data,
                                    dst_parent_update_data,
                                ]
                                .into_iter(),
                            )
                            .await
                            .map_err(UpdateManifestsForReparentingError::Internal)
                    })
                    .await?;
            }

            // 4 manifests to update (including destination child manifest)
            Some(dst_child_manifest) => {
                let dst_child_update_data = match &dst_child_manifest {
                    ArcLocalChildManifest::File(dst_child_manifest) => UpdateManifestData {
                        entry_id: dst_child_manifest.base.id,
                        base_version: dst_child_manifest.base.version,
                        need_sync: dst_child_manifest.need_sync,
                        encrypted: dst_child_manifest.dump_and_encrypt(&store.device.local_symkey),
                    },
                    ArcLocalChildManifest::Folder(dst_child_manifest) => UpdateManifestData {
                        entry_id: dst_child_manifest.base.id,
                        base_version: dst_child_manifest.base.version,
                        need_sync: dst_child_manifest.need_sync,
                        encrypted: dst_child_manifest.dump_and_encrypt(&store.device.local_symkey),
                    },
                };

                store
                    .data
                    .with_storage(|maybe_storage| async move {
                        let storage = maybe_storage
                            .as_mut()
                            .ok_or_else(|| UpdateManifestsForReparentingError::Stopped)?;

                        storage
                            .update_manifests(
                                [
                                    src_parent_update_data,
                                    src_child_update_data,
                                    dst_parent_update_data,
                                    dst_child_update_data,
                                ]
                                .into_iter(),
                            )
                            .await
                            .map_err(UpdateManifestsForReparentingError::Internal)
                    })
                    .await?;
            }
        }

        // 2) Update the cache

        store.data.with_current_view_cache(move |cache| {
            cache
                .manifests
                .insert(ArcLocalChildManifest::Folder(src_parent_manifest));
            cache
                .manifests
                .insert(ArcLocalChildManifest::Folder(dst_parent_manifest));
            cache.manifests.insert(src_child_manifest);
            if let Some(dst_child_manifest) = dst_child_manifest {
                cache.manifests.insert(dst_child_manifest);
            }
        });

        clear_cache_on_cancellation.defuse();

        Ok(())
    }
}
