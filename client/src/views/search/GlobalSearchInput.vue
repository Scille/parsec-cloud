<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div>
    <ms-search-input
      :placeholder="placeholder"
      :debounce="300"
      v-model="pattern"
      @change="onSearchValueChange"
      @clear="onClear"
    />
    <search-resource-type-select
      v-model="resourceType"
      @update:model-value="onResourceSelected"
    />
  </div>
</template>

<script setup lang="ts">
import { SearchResourceTypeSelect } from '@/components/search';
import {
  fromQuerySearchParams,
  getCurrentRouteName,
  getCurrentRouteQuery,
  getWorkspaceHandle,
  navigateTo,
  Query,
  QuerySearchParams,
  routerGoBack,
  Routes,
  SearchResourceType,
  toQuerySearchParams,
  watchRoute,
} from '@/router';
import { MsSearchInput, Translatable } from 'megashark-lib';
import { computed, ComputedRef, onMounted, ref } from 'vue';

const pattern = ref('');
const resourceType = ref<SearchResourceType>(SearchResourceType.All);

const placeholder: ComputedRef<Translatable> = computed(() => {
  if (resourceType.value === SearchResourceType.Files) {
    if (getWorkspaceHandle() !== undefined) {
      return 'SEARCH THIS WORKSPACES';
    }
    return 'SEARCH FILES';
  } else if (resourceType.value === SearchResourceType.Users) {
    return 'SEARCH USERS';
  } else if (resourceType.value === SearchResourceType.Workspaces) {
    return 'FILTER WORKSPACES';
  } else {
    return 'SEARCH ALL';
  }
});

onMounted(() => {
  const currentRoute = getCurrentRouteName();
  if (currentRoute === Routes.Users) {
    resourceType.value = SearchResourceType.Users;
  } else if (currentRoute === Routes.Documents) {
    resourceType.value = SearchResourceType.Files;
  } else if (currentRoute === Routes.Workspaces) {
    resourceType.value = SearchResourceType.Workspaces;
  } else {
    resourceType.value = SearchResourceType.All;
  }
});

watchRoute(async (newRoute) => {
  const currentRoute = newRoute.name as Routes;
  const query = newRoute.query as Query;
  if (query.search) {
    const params = toQuerySearchParams(query.search);
    if (params) {
      resourceType.value = params.resource.type;
      pattern.value = params.pattern;
      return;
    }
  }
  pattern.value = '';
  if (currentRoute === Routes.Users) {
    resourceType.value = SearchResourceType.Users;
  } else if (currentRoute === Routes.Documents) {
    resourceType.value = SearchResourceType.Files;
  } else if (currentRoute === Routes.Workspaces) {
    resourceType.value = SearchResourceType.Workspaces;
  } else {
    resourceType.value = SearchResourceType.All;
  }
});

async function onResourceSelected(): Promise<void> {
  if (getCurrentRouteName() === Routes.Search) {
    onSearchValueChange();
  }
}

async function onClear(): Promise<void> {
  await routerGoBack();
}

async function onSearchValueChange(): Promise<void> {
  if (pattern.value.length < 3) {
    return;
  }

  if (getCurrentRouteName() === Routes.Search) {
    // Refresh
    const query = getCurrentRouteQuery();
    if (!query.search) {
      return;
    }
    const params = toQuerySearchParams(query.search);
    if (!params) {
      return;
    }
    params.pattern = pattern.value;
    params.resource.type = resourceType.value;
    if (params.resource.workspace && params.resource.type !== SearchResourceType.Files) {
      params.resource.workspace = undefined;
    }
    await navigateTo(Routes.Search, { query: { search: fromQuerySearchParams(params) }, replace: true });
  } else {
    // Navigate to search page
    const searchParams: QuerySearchParams = {
      pattern: pattern.value,
      resource: { type: resourceType.value, workspace: getWorkspaceHandle() },
    };
    await navigateTo(Routes.Search, { query: { search: fromQuerySearchParams(searchParams) } });
  }
}
</script>

<style scoped lang="scss"></style>
