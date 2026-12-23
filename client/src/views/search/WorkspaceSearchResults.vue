<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div class="workspace-search-results">
    <div class="results-header">
      <ion-text class="results-header__title">
        {{ $msTranslate('FoldersPage.search.title') }}
        <span class="results-header__count">
          ({{
            $msTranslate({
              key: 'FoldersPage.search.resultsCount',
              data: { count: searchResults.length },
              count: searchResults.length,
            })
          }})
        </span>
      </ion-text>
    </div>
    <ion-list
      class="list-container workspaces-list-container results-list-container"
      v-show="searchResults.length > 0"
      id="search-page-workspace-list"
    >
      <ion-list-header
        class="list-header workspaces-list-header"
        lines="full"
        v-if="isLargeDisplay"
      >
        <ion-text class="list-header-label ion-text-nowrap header-label-name">
          <span class="label-text">{{ $msTranslate('FoldersPage.listDisplayTitles.name') }}</span>
        </ion-text>
        <ion-text class="list-header-label list-item-end ion-text-nowrap header-label-space" />
      </ion-list-header>
      <div
        v-for="result in searchResults"
        :key="result.id"
      >
        {{ result.name }} {{ $msTranslate(getWorkspaceRoleTranslationKey(result.selfRole).label) }}
      </div>
    </ion-list>
    <div
      v-show="searchResults.length === 0 && !active"
      class="results-empty"
    >
      <ms-image
        :image="NoSearchResults"
        class="results-empty__image"
      />
      <ion-text class="results-empty__title">
        {{ $msTranslate('FoldersPage.search.noResults.title') }}
      </ion-text>
      <ion-text class="results-empty__subtitle">
        {{ $msTranslate('FoldersPage.search.noResults.subtitle') }}
      </ion-text>
    </div>
  </div>
</template>

<script setup lang="ts">
import NoSearchResults from '@/assets/images/no-element-file.svg?raw';
import { WorkspaceInfo } from '@/parsec';
import { getWorkspaceRoleTranslationKey } from '@/services/translation';
import { IonList, IonListHeader, IonText } from '@ionic/vue';
import { MsImage, useWindowSize } from 'megashark-lib';

defineProps<{
  pattern: string;
  searchResults: Array<WorkspaceInfo>;
  active: boolean;
}>();

defineEmits<{
  (e: 'itemClick', entry: WorkspaceInfo): void;
  (e: 'menuItemClick', event: Event, entry: WorkspaceInfo, onFinished: () => void): void;
}>();

const { isLargeDisplay } = useWindowSize();
</script>

<style scoped lang="scss">
.workspace-search-results {
  padding: ms.spacing('padding-3xl') ms.spacing('padding-3xl') ms.spacing('padding-none') ms.spacing('padding-3xl');
  border-radius: ms.radius('2xl');
  background: ms.color('surface-base-default');
  border: ms.border('thin') solid ms.color('border-neutral-default-subtle');
  box-shadow: ms.shadow('input');
  height: 100%;
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-3xl');
  overflow: hidden;
  position: relative;

  @include ms.responsive-breakpoint('sm') {
    border: none;
    padding: ms.spacing('padding-none');
  }

  &::after {
    content: '';
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 1.75rem;
    background: linear-gradient(180deg, transparent, ms.color('surface-base-default'));
    z-index: 10;
    transition: opacity 0.2s;

    @include ms.responsive-breakpoint('sm') {
      display: none;
    }
  }
}

#search-page-workspace-list {
  padding: ms.spacing('padding-none');
}

.results-header {
  display: flex;
  gap: ms.spacing('gap-lg');
  position: relative;

  @include ms.responsive-breakpoint('lg') {
    flex-direction: column;
  }

  @include ms.responsive-breakpoint('sm') {
    padding: ms.spacing('padding-3xl') ms.spacing('padding-3xl') ms.spacing('padding-none');
  }

  &__title {
    @include ms.font('heading-h3');
    color: ms.color('text-base-body');
  }

  &__count {
    @include ms.font('label-lg-medium');
    color: ms.color('text-base-description');
  }

  &__info {
    width: fit-content;
    position: absolute;
    right: 0;
    padding: ms.spacing('padding-lg') ms.spacing('padding-2xl') !important;

    @include ms.responsive-breakpoint('lg') {
      position: relative;
      width: 100%;
    }
  }
}

.results-list-container {
  flex-grow: 1;
  overflow: auto;
  min-height: 300px;

  .workspaces-list-header {
    background: ms.color('surface-base-default');
    backdrop-filter: none;
  }
}

.results-empty {
  display: flex;
  justify-content: center;
  flex-direction: column;
  align-items: center;
  text-align: center;
  color: ms.color('text-base-body');
  height: 100%;
  gap: ms.spacing('gap-lg');

  &__title {
    @include ms.font('body-lg-medium');
    color: ms.color('text-base-body');
    margin-top: 1rem;
  }

  &__subtitle {
    @include ms.font('body-lg-regular');
    color: ms.color('text-base-description');
    max-width: 25rem;
  }
}
</style>
