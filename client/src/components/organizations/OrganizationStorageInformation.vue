<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div class="organization-storage">
    <div class="card-header">
      <ion-title class="card-header__title">
        {{ $msTranslate('OrganizationPage.size.title') }}
      </ion-title>
    </div>
    <div class="card-content">
      <ion-text class="card-content__info">
        {{ $msTranslate('OrganizationPage.size.information') }}
      </ion-text>
      <template v-if="orgInfo.size">
        <div class="storage-total">
          <ion-text class="storage-total__value">
            {{ $msTranslate(formatFileSize(orgInfo.size.data + orgInfo.size.metadata)) }}
          </ion-text>
          <ion-text class="storage-total__suffix">
            {{ $msTranslate('OrganizationPage.size.used') }}
          </ion-text>
          <ion-text class="storage-total__tag storage-total__tag--information">
            {{ $msTranslate('OrganizationPage.size.unlimited') }}
          </ion-text>
        </div>

        <div class="storage-legend">
          <div class="storage-legend__item">
            <ion-text class="storage-legend__label">
              {{ $msTranslate('OrganizationPage.size.data') }}
            </ion-text>
            <ion-text class="storage-legend__value">
              {{ $msTranslate(formatFileSize(orgInfo.size.data)) }}
            </ion-text>
          </div>
          <div class="storage-legend__item">
            <ion-text class="storage-legend__label">
              {{ $msTranslate('OrganizationPage.size.metadata') }}
            </ion-text>
            <ion-text class="storage-legend__value">
              {{ $msTranslate(formatFileSize(orgInfo.size.metadata)) }}
            </ion-text>
          </div>
        </div>
      </template>
      <div
        v-else
        class="warning"
      >
        {{ $msTranslate('OrganizationPage.size.unavailable') }}
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { formatFileSize } from '@/common/file';
import { OrganizationInfo } from '@/parsec';
import { IonText, IonTitle } from '@ionic/vue';

defineProps<{
  orgInfo: OrganizationInfo;
}>();
</script>

<style scoped lang="scss">
.organization-storage {
  display: flex;
  flex-direction: column;
  background: ms.color('surface-base-default');
  gap: ms.spacing('gap-2xl');
  width: 100%;
  border-radius: ms.radius('4xl');
  height: fit-content;
  box-shadow: ms.shadow('elevation-sm');
  padding: ms.spacing('padding-4xl');

  .card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: ms.spacing('gap-lg');
    width: 100%;

    &__title {
      @include ms.font('heading-h4');
      color: ms.color('text-base-heading');
      padding: ms.spacing('padding-none');
    }
  }

  .card-content {
    display: flex;
    flex-direction: column;
    width: 100%;
    gap: ms.spacing('gap-3xl');

    &__info {
      @include ms.font('body-lg-regular');
      color: ms.color('text-base-description');
    }
  }

  .storage-total {
    display: flex;
    align-items: baseline;
    gap: ms.spacing('gap-md');

    &__value {
      @include ms.font('heading-h3');
      color: ms.color('text-base-heading');
    }

    &__suffix {
      @include ms.font('label-md-medium');
      color: ms.color('text-base-description');
    }

    &__tag {
      @include ms.font('label-sm-emphasis');
      flex-shrink: 0;
      margin-left: auto;
      padding: ms.spacing('padding-sm') ms.spacing('padding-lg');
      border-radius: ms.radius('2xl');
      box-shadow: ms.shadow('elevation-xs');

      &--information {
        color: ms.color('text-information-default');
        background: ms.color('surface-information-default-subtle');
      }
    }
  }

  .storage-legend {
    display: flex;
    flex-direction: column;
    gap: ms.spacing('gap-lg');

    &__item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: ms.spacing('gap-lg');
    }

    &__label {
      @include ms.font('body-md-regular');
      color: ms.color('text-base-label');
    }

    &__value {
      @include ms.font('body-md-bold');
      color: ms.color('text-base-label');
    }
  }

  .warning {
    @include ms.font('label-sm-emphasis');
    width: fit-content;
    color: ms.color('text-warning-default');
    padding: ms.spacing('padding-sm') ms.spacing('padding-lg');
    border-radius: ms.radius('2xl');
    background: ms.color('surface-warning-default-subtle');
  }
}
</style>
