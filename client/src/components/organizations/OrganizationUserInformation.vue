<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div class="organization-users">
    <div class="card-header">
      <ion-title class="card-header__title">
        {{ $msTranslate('OrganizationPage.users.title') }}
      </ion-title>

      <ion-button
        class="card-header__button user-download-button color-secondary"
        @click="exportUsers"
        v-show="orgInfo.clientInfo.currentProfile === UserProfile.Admin"
        fill="outline"
      >
        <ms-image
          :image="DownloadIcon"
          class="user-download-button__icon button-icon-left"
        />
        {{ $msTranslate('export.exportUsers') }}
      </ion-button>
    </div>

    <div class="card-content">
      <div class="users-active">
        <div class="users-active__value">
          <ion-text class="users-active__number">{{ orgInfo.users.active }}</ion-text>
          <ion-text class="users-active__label">
            {{ $msTranslate({ key: 'OrganizationPage.users.activeUsers', count: orgInfo.users.active }) }}
          </ion-text>
        </div>
        <ion-text class="users-active__total">
          {{
            $msTranslate({
              key: 'OrganizationPage.users.totalUsers',
              data: { total: orgInfo.users.total },
            })
          }}
        </ion-text>
      </div>

      <div class="card-section profile-allocation">
        <ion-text class="card-section__title">
          {{ $msTranslate('OrganizationPage.users.allocation.title') }}
        </ion-text>

        <div class="users-bar">
          <div
            v-if="orgInfo.users.admins > 0"
            class="users-bar__segment users-bar__segment--admins"
            :style="{ flexGrow: orgInfo.users.admins }"
          />
          <div
            v-if="orgInfo.users.standards > 0"
            class="users-bar__segment users-bar__segment--standards"
            :style="{ flexGrow: orgInfo.users.standards }"
          />
          <div
            v-if="orgInfo.users.outsiders > 0"
            class="users-bar__segment users-bar__segment--outsiders"
            :style="{ flexGrow: orgInfo.users.outsiders }"
          />
        </div>

        <div class="users-legend">
          <div class="users-legend__item users-legend__item--admins">
            <ion-text class="users-legend__label">
              {{ $msTranslate({ key: 'OrganizationPage.users.allocation.admins', count: orgInfo.users.admins }) }}
            </ion-text>
            <ion-text class="users-legend__value">{{ orgInfo.users.admins }}</ion-text>
          </div>
          <div class="users-legend__item users-legend__item--standards">
            <ion-text class="users-legend__label">
              {{ $msTranslate({ key: 'OrganizationPage.users.allocation.standards', count: orgInfo.users.standards }) }}
            </ion-text>
            <ion-text class="users-legend__value">{{ orgInfo.users.standards }}</ion-text>
          </div>
          <div
            v-if="orgInfo.clientInfo.serverOrganizationConfig.userProfileOutsiderAllowed"
            class="users-legend__item users-legend__item--outsiders"
          >
            <ion-text class="users-legend__label">
              {{ $msTranslate({ key: 'OrganizationPage.users.allocation.outsiders', count: orgInfo.users.outsiders }) }}
            </ion-text>
            <ion-text class="users-legend__value">{{ orgInfo.users.outsiders }}</ion-text>
          </div>
        </div>
      </div>

      <div class="card-divider" />

      <div class="card-section other-profiles">
        <ion-text class="card-section__title">
          {{ $msTranslate('OrganizationPage.users.otherUsers') }}
        </ion-text>

        <div class="other-profiles__list">
          <!-- Revoked -->
          <div class="other-profiles__item">
            <div class="other-profiles__info">
              <div class="other-profiles__icon other-profiles__icon--revoked">
                <ion-icon
                  class="other-profiles__icon-image"
                  :icon="personRemove"
                />
              </div>
              <ion-text class="other-profiles__label">
                {{ $msTranslate({ key: 'OrganizationPage.users.revokedUsers', count: orgInfo.users.revoked }) }}
              </ion-text>
            </div>
            <ion-text class="other-profiles__value">{{ orgInfo.users.revoked }}</ion-text>
          </div>

          <!-- Frozen -->
          <div class="other-profiles__item">
            <div class="other-profiles__info">
              <div class="other-profiles__icon other-profiles__icon--frozen">
                <ion-icon
                  class="other-profiles__icon-image"
                  :icon="snow"
                />
              </div>
              <ion-text class="other-profiles__label">
                {{ $msTranslate({ key: 'OrganizationPage.users.frozenUsers', count: orgInfo.users.frozen }) }}
              </ion-text>
            </div>
            <ion-text class="other-profiles__value">{{ orgInfo.users.frozen }}</ion-text>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { OrganizationInfo, UserProfile } from '@/parsec';
import { exportAllUsers } from '@/services/export';
import { Information, InformationLevel, InformationManager, InformationManagerKey, PresentationMode } from '@/services/informationManager';
import { IonButton, IonIcon, IonText, IonTitle } from '@ionic/vue';
import { personRemove, snow } from 'ionicons/icons';
import { DownloadIcon, MsImage, openSpinnerModal } from 'megashark-lib';
import { inject, Ref } from 'vue';

defineProps<{
  orgInfo: OrganizationInfo;
}>();

const informationManager: Ref<InformationManager> = inject(InformationManagerKey)!;

async function exportUsers(): Promise<void> {
  const modal = await openSpinnerModal('export.exporting');
  const result = await exportAllUsers();
  if (!result) {
    informationManager.value.present(
      new Information({
        message: 'export.exportUsersFailed',
        level: InformationLevel.Error,
      }),
      PresentationMode.Toast,
    );
  }
  modal.dismiss();
}
</script>

<style scoped lang="scss">
.organization-users {
  --color-admins: #{ms.color('surface-extra-purple-default')};
  --color-standards: #{ms.color('surface-information-default')};
  --color-outsiders: #{ms.color('surface-extra-orange-default')};
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-3xl');
  width: 100%;
  padding: ms.spacing('padding-4xl');
  background: ms.color('surface-base-default');
  border-radius: ms.radius('4xl');
  box-shadow: ms.shadow('elevation-sm');
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: ms.spacing('gap-2xl');
  width: 100%;

  &__title {
    @include ms.font('heading-h4');
    color: ms.color('text-base-heading');
  }

  &__button {
    flex-shrink: 0;
  }
}

.user-download-button__icon {
  --fill-color: #{ms.color('icon-neutral-default')};
  width: 1rem;
}

.users-active {
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-xs');
  margin-bottom: 0.75rem;

  &__value {
    display: flex;
    align-items: baseline;
    gap: ms.spacing('gap-sm');
  }

  &__number {
    @include ms.font('heading-h2');
    color: ms.color('text-base-heading');
  }

  &__label {
    @include ms.font('body-lg-medium');
    color: ms.color('text-base-label');
  }

  &__total {
    @include ms.font('body-sm-medium');
    color: ms.color('text-base-description');
  }
}

.card-content {
  display: flex;
  flex-direction: column;
  width: 100%;
  gap: ms.spacing('gap-3xl');
}

.card-divider {
  width: 100%;
  height: ms.border('thin');
  background: ms.color('border-base-default');
}

.card-section {
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-lg');

  &__title {
    @include ms.font('body-md-bold');
    color: ms.color('text-base-heading');
  }
}

.users-bar {
  display: flex;
  gap: ms.spacing('gap-sm');
  width: 100%;
  height: 0.75rem;
  border-radius: ms.radius('full');
  overflow: hidden;

  &__segment {
    height: 100%;
    border-radius: ms.radius('xl');
    opacity: ms.opacity('8');

    &--admins {
      background: var(--color-admins);
    }

    &--standards {
      background: var(--color-standards);
    }

    &--outsiders {
      background: var(--color-outsiders);
    }
  }
}

.users-legend {
  display: flex;
  gap: ms.spacing('gap-sm');
  flex-direction: column;

  &__item {
    display: flex;
    align-items: center;
    gap: ms.spacing('gap-lg');

    &::before {
      content: '';
      width: 0.5rem;
      height: 0.5rem;
      border-radius: ms.radius('full');
      flex-shrink: 0;
    }

    &--admins::before {
      background: var(--color-admins);
    }

    &--standards::before {
      background: var(--color-standards);
    }

    &--outsiders::before {
      background: var(--color-outsiders);
    }
  }

  &__label {
    @include ms.font('label-md-medium');
    color: ms.color('text-base-label');
  }

  &__value {
    @include ms.font('body-md-bold');
    color: ms.color('text-base-label');
  }
}

.other-profiles {
  &__list {
    display: flex;
    gap: ms.spacing('gap-lg');

    @include ms.responsive-breakpoint('sm') {
      flex-direction: column;
    }
  }

  &__item {
    display: flex;
    flex: 1;
    align-items: center;
    justify-content: space-between;
    gap: ms.spacing('gap-lg');
    padding: ms.spacing('padding-lg') ms.spacing('padding-3xl') ms.spacing('padding-lg') ms.spacing('padding-lg');
    background: ms.color('surface-base-default-secondary');
    border-radius: ms.radius('2xl');
  }

  &__info {
    display: flex;
    align-items: center;
    gap: ms.spacing('gap-2xl');
  }

  &__icon {
    display: flex;
    align-items: center;
    padding: ms.spacing('padding-md');
    border-radius: ms.radius('lg');

    &--revoked {
      background: ms.color('surface-error-default-subtle-pressed');
      color: ms.color('icon-error-default');
    }

    &--frozen {
      color: ms.color('icon-neutral-default');
      background: ms.color('surface-neutral-default-subtle-pressed');
    }
  }

  &__icon-image {
    width: 1.125rem;
    font-size: 1.125rem;
  }

  &__label {
    @include ms.font('label-md-medium');
    color: ms.color('text-base-label');
  }

  &__value {
    @include ms.font('body-lg-bold');
    color: ms.color('text-base-label');
  }
}
</style>
