<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <div>
    <span />
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue';

onMounted(async () => {
  // This component is just used for the redirection from the SSO,
  // no need to display anything since it's closed as soon as we
  // get the params.

  // Some OIDC providers return parameters in the URL fragment (#error=...)
  // instead of the query string (?error=...), so checking location.hash
  // when location.search is empty avoids missing those errors.
  const searchParams = new URLSearchParams(location.search);
  const hashParams = new URLSearchParams(location.hash.replace(/^#/, ''));
  const params = searchParams.has('code') || searchParams.has('error') ? searchParams : hashParams;

  const bc = new BroadcastChannel('openbao-oidc');
  if (params.has('code') && params.has('state')) {
    bc.postMessage({ ok: true, value: { code: params.get('code'), state: params.get('state') } });
  } else {
    bc.postMessage({
      ok: false,
      error: { error: params.get('error') ?? 'unknown', description: params.get('error_description') ?? undefined },
    });
  }
  bc.close();
  window.close();
});
</script>

<style scoped lang="scss"></style>
