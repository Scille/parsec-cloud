<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div class="organization-info">
    <div class="card-header">
      <ion-title class="card-header__title">
        {{ $msTranslate('OrganizationPage.configuration.title') }}
      </ion-title>
    </div>

    <div class="card-content">
      <div class="info-list">
        <!-- Workspace deletion delay -->
        <div class="info-list-item">
          <ion-text class="info-list-item__title">
            {{ $msTranslate('OrganizationPage.configuration.workspaceDeletionDelay') }}
          </ion-text>
          <ion-text class="info-list-item__value">
            {{
              $msTranslate(
                orgInfo.workspaceDeletionDelay === 0
                  ? 'WorkspacesPage.trashWorkspace.deletionDelay.immediate'
                  : formatWorkspaceDeletionDelay(orgInfo.workspaceDeletionDelay),
              )
            }}
          </ion-text>
        </div>
        <!-- Outsider profile -->
        <div class="info-list-item">
          <ion-text class="info-list-item__title">
            {{ $msTranslate('OrganizationPage.configuration.outsidersAllowed') }}
          </ion-text>
          <div
            class="info-list-item__value info-list-item__badge"
            :class="orgInfo.clientInfo.serverOrganizationConfig.userProfileOutsiderAllowed ? 'success' : 'warning'"
          >
            {{
              orgInfo.clientInfo.serverOrganizationConfig.userProfileOutsiderAllowed
                ? $msTranslate('OrganizationPage.configuration.allowed')
                : $msTranslate('OrganizationPage.configuration.forbidden')
            }}
          </div>
        </div>
        <!-- User limit -->
        <div class="info-list-item">
          <ion-text class="info-list-item__title">
            {{ $msTranslate('OrganizationPage.configuration.userLimit') }}
          </ion-text>
          <ion-text
            class="info-list-item__value"
            v-if="orgInfo.userLimit !== undefined"
          >
            {{ orgInfo.userLimit }}
          </ion-text>
          <div
            v-else
            class="info-list-item__value info-list-item__badge information"
          >
            {{ $msTranslate('OrganizationPage.configuration.unlimited') }}
          </div>
        </div>
      </div>

      <!-- Sequester -->
      <div class="info-list-item sequester">
        <div class="sequester__content">
          <ion-text class="info-list-item__title">
            {{ $msTranslate('OrganizationPage.configuration.sequester') }}
          </ion-text>
          <i18n-t
            scope="global"
            keypath="OrganizationPage.configuration.sequesterDescription"
            tag="ion-text"
            class="sequester__description"
          >
            <template #link>
              <a
                class="sequester__link"
                @click="Env.Links.openSequesterDocumentationLink"
              >
                {{ $msTranslate('OrganizationPage.configuration.moreDetails') }}
              </a>
            </template>
          </i18n-t>
        </div>
        <div
          class="info-list-item__value info-list-item__badge"
          :class="orgInfo.clientInfo.isOrganizationSequestered ? 'success' : 'neutral'"
        >
          {{
            orgInfo.clientInfo.isOrganizationSequestered
              ? $msTranslate('OrganizationPage.configuration.allowed')
              : $msTranslate('OrganizationPage.configuration.forbidden')
          }}
        </div>
      </div>

      <div class="card-divider" />

      <div class="card-header">
        <ion-title class="card-header__title">
          {{ $msTranslate('OrganizationPage.configuration.serverInformation') }}
        </ion-title>
      </div>

      <div class="info-list">
        <!-- Server addr -->
        <div class="info-list-item">
          <ion-text class="info-list-item__title">
            {{ $msTranslate('OrganizationPage.configuration.server') }}
          </ion-text>
          <ion-text
            class="info-list-item__value"
            id="server-address"
          >
            {{ serverHostname }}
          </ion-text>
        </div>
        <!-- Server version -->
        <div class="info-list-item">
          <ion-label class="info-list-item__title">
            {{ $msTranslate('OrganizationPage.configuration.serverVersion') }}
          </ion-label>
          <ion-text
            class="info-list-item__value"
            id="server-version"
            v-if="serverConfig && serverConfig.serverVersion"
          >
            {{ serverConfig.serverVersion }}
          </ion-text>
          <div
            v-else
            id="unavailable-server-version"
            class="info-list-item__value info-list-item__badge warning"
          >
            {{ $msTranslate('OrganizationPage.size.unavailable') }}
          </div>
        </div>
        <!-- Organization addr -->
        <div class="info-list-item organization-address">
          <ion-text class="info-list-item__title organization-address__title">
            {{ $msTranslate('OrganizationPage.configuration.serverAddress') }}
          </ion-text>
          <div class="organization-address-value">
            <ion-text class="organization-address-value__text">
              {{ orgInfo.clientInfo.organizationAddr }}
            </ion-text>
            <ion-button
              fill="clear"
              size="small"
              id="copy-link-btn"
              class="color-secondary"
              slot="icon-only"
              @click="copyAddress(orgInfo.clientInfo.organizationAddr)"
              v-if="!addressCopiedToClipboard"
            >
              <ion-icon
                class="icon-copy"
                :icon="copy"
              />
            </ion-button>
            <ion-text
              v-if="addressCopiedToClipboard"
              class="organization-address-value__copied"
            >
              {{ $msTranslate('OrganizationPage.configuration.copyPath') }}
            </ion-text>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { formatWorkspaceDeletionDelay } from '@/components/workspaces/utils';
import { OrganizationInfo, parseParsecAddr, ServerConfig } from '@/parsec';
import { Env } from '@/services/environment';
import { Information, InformationLevel, InformationManager, InformationManagerKey, PresentationMode } from '@/services/informationManager';
import { IonButton, IonIcon, IonLabel, IonText, IonTitle } from '@ionic/vue';
import { copy } from 'ionicons/icons';
import { Clipboard } from 'megashark-lib';
import { inject, onMounted, Ref, ref } from 'vue';

const informationManager: Ref<InformationManager> = inject(InformationManagerKey)!;
const addressCopiedToClipboard = ref(false);
const serverHostname = ref('');

const props = defineProps<{
  orgInfo: OrganizationInfo;
  serverConfig: ServerConfig | null;
}>();

onMounted(async () => {
  const result = await parseParsecAddr(props.orgInfo.clientInfo.organizationAddr);
  if (result.ok) {
    serverHostname.value = result.value.hostname;
  }
});

async function copyAddress(address: string): Promise<void> {
  const result = await Clipboard.writeText(address);
  if (result) {
    addressCopiedToClipboard.value = true;
    setTimeout(() => {
      addressCopiedToClipboard.value = false;
    }, 5000);
  } else {
    informationManager.value.present(
      new Information({
        message: 'OrganizationPage.configuration.copyFailed',
        level: InformationLevel.Error,
      }),
      PresentationMode.Toast,
    );
  }
}
</script>

<style scoped lang="scss">
.organization-info {
  display: flex;
  flex-direction: column;
  background: ms.color('surface-base-default');
  gap: ms.spacing('gap-3xl');
  width: 100%;
  border-radius: ms.radius('4xl');
  box-shadow: ms.shadow('elevation-sm');
  padding: ms.spacing('padding-5xl') ms.spacing('padding-4xl') ms.spacing('padding-4xl');

  .card-header {
    display: flex;
    align-items: center;
    width: 100%;

    &__title {
      @include ms.font('heading-h4');
      color: ms.color('text-base-heading');
      padding: ms.spacing('padding-none');
    }
  }

  .card-divider {
    width: 100%;
    height: ms.border('thin');
    background: ms.color('border-base-default');
  }

  .card-content {
    display: flex;
    flex-direction: column;
    width: 100%;
    gap: ms.spacing('gap-3xl');
  }

  .info-list {
    padding: ms.spacing('padding-none');
    display: flex;
    flex-direction: column;
    gap: ms.spacing('gap-3xl');

    &-item {
      justify-content: space-between;
      display: flex;
      align-items: center;
      gap: ms.spacing('gap-3xl');

      &__title {
        @include ms.font('label-md-medium');
        color: ms.color('text-base-label');
      }

      &__value {
        @include ms.font('body-md-bold');
        color: ms.color('text-base-label');
        flex-shrink: 0;
      }

      &__badge {
        @include ms.font('label-sm-emphasis');
        padding: ms.spacing('padding-sm') ms.spacing('padding-lg');
        border-radius: ms.radius('2xl');
        box-shadow: ms.shadow('elevation-xs');
      }

      .success {
        color: ms.color('text-success-default');
        background: ms.color('surface-success-default-subtle');
      }

      .warning {
        color: ms.color('text-warning-default');
        background: ms.color('surface-warning-default-subtle');
      }

      .information {
        color: ms.color('text-information-default');
        background: ms.color('surface-information-default-subtle');
      }

      .neutral {
        color: ms.color('text-base-label');
        background: ms.color('surface-neutral-default-subtle');
      }
    }
  }

  .sequester {
    align-items: start;
    gap: ms.spacing('gap-xl');

    &__content {
      display: flex;
      flex-direction: column;
      flex: 1;
      gap: ms.spacing('gap-xs');
      min-width: 0;
    }

    &__description {
      @include ms.font('body-md-regular');
      color: ms.color('text-base-description');
    }

    &__link {
      @include ms.font('body-md-medium');
      cursor: pointer;

      &:hover {
        text-decoration: underline;
      }
    }
  }
}

.organization-address {
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-lg') !important;
  align-items: start;

  &__title {
    width: 100%;
  }

  &-value {
    color: ms.color('text-disabled-on-color');
    background-color: ms.color('surface-disabled-default');
    border: ms.border('thin') solid ms.color('border-disabled-default');
    border-radius: ms.radius('lg');
    padding: ms.spacing('padding-lg') ms.spacing('padding-sm') ms.spacing('padding-lg') ms.spacing('padding-2xl');
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: ms.spacing('gap-lg');
    overflow: hidden;
    width: 100%;
    height: ms.size('xl');

    &__text {
      @include ms.font('label-md-medium');
      white-space: nowrap;
      overflow-x: auto;
      overflow-y: hidden;
      scrollbar-gutter: auto;
      scrollbar-width: none;
    }

    &__copied {
      @include ms.font('body-md-regular');
      color: ms.color('text-success-default');
    }
  }
}
</style>
