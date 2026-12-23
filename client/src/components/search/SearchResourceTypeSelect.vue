<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <ms-dropdown
    class="search-resource-type-select"
    :options="options"
    :disabled="disabled"
    :default-option-key="modelValue"
    :appearance="MsAppearance.Outline"
    @change="onChange"
  />
</template>

<script setup lang="ts">
import { getSearchResourceTypeDisplay } from '@/components/search/utils';
import { SearchResourceType } from '@/router';
import { MsAppearance, MsDropdown, MsDropdownChangeEvent, MsOptions } from 'megashark-lib';

const props = defineProps<{
  modelValue: SearchResourceType;
  disabled?: boolean;
}>();

const emits = defineEmits<{
  (e: 'update:modelValue', value: SearchResourceType): void;
}>();

const options = new MsOptions(
  [SearchResourceType.All, SearchResourceType.Users, SearchResourceType.Files, SearchResourceType.Workspaces].map((resourceType) => {
    return { key: resourceType, label: getSearchResourceTypeDisplay(resourceType).label };
  }),
);

function onChange(event: MsDropdownChangeEvent): void {
  if (event.option.key !== props.modelValue) {
    emits('update:modelValue', event.option.key);
  }
}
</script>

<style scoped lang="scss">
.search-resource-type-select {
  flex-shrink: 0;

  &.dropdown-container {
    width: auto;
  }
}
</style>
