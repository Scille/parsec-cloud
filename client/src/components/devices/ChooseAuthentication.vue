<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div
    class="choose-auth-page"
    :class="isWeb() ? 'choose-auth-page--web' : ''"
  >
    <div
      class="choose-auth-list"
      v-if="authentication === undefined"
    >
      <ion-text
        class="choose-auth-list__label"
        v-show="showTitle"
      >
        {{ $msTranslate('Authentication.description') }}
      </ion-text>
      <ion-radio-group
        v-model="authentication"
        class="radio-list"
        :class="isWeb() ? 'radio-list--web' : ''"
        @ion-change="onChange"
      >
        <ion-radio
          class="item-radio radio-list-item"
          label-placement="end"
          justify="start"
          :value="DevicePrimaryProtectionStrategyTag.Password"
          :disabled="authMethodIsDisabled(DevicePrimaryProtectionStrategyTag.Password)"
        >
          <authentication-card
            @click="onMethodSelected(DevicePrimaryProtectionStrategyTag.Password)"
            :state="getAuthCardState(DevicePrimaryProtectionStrategyTag.Password)"
            :auth-method="DevicePrimaryProtectionStrategyTag.Password"
          />
        </ion-radio>
        <ion-radio
          class="item-radio radio-list-item"
          label-placement="end"
          justify="start"
          :value="DevicePrimaryProtectionStrategyTag.Keyring"
          :disabled="authMethodIsDisabled(DevicePrimaryProtectionStrategyTag.Keyring)"
        >
          <authentication-card
            :auth-method="DevicePrimaryProtectionStrategyTag.Keyring"
            :state="getAuthCardState(DevicePrimaryProtectionStrategyTag.Keyring)"
          />
        </ion-radio>

        <ion-radio
          class="item-radio radio-list-item"
          label-placement="end"
          justify="start"
          :value="DevicePrimaryProtectionStrategyTag.PKI"
          :disabled="authMethodIsDisabled(DevicePrimaryProtectionStrategyTag.PKI)"
        >
          <authentication-card
            @click="onMethodSelected(DevicePrimaryProtectionStrategyTag.PKI)"
            :state="getAuthCardState(DevicePrimaryProtectionStrategyTag.PKI)"
            :auth-method="DevicePrimaryProtectionStrategyTag.PKI"
          />
        </ion-radio>

        <ion-radio
          class="item-radio radio-list-item"
          label-placement="end"
          :value="DevicePrimaryProtectionStrategyTag.OpenBao"
          justify="start"
          :disabled="authMethodIsDisabled(DevicePrimaryProtectionStrategyTag.OpenBao)"
        >
          <authentication-card
            :state="getAuthCardState(DevicePrimaryProtectionStrategyTag.OpenBao)"
            @click="onMethodSelected(DevicePrimaryProtectionStrategyTag.OpenBao)"
            :auth-method="DevicePrimaryProtectionStrategyTag.OpenBao"
          />
        </ion-radio>
      </ion-radio-group>
    </div>

    <div
      class="choose-auth-choice"
      v-else
    >
      <div v-if="authentication === DevicePrimaryProtectionStrategyTag.Keyring">
        <div class="method-chosen">
          <authentication-card
            :auth-method="DevicePrimaryProtectionStrategyTag.Keyring"
            :state="querying ? AuthenticationCardState.Disabled : AuthenticationCardState.Update"
            @update-clicked="changeAuthenticationMethod"
          />
        </div>
        <keyring-information />
      </div>

      <div v-if="authentication === DevicePrimaryProtectionStrategyTag.Password">
        <div class="method-chosen">
          <authentication-card
            :auth-method="DevicePrimaryProtectionStrategyTag.Password"
            :state="querying ? AuthenticationCardState.Disabled : AuthenticationCardState.Update"
            @update-clicked="changeAuthenticationMethod"
          />
        </div>
        <ms-choose-password-input
          ref="choosePassword"
          class="choose-password"
          @on-enter-keyup="$emit('enterPressed')"
        />
      </div>

      <div v-if="authentication === DevicePrimaryProtectionStrategyTag.PKI">
        <div class="method-chosen">
          <authentication-card
            :auth-method="DevicePrimaryProtectionStrategyTag.PKI"
            :state="querying ? AuthenticationCardState.Disabled : AuthenticationCardState.Update"
            @update-clicked="changeAuthenticationMethod"
          />
        </div>
        <certificate-selection
          :purpose="CertificatePurpose.Encrypt"
          @certificate-selected="certif = $event"
        />
      </div>

      <div v-if="authentication === DevicePrimaryProtectionStrategyTag.OpenBao && serverConfig?.openbao && openBaoAuthAvailable">
        <div class="method-chosen">
          <authentication-card
            :auth-method="DevicePrimaryProtectionStrategyTag.OpenBao"
            :state="querying ? AuthenticationCardState.Disabled : AuthenticationCardState.Update"
            @update-clicked="changeAuthenticationMethod()"
          />
        </div>
        <div class="sso-provider-list">
          <sso-provider-card
            v-for="provider in serverConfig.openbao.auths"
            :key="provider.id"
            :provider="provider"
            :is-connected="openBaoClient?.getConnectionInfo()?.provider === provider.id"
            @sso-selected="onSSOLoginClicked"
          />
          <ms-spinner
            v-if="querying"
            class="spinner"
          />
        </div>
      </div>

      <ms-report-text
        v-if="error"
        :theme="MsReportTheme.Error"
        class="choose-auth-error"
      >
        {{ $msTranslate(error) }}
        <a
          v-if="failedProvider?.helpLink"
          :href="failedProvider.helpLink"
          target="_blank"
          rel="noopener noreferrer"
          class="sso-help-link"
        >
          {{ $msTranslate('Authentication.sso.errors.needHelp') }}
        </a>
      </ms-report-text>
    </div>
  </div>
</template>

<script setup lang="ts">
import KeyringInformation from '@/components/devices/KeyringInformation.vue';
import SsoProviderCard from '@/components/devices/SsoProviderCard.vue';
import CertificateSelection from '@/components/misc/CertificateSelection.vue';
import authenticationCard from '@/components/profile/AuthenticationCard.vue';
import { AuthenticationCardState } from '@/components/profile/types';
import {
  CertificatePurpose,
  CertificateWithDetailsValid,
  constructSaveStrategy,
  DevicePrimaryProtectionStrategyTag,
  DeviceSaveStrategy,
  isKeyringAvailable,
  isSmartcardAvailable,
  isWeb,
  OpenBaoAuthConfig,
  openCertificate,
  PrimaryProtectionStrategy,
  ServerConfig,
} from '@/parsec';
import { formatOpenBaoError, OpenBaoClient, openBaoConnect } from '@/services/openBao';
import { IonRadio, IonRadioGroup, IonText } from '@ionic/vue';
import { MsChoosePasswordInput, MsReportText, MsReportTheme, MsSpinner, Translatable } from 'megashark-lib';
import { computed, nextTick, onMounted, ref, useTemplateRef } from 'vue';

const authentication = ref<DevicePrimaryProtectionStrategyTag | undefined>(undefined);
const keyringAvailable = ref(false);
const choosePasswordRef = useTemplateRef<InstanceType<typeof MsChoosePasswordInput>>('choosePassword');
const certif = ref<CertificateWithDetailsValid | undefined>(undefined);
const openBaoClient = ref<undefined | OpenBaoClient>(undefined);
const smartcardAvailable = ref(false);
const querying = ref(false);

const error = ref<Translatable | undefined>(undefined);
const failedProvider = ref<OpenBaoAuthConfig | undefined>(undefined);

const openBaoAuthAvailable = computed(() => {
  return props.serverConfig?.openbao && props.serverConfig?.openbao.auths.length > 0;
});

const props = defineProps<{
  showTitle?: boolean;
  activeAuth?: DevicePrimaryProtectionStrategyTag;
  serverConfig?: ServerConfig;
}>();

defineExpose({
  areFieldsCorrect,
  authentication,
  getSaveStrategy,
});

const emits = defineEmits<{
  (e: 'authReset'): void;
  (e: 'enterPressed'): void;
}>();

onMounted(async () => {
  keyringAvailable.value = props.activeAuth === DevicePrimaryProtectionStrategyTag.Keyring ? true : await isKeyringAvailable();
  smartcardAvailable.value = await isSmartcardAvailable();
});

async function onChange(_value: any): Promise<void> {
  if (authentication.value === DevicePrimaryProtectionStrategyTag.Password && choosePasswordRef.value) {
    await choosePasswordRef.value.setFocus();
  }
}

function getAuthCardState(auth: DevicePrimaryProtectionStrategyTag): AuthenticationCardState {
  if (props.serverConfig && !props.serverConfig.isAuthMethodAllowed(auth)) {
    return AuthenticationCardState.Forbidden;
  }
  switch (auth) {
    case DevicePrimaryProtectionStrategyTag.Password:
      return AuthenticationCardState.Default;
    case DevicePrimaryProtectionStrategyTag.Keyring:
      if (!keyringAvailable.value) {
        return AuthenticationCardState.Unavailable;
      }
      return auth === props.activeAuth ? AuthenticationCardState.Active : AuthenticationCardState.Default;
    case DevicePrimaryProtectionStrategyTag.PKI:
      if (!smartcardAvailable.value) {
        return AuthenticationCardState.Unavailable;
      }
      return auth === props.activeAuth ? AuthenticationCardState.Active : AuthenticationCardState.Default;
    case DevicePrimaryProtectionStrategyTag.OpenBao:
      if (!openBaoAuthAvailable.value) {
        return AuthenticationCardState.Unavailable;
      }
      return auth === props.activeAuth ? AuthenticationCardState.Active : AuthenticationCardState.Default;
    default:
      return AuthenticationCardState.Default;
  }
}

function authMethodIsDisabled(auth: DevicePrimaryProtectionStrategyTag): boolean {
  const state = getAuthCardState(auth);
  return [AuthenticationCardState.Disabled, AuthenticationCardState.Forbidden, AuthenticationCardState.Unavailable].includes(state);
}

async function onMethodSelected(method: DevicePrimaryProtectionStrategyTag): Promise<void> {
  authentication.value = method;
  error.value = '';
  if (method === DevicePrimaryProtectionStrategyTag.Password) {
    await nextTick();
    if (choosePasswordRef.value) {
      choosePasswordRef.value.setFocus();
    }
  }
}

async function changeAuthenticationMethod(): Promise<void> {
  authentication.value = undefined;
  certif.value = undefined;
  error.value = '';
  emits('authReset');
}

async function getSaveStrategy(): Promise<DeviceSaveStrategy | undefined> {
  if (authentication.value === DevicePrimaryProtectionStrategyTag.Keyring) {
    return constructSaveStrategy(PrimaryProtectionStrategy.useKeyring());
  } else if (authentication.value === DevicePrimaryProtectionStrategyTag.OpenBao) {
    if (!openBaoClient.value) {
      window.nativeAPI.log('error', 'Selected auth is openBao but no client available');
      return undefined;
    }
    return constructSaveStrategy(PrimaryProtectionStrategy.useOpenBao(openBaoClient.value.getConnectionInfo()));
  } else if (authentication.value === DevicePrimaryProtectionStrategyTag.PKI) {
    if (certif.value?.encryptCert) {
      const certResult = await openCertificate(certif.value.encryptCert.reference);
      if (certResult.ok) {
        return constructSaveStrategy(PrimaryProtectionStrategy.useSmartcard(certResult.value));
      }
    }
    return undefined;
  } else if (choosePasswordRef.value?.password) {
    return constructSaveStrategy(PrimaryProtectionStrategy.usePassword(choosePasswordRef.value?.password));
  }
  return undefined;
}

async function areFieldsCorrect(): Promise<boolean> {
  if (keyringAvailable.value && authentication.value === DevicePrimaryProtectionStrategyTag.Keyring) {
    return true;
  } else if (authentication.value === DevicePrimaryProtectionStrategyTag.Password && choosePasswordRef.value) {
    return await choosePasswordRef.value.areFieldsCorrect();
  } else if (authentication.value === DevicePrimaryProtectionStrategyTag.OpenBao && openBaoClient.value !== undefined) {
    return true;
  } else if (authentication.value === DevicePrimaryProtectionStrategyTag.PKI) {
    return certif.value !== undefined;
  }
  return false;
}

async function onSSOLoginClicked(provider: OpenBaoAuthConfig): Promise<void> {
  if (querying.value) {
    window.nativeAPI.log('warn', 'Clicked on SSO login while already login in');
    return;
  }
  if (!props.serverConfig?.openbao) {
    error.value = 'Authentication.sso.errors.openBaoUnavailable';
    window.nativeAPI.log('error', 'SSO is not available on this server');
    return;
  }
  try {
    error.value = undefined;
    failedProvider.value = undefined;
    querying.value = true;
    const result = await openBaoConnect(
      props.serverConfig.openbao.serverUrl,
      provider.id,
      provider.mountPath,
      props.serverConfig.openbao.secret.mountPath,
      props.serverConfig.openbao.transitMountPath,
    );
    if (!result.ok) {
      failedProvider.value = provider;
      error.value = formatOpenBaoError(result.error, provider);
      window.nativeAPI.log('error', `Error logging in via SSO: ${JSON.stringify(result.error)}`);
      return;
    }
    openBaoClient.value = result.value;
  } finally {
    querying.value = false;
  }
}
</script>

<style scoped lang="scss">
.choose-auth-list {
  padding: ms.spacing('padding-none') ms.spacing('padding-none') ms.spacing('padding-sm');

  &__label {
    @include ms.font('body-md-regular');
    color: ms.color('text-brand-default');
    margin-bottom: 1rem;
    display: block;
  }

  .radio-list {
    display: flex;
    flex-direction: column;
    gap: ms.spacing('gap-lg');
  }

  // eslint-disable-next-line vue-scoped-css/no-unused-selector
  .item-radio {
    z-index: 2;

    &.radio-disabled {
      &::part(container) {
        opacity: ms.opacity('3');
      }

      &::part(label) {
        opacity: ms.opacity('10');
        display: flex;
        gap: ms.spacing('gap-xs');
      }
    }

    &::part(mark) {
      background: none;
      transition: none;
      transform: none;
    }

    &::part(label) {
      display: flex;
      flex-direction: column;
      align-items: flex-start;
      margin: 0;
      overflow: visible;
      width: 100%;
    }

    &::part(container) {
      display: none;
    }
  }
}

.choose-auth-choice {
  .method-chosen {
    display: flex;
    flex-direction: column;
    gap: ms.spacing('gap-lg');
    margin-bottom: 1.5rem;

    &__title {
      color: ms.color('text-base-description');
    }
  }

  .choose-password {
    padding: ms.spacing('padding-4xl') ms.spacing('padding-3xl');
    border: ms.border('thin') solid ms.color('border-base-default');
    border-radius: ms.radius('2xl') ms.radius('none') ms.radius('2xl') ms.radius('2xl');
    box-shadow: ms.shadow('elevation-sm');
    background: ms.color('surface-base-default');

    @include ms.responsive-breakpoint('sm') {
      border-top: ms.border('thin') solid ms.color('border-base-default');
    }
  }
}

.choose-auth-page--web {
  padding: ms.spacing('padding-none');

  .choose-password {
    border-radius: ms.radius('none');
    border: ms.border('none');
    box-shadow: none;
    padding: ms.spacing('padding-none') ms.spacing('padding-sm');
    background: none;
  }
}

.sso-provider-list {
  margin-top: 1.25rem;
}

.choose-auth-error {
  margin-top: 1rem;
}
</style>
