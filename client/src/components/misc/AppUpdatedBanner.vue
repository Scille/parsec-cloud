<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div
    v-if="appUpdated"
    id="app-updated-banner"
    class="update-banner"
  >
    <div class="update-banner-content">
      <ion-button
        id="app-updated-whats-new-button"
        class="update-banner-whats-new"
        fill="clear"
        @click="openChanges"
      >
        <ms-image
          :image="Sparkles"
          class="update-banner-whats-new-icon"
        />
        <span class="update-banner-whats-new-text">
          {{ $msTranslate({ key: 'HomePage.appUpdated.title', data: { version: APP_VERSION } }) }}
        </span>
        <ms-image
          :image="OpenIcon"
          class="update-banner-whats-new-icon update-banner-whats-new-icon--open"
        />
      </ion-button>
    </div>
    <ion-button
      id="app-updated-close-button"
      slot="icon-only"
      class="update-banner-close"
      fill="clear"
      :aria-label="$msTranslate('HomePage.appUpdated.close')"
      @click="closeUpdateBanner"
    >
      <ion-icon
        :icon="close"
        class="update-banner-close__icon"
      />
    </ion-button>
  </div>
</template>

<script setup lang="ts">
import Sparkles from '@/assets/images/sparkles.svg?raw';
import { APP_VERSION, Env } from '@/services/environment';
import { useUpdateManager } from '@/services/updateManager';
import { IonButton, IonIcon } from '@ionic/vue';
import { close } from 'ionicons/icons';
import { MsImage, OpenIcon } from 'megashark-lib';
import { onMounted, ref } from 'vue';

const updateManager = useUpdateManager();
const appUpdated = ref<boolean>(false);

onMounted(async () => {
  appUpdated.value = await updateManager.hasAppBeenUpdated();
});

async function closeUpdateBanner(): Promise<void> {
  await updateManager.storeAppVersion();
  appUpdated.value = false;
}

async function openChanges(): Promise<void> {
  Env.Links.openWhatsNewLink();
}
</script>

<style lang="scss" scoped>
.update-banner {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  width: fit-content;
  flex-shrink: 0;
  border-radius: ms.radius('lg');
  overflow: hidden;
  z-index: 10;
  background: linear-gradient(93deg, ms.color('surface-extra-purple-default') 1%, ms.color('surface-extra-purple-default-pressed') 100%);
  box-shadow: ms.shadow('elevation-lg');

  &-content {
    display: flex;
    align-items: center;
    align-self: stretch;
    width: 100%;
    justify-content: center;
  }

  &-whats-new {
    white-space: nowrap;
    color: ms.color('text-neutral-on-color');
    --background: transparent;
    --background-hover: #{ms.color('surface-neutral-on-color')};
    height: 100%;
    margin: 0;

    &::part(native) {
      border-radius: ms.radius('none') !important;
      padding: ms.spacing('padding-xl') ms.spacing('padding-3xl');
    }

    @include ms.responsive-breakpoint('sm') {
      width: 100%;
    }

    &-text {
      margin-inline: ms.spacing('padding-lg');
      @include ms.font('heading-h5');
    }

    &-icon {
      width: 1.125rem;
      height: 1.125rem;
      flex-shrink: 0;
      --fill-color: #{ms.color('icon-neutral-on-color')};

      &--open {
        position: relative;
        top: 0;
        right: 0;
        transition: all 0.2s ease-in-out;
      }
    }

    &:hover .update-banner-whats-new-icon--open {
      top: -0.125rem;
      right: -0.125rem;
    }
  }

  &-close {
    --color: #{ms.color('icon-neutral-on-color')};
    --color-hover: #{ms.color('icon-neutral-on-color')};
    --background: transparent;
    --background-hover: #{ms.color('surface-neutral-on-color')};
    flex-shrink: 0;
    width: 2.5rem;
    height: auto;
    margin: 0;
    border-left: ms.border('thin') solid ms.color('border-neutral-on-color');

    &::part(native) {
      padding: ms.spacing('padding-xs');
      border-radius: ms.radius('none') !important;
    }

    &:hover {
      opacity: 1;
    }
  }
}
</style>
