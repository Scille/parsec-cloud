<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <ion-page>
    <ion-content>
      <div>
        <div v-if="workspacesSearch">
          <h1>WORKSPACES</h1>
          <workspace-search-results
            :search-results="workspacesSearch.results"
            :pattern="workspacesSearch.pattern"
            :active="workspacesSearch.active"
          />
        </div>
        <div v-if="usersSearch">
          <h1>USERS</h1>
          <user-search-results
            :search-results="usersSearch.results"
            :pattern="usersSearch.pattern"
            :active="usersSearch.active"
          />
        </div>
        <div v-if="filesSearch">
          <h1>FILES</h1>
          <file-search-results
            :search-results="filesSearch.results"
            :pattern="filesSearch.pattern"
            :active="filesSearch.active"
            :multiple-workspaces="(searchQuery?.resource as any).workspace === undefined"
          />
        </div>
      </div>
    </ion-content>
  </ion-page>
</template>

<script setup lang="ts">
import { Search } from '@/components/search/types';
import { fileSearch, FileSearchResult, listUsers, listWorkspaces, UserInfo, WorkspaceHandle, WorkspaceInfo } from '@/parsec';
import {
  getCurrentRouteQuery,
  Query,
  QuerySearchParams,
  routerGoBack,
  Routes,
  SearchResourceType,
  toQuerySearchParams,
  watchRoute,
} from '@/router';
import FileSearchResults from '@/views/search/FileSearchResults.vue';
import UserSearchResults from '@/views/search/UserSearchResults.vue';
import WorkspaceSearchResults from '@/views/search/WorkspaceSearchResults.vue';
import { IonContent, IonPage } from '@ionic/vue';
import { nextTick, onMounted, ref } from 'vue';

const searchQuery = ref<QuerySearchParams | undefined>(undefined);
const filesSearch = ref<Search<FileSearchResult> | undefined>(undefined);
const usersSearch = ref<Search<UserInfo> | undefined>(undefined);
const workspacesSearch = ref<Search<WorkspaceInfo> | undefined>(undefined);
let searchUsersAborter: AbortController | undefined = undefined;
let searchFilesAborter: AbortController | undefined = undefined;
let searchWorkspacesAborter: AbortController | undefined = undefined;

watchRoute(async (newRoute) => {
  if (newRoute.name === Routes.Search) {
    parseQuery(newRoute.query as Query);
  }
});

onMounted(() => {
  parseQuery(getCurrentRouteQuery());
});

function parseQuery(query: Query): void {
  if (!query.search) {
    routerGoBack();
  } else {
    searchQuery.value = toQuerySearchParams(query.search);
    startSearch();
  }
}

async function cancelSearch(): Promise<void> {
  if (searchUsersAborter) {
    searchUsersAborter.abort();
  }
  if (searchFilesAborter) {
    searchFilesAborter.abort();
  }
  if (searchWorkspacesAborter) {
    searchWorkspacesAborter.abort();
  }
  searchUsersAborter = undefined;
  searchFilesAborter = undefined;
  searchWorkspacesAborter = undefined;
}

async function searchUsers(pattern: string): Promise<void> {
  usersSearch.value = {
    results: [],
    pattern: pattern,
    active: true,
  };
  searchUsersAborter = new AbortController();
  const usersResult = await listUsers(false, pattern);
  if (usersResult.ok) {
    for (const user of usersResult.value) {
      if (usersSearch.value) {
        usersSearch.value.results.push(user);
        await nextTick();
      }
    }
  }
  if (usersSearch.value) {
    usersSearch.value.active = false;
  }
  searchUsersAborter = undefined;
}

async function searchWorkspaces(pattern: string): Promise<void> {
  workspacesSearch.value = {
    results: [],
    pattern: pattern,
    active: true,
  };
  pattern = pattern.toLocaleLowerCase();
  searchWorkspacesAborter = new AbortController();
  const workspacesResult = await listWorkspaces();
  if (workspacesResult.ok) {
    for (const workspace of workspacesResult.value) {
      if (workspacesSearch.value && workspace.name.toLocaleLowerCase().indexOf(pattern) !== -1) {
        workspacesSearch.value.results.push(workspace);
        await nextTick();
      }
    }
  }
  if (workspacesSearch.value) {
    workspacesSearch.value.active = false;
  }
  searchWorkspacesAborter = undefined;
}

async function searchFiles(pattern: string, workspaceHandle?: WorkspaceHandle): Promise<void> {
  filesSearch.value = {
    results: [],
    pattern: pattern,
    active: true,
  };
  searchFilesAborter = new AbortController();
  if (workspaceHandle) {
    for await (const result of fileSearch(workspaceHandle, '/', pattern, searchFilesAborter.signal)) {
      if (filesSearch.value) {
        filesSearch.value.results.push(result);
      }
      await nextTick();
    }
  } else {
    const workspacesResult = await listWorkspaces();
    if (!workspacesResult.ok) {
      return;
    }
    for (const wkInfo of workspacesResult.value) {
      for await (const result of fileSearch(wkInfo.handle, '/', pattern, searchFilesAborter.signal)) {
        if (filesSearch.value) {
          filesSearch.value.results.push(result);
        }
        await nextTick();
      }
    }
  }
  if (filesSearch.value) {
    filesSearch.value.active = false;
  }
  searchFilesAborter = undefined;
}

async function startSearch(): Promise<void> {
  if (!searchQuery.value || searchQuery.value.pattern.length < 3) {
    return;
  }
  await cancelSearch();

  filesSearch.value = undefined;
  usersSearch.value = undefined;
  workspacesSearch.value = undefined;
  if (searchQuery.value.resource.type === SearchResourceType.Users) {
    searchUsers(searchQuery.value.pattern);
  } else if (searchQuery.value.resource.type === SearchResourceType.Files) {
    searchFiles(searchQuery.value.pattern, searchQuery.value.resource?.workspace);
  } else if (searchQuery.value.resource.type === SearchResourceType.Workspaces) {
    searchWorkspaces(searchQuery.value.pattern);
  } else if (searchQuery.value.resource.type === SearchResourceType.All) {
    searchUsers(searchQuery.value.pattern);
    searchFiles(searchQuery.value.pattern);
    searchWorkspaces(searchQuery.value.pattern);
  }
}

// async function onSearchResultClick(entry: SearchResult): Promise<void> {
//   searchPattern.value = '';
//   await cancelSearch();
//   navigateTo(Routes.Documents, {
//     query: { documentPath: entry.parent, selectFile: entry.stats.name, workspaceHandle: entry.workspaceHandle },
//   });
// }

// async function onSearchResultContextMenu(event: Event, entry: SearchResult, onFinished?: () => void): Promise<void> {
//   if (!userInfo.value) {
//     return;
//   }
//   const wkInfoResult = await getWorkspaceInfo(entry.workspaceHandle);
//   if (!wkInfoResult.ok) {
//     return;
//   }

//   const action = await fileContextMenu.openEntryContextMenu(
//     event,
//     [entry.stats],
//     wkInfoResult.value.selfRole === WorkspaceRole.Reader,
//     true,
//   );

//   if (action) {
//     await fileContextMenu.dispatchContextMenuAction(action, [entry.stats], wkInfoResult.value, userInfo.value.currentProfile);
//     if ([FileAction.Delete, FileAction.Rename, FileAction.MoveTo, FileAction.MakeACopy].includes(action)) {
//       if (search.value) {
//         await startSearch(searchPattern.value);
//       }
//     }
//   }
//   if (onFinished) {
//     onFinished();
//   }
// }
</script>

<style scoped lang="scss"></style>
