<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div>
    <ms-search-input
      :placeholder="placeholder"
      :debounce="300"
      @change="onSearchValueChange"
      v-model="pattern"
    />
  </div>
</template>

<script setup lang="ts">
import { fromQuerySearchParams, getCurrentRouteName, getCurrentRouteQuery, getWorkspaceHandle, navigateTo, Query, QuerySearchParams, Routes, SearchResourceType, toQuerySearchParams, watchRoute } from '@/router';
import { MsSearchInput, Translatable } from 'megashark-lib';
import { computed, ComputedRef, onMounted, ref } from 'vue';

const pattern = ref('');
const placeholder: ComputedRef<Translatable> = computed(() => {
  if (currentRoute.value === Routes.Workspaces) {
    return 'SEARCH IN ALL WORKSPACES';
  } else if (currentRoute.value === Routes.Documents) {
    return 'SEARCH IN THIS WORKSPACE';
  }
  return 'SEARCH';
});
const currentRoute = ref<Routes>(getCurrentRouteName() ?? Routes.Workspaces);

watchRoute(async (newRoute) => {
  currentRoute.value = newRoute.name as Routes;
  if (!(newRoute.query as Query).search) {
    pattern.value = '';
  }
});

onMounted(() => {
  currentRoute.value = getCurrentRouteName() ?? Routes.Workspaces;
});

async function onSearchValueChange(): Promise<void> {
  if (pattern.value.length < 3) {
    return;
  }

  if (currentRoute.value === Routes.Search) {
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
    await navigateTo(Routes.Search, { query: { search: fromQuerySearchParams(params) }, replace: true });
  } else {
    // Navigate to search page
    let searchParams!: QuerySearchParams;
    if (currentRoute.value === Routes.Workspaces) {
      searchParams = { pattern: pattern.value, resource: { type: SearchResourceType.All }};
    } else if (currentRoute.value === Routes.Documents) {
      searchParams = { pattern: pattern.value, resource: { type: SearchResourceType.Files, workspace: getWorkspaceHandle() } };
    } else if (currentRoute.value === Routes.Users) {
      searchParams = { pattern: pattern.value, resource: { type: SearchResourceType.Users } };
    }
    await navigateTo(Routes.Search, { query: { search: fromQuerySearchParams(searchParams) } });
  }
}
</script>

<style scoped lang="scss">

</style>
