// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

use std::sync::{Arc, Mutex};

use libparsec_platform_async::event::{Event, EventListener};
use libparsec_types::prelude::*;

/// This structure provide a way to lock independently each manifest for update.
/// Once taken, a `ManifestUpdateLockGuard` is returned to the caller, which
/// automatically release the lock on drop.
pub(super) struct PerManifestUpdateLock {
    per_manifest_lock: Arc<Mutex<Vec<(VlobID, EntryLockState)>>>,
}

impl std::fmt::Debug for PerManifestUpdateLock {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        let per_manifest_lock = self.per_manifest_lock.lock().expect("Mutex is poisoned");
        f.debug_struct("PerManifestUpdateLock")
            .field("per_manifest_lock", &*per_manifest_lock)
            .finish()
    }
}

/// We cannot just use a simple async mutex to protect update of manifests.
///
/// This is because the manifests cache is itself behind a sync mutex (which
/// must be released before waiting on the per manifest async mutex !).
/// The natural solution to this is to wrap the per manifest async mutex in an
/// Arc, but this creates a new issue: the `ManifestUpdateLockGuard` would then
/// have to keep both the `Arc<AsyncMutex>` and the corresponding `AsyncMutexGuard`.
/// However this is not possible given the guard takes a reference on the mutex !
///
/// Hence we basically have to re-implement a custom async mutex using the lower-level
/// event system.
#[derive(Debug)]
enum EntryLockState {
    /// A single coroutine has locked the manifest
    Taken,
    /// Multiple coroutines want to lock the manifest: the first has the lock
    /// and the subsequent ones are listening on the event (which will be fired
    /// when the first coroutine releases the manifest).
    /// Note this means all coroutines waiting for the event will fight with no
    /// fairness to take the lock (it's basically up to the tokio scheduler).
    TakenWithConcurrency(Event),
}

pub(super) enum ManifestUpdateLockTakeOutcome {
    // The updater object is responsible to release the update lock on drop.
    // Hence this object must be created as soon as possible otherwise a deadlock
    // could occur (typically in case of an early return due to error handling)
    Taken(ManifestUpdateLockGuard),
    NeedWait(EventListener),
}

impl PerManifestUpdateLock {
    pub(super) fn new() -> Self {
        Self {
            per_manifest_lock: Arc::new(Mutex::new(Vec::new())),
        }
    }

    pub(super) fn is_taken(&self, entry_id: VlobID) -> bool {
        let per_manifest_lock = self.per_manifest_lock.lock().expect("Mutex is poisoned");

        per_manifest_lock.iter().any(|(id, _)| *id == entry_id)
    }

    pub(super) fn take(&mut self, entry_id: VlobID) -> ManifestUpdateLockTakeOutcome {
        let mut per_manifest_lock = self.per_manifest_lock.lock().expect("Mutex is poisoned");

        let found = per_manifest_lock.iter_mut().find(|(id, _)| *id == entry_id);

        match found {
            // Entry is missing: the manifest is not currently under update
            None => {
                per_manifest_lock.push((entry_id, EntryLockState::Taken));
                let guard = ManifestUpdateLockGuard {
                    entry_id,
                    per_manifest_lock: self.per_manifest_lock.clone(),
                };
                // It's official: we are now the one and only updating this manifest !
                ManifestUpdateLockTakeOutcome::Taken(guard)
            }

            // The entry is present: the manifest is already taken for update !
            Some((_, state)) => match state {
                // Apart from the coroutine currently updating the manifest, nobody
                // else is waiting for it... except us!
                // So it's our job to setup the event to get notified when the manifest
                // is again available for update.
                EntryLockState::Taken => {
                    let event = Event::new();
                    let listener = event.listen();
                    *state = EntryLockState::TakenWithConcurrency(event);
                    ManifestUpdateLockTakeOutcome::NeedWait(listener)
                }
                // Multiple coroutines are already waiting to get their hands on
                // this manifest, we are just the n+1 :)
                EntryLockState::TakenWithConcurrency(event) => {
                    ManifestUpdateLockTakeOutcome::NeedWait(event.listen())
                }
            },
        }
    }

    pub(super) fn try_take(&mut self, entry_id: VlobID) -> Option<ManifestUpdateLockGuard> {
        let mut per_manifest_lock = self.per_manifest_lock.lock().expect("Mutex is poisoned");

        let found = per_manifest_lock.iter_mut().find(|(id, _)| *id == entry_id);

        match found {
            // Entry is missing: the manifest is not currently under update
            None => {
                per_manifest_lock.push((entry_id, EntryLockState::Taken));
                let guard = ManifestUpdateLockGuard {
                    entry_id,
                    per_manifest_lock: self.per_manifest_lock.clone(),
                };
                // It's official: we are now the one and only updating this manifest !
                Some(guard)
            }

            // The entry is present: the manifest is already taken for update !
            Some(_) => None,
        }
    }
}

// Note this should not be made `Clone` !
pub(super) struct ManifestUpdateLockGuard {
    entry_id: VlobID,
    per_manifest_lock: Arc<Mutex<Vec<(VlobID, EntryLockState)>>>,
}

impl std::fmt::Debug for ManifestUpdateLockGuard {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("ManifestUpdateLockGuard")
            .field("entry_id", &self.entry_id)
            .finish_non_exhaustive()
    }
}

impl Drop for ManifestUpdateLockGuard {
    fn drop(&mut self) {
        let mut per_manifest_lock = self.per_manifest_lock.lock().expect("Mutex is poisoned");

        let (index, (_, state)) = per_manifest_lock
            .iter()
            .enumerate()
            .find(|(_, (id, _))| *id == self.entry_id)
            // `ManifestUpdateLockGuard` constructor is private, so it can only be
            // created in `take`, and is only removed once here (since we take ownership).
            .expect("Must be present");

        // If other coroutines are waiting for the manifest, now is the time to notify them !
        if let EntryLockState::TakenWithConcurrency(event) = state {
            event.notify(usize::MAX);
        }

        // We remove the entry altogether, this is the way to signify it is free to take now
        per_manifest_lock.swap_remove(index);
    }
}

/// A manifest update consist of two steps:
/// 1. async, write manifest+chunks to storage (single DB transaction).
/// 2. sync, update the in-memory cache to match.
///
/// However a coroutine cancellation between 1 and 2 leaves the cache in an
/// outdated state.
/// Hence this guard to prevent this: it must be explicitly disabled once the
/// the cache has been updated, otherwise its `Drop` takes care of clearing the
/// potentially-outdated cache.
pub(super) struct ManifestUpdateClearCacheOnCancellation<'a> {
    store: &'a super::WorkspaceStore,
    entry_id1: VlobID,
    entry_id2: Option<VlobID>,
    entry_id3: Option<VlobID>,
    entry_id4: Option<VlobID>,
}

impl<'a> ManifestUpdateClearCacheOnCancellation<'a> {
    pub fn new(store: &'a super::WorkspaceStore, entry_id: VlobID) -> Self {
        Self {
            store,
            entry_id1: entry_id,
            entry_id2: None,
            entry_id3: None,
            entry_id4: None,
        }
    }

    pub fn new_multiple(
        store: &'a super::WorkspaceStore,
        entry_id1: VlobID,
        entry_id2: Option<VlobID>,
        entry_id3: Option<VlobID>,
        entry_id4: Option<VlobID>,
    ) -> Self {
        Self {
            store,
            entry_id1,
            entry_id2,
            entry_id3,
            entry_id4,
        }
    }

    pub fn defuse(self) {
        // Just prevent the Drop from being executed
        std::mem::forget(self);
    }
}

impl Drop for ManifestUpdateClearCacheOnCancellation<'_> {
    fn drop(&mut self) {
        self.store.data.with_current_view_cache(|cache| {
            cache.manifests.remove(&self.entry_id1);
            if let Some(entry_id2) = self.entry_id2 {
                cache.manifests.remove(&entry_id2);
            }
            if let Some(entry_id3) = self.entry_id3 {
                cache.manifests.remove(&entry_id3);
            }
            if let Some(entry_id4) = self.entry_id4 {
                cache.manifests.remove(&entry_id4);
            }
        });
    }
}
