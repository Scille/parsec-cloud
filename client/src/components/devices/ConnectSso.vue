<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div
    class="connect-sso"
    v-if="serverConfig.openbao"
  >
    <div class="sso-provider-list">
      <sso-provider-card
        v-for="provider in serverConfig.openbao.auths"
        :key="provider.id"
        :provider="provider"
        :is-connected="openBaoClient?.getConnectionInfo()?.provider === provider.id"
        @sso-selected="onSSOLoginClicked"
        :class="{ disabled: querying }"
      />
      <ms-spinner
        v-if="querying"
        class="spinner"
      />
    </div>
    <ms-report-text
      v-if="error"
      :theme="MsReportTheme.Error"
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
</template>

<script setup lang="ts">
import SsoProviderCard from '@/components/devices/SsoProviderCard.vue';
import { OpenBaoAuthConfig, ServerConfig } from '@/parsec';
import { formatOpenBaoError, OpenBaoClient, openBaoConnect, OpenBaoError } from '@/services/openBao';
import { MsReportText, MsReportTheme, MsSpinner, Translatable } from 'megashark-lib';
import { ref } from 'vue';

const openBaoClient = ref<OpenBaoClient | undefined>(undefined);
const querying = ref(false);
const error = ref<Translatable | undefined>(undefined);
const failedProvider = ref<OpenBaoAuthConfig | undefined>(undefined);

const props = defineProps<{
  serverConfig: ServerConfig;
}>();

const emits = defineEmits<{
  (e: 'openBaoConnected', client: OpenBaoClient): void;
  (e: 'openBaoConnectError', error: OpenBaoError): void;
}>();

defineExpose({
  getOpenBaoClient,
});

function getOpenBaoClient(): OpenBaoClient | undefined {
  return openBaoClient.value;
}

async function onSSOLoginClicked(provider: OpenBaoAuthConfig): Promise<void> {
  if (querying.value) {
    window.nativeAPI.log('warn', 'Clicked on SSO login while already login in');
    return;
  }
  if (!props.serverConfig?.openbao) {
    window.nativeAPI.log('error', 'OpenBao not enabled on this server');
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
      window.nativeAPI.log('error', `Error logging in via SSO: ${JSON.stringify(error.value)}`);
      emits('openBaoConnectError', result.error);
      return;
    }
    openBaoClient.value = result.value;
    emits('openBaoConnected', openBaoClient.value);
  } finally {
    querying.value = false;
  }
}
</script>

<style scoped lang="scss">
.connect-sso {
  display: flex;
  flex-direction: column;
  gap: ms.spacing('gap-3xl');

  .sso-provider-list {
    align-items: center;
  }
}
</style>
