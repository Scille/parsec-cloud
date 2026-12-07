// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { getServerConfig, isElectron, OpenBaoAuthConfig, Result } from '@/parsec';
import { getRouter } from '@/router';
import axios, { AxiosInstance } from 'axios';
import { Translatable } from 'megashark-lib';

// cspell:words AADSTS

enum OpenBaoErrorType {
  /** User manually closed the SSO login popup window before completing authentication. */
  Closed = 'closed',

  /** OpenBao returned an HTTP 2xx response, but expected fields (e.g., `auth_url` or `client_token`) were missing or malformed. */
  DataError = 'invalid-data',

  /** OpenBao server was reached, processed the request and rejected it with a non-2xx HTTP status
   * (e.g., invalid mountPath/role config, rejected code, or OpenBao failed to reach the IdP).
   */
  HTTPError = 'http-error',

  /** Unexpected failure while initializing or awaiting the SSO popup flow that does not match a known error category. */
  InitError = 'init-error',

  /** Client could not reach the OpenBao server due to a network failure
   * (e.g., offline, DNS failure, VPN/Firewall block, timeout, or TLS error).
   */
  NetworkError = 'network-error',

  /** OpenBao is not enabled or configured on the Parsec server. */
  NotAvailable = 'not-available',

  /** Browser or Electron failed to open the SSO login window (e.g., blocked by a browser popup blocker). */
  PopupFailed = 'popup-failed',

  /** Identity provider redirected back with an OAuth/OIDC `error` parameter (e.g., `access_denied`, `server_error`). */
  ProviderError = 'provider-error',

  /** Popup window failed to load the identity provider's login page (e.g., IdP is offline, DNS failed, or blocked by firewall). */
  ProviderUnreachable = 'provider-unreachable',

  /** User did not complete the SSO login flow within the allotted time limit. */
  Timeout = 'timeout',
}

enum OpenBaoErrorAuthStage {
  /** Requesting the OIDC authorization URL from OpenBao (`/oidc/auth_url`) before opening the login window. */
  InitURL = 'init-url',
  /** User interacting with the identity provider's login page inside the popup/external window. */
  IdpPopup = 'idp-popup',
  /** Exchanging the authorization `code` and `state` for an OpenBao client token (`/oidc/callback`). */
  TokenExchange = 'token-exchange',
}

interface OpenBaoError {
  /** High-level category of the failure, used to determine UI behavior and user messaging. */
  type: OpenBaoErrorType;

  /** Pipeline stage where the failure occurred, used to disambiguate pre-login vs. post-login errors. */
  stage?: OpenBaoErrorAuthStage;

  /** Standardized OAuth 2.0 / OIDC (RFC 6749) error code returned by the identity provider (e.g., `access_denied`, `server_error`).
   * It can be reliably mapped to translated user-friendly messages
   */
  code?: string;

  /** Additional human-readable context such as the IdP's `error_description`, popup load error, or OpenBao error message.
   *
   * This is an arbitrary, provider-written string
   * (usually in English, e.g., "AADSTS50105: Your administrator has configured the application...").
   * It cannot be translated or reliably parsed it, so it should be displayed as secondary technical context or write it to logs.
   */
  detail?: string;

  /** HTTP status code returned by OpenBao when `type` is `HTTPError` or `DataError` (useful for 4xx vs 5xx). */
  httpStatus?: number;
}

interface OpenBaoConnectionInfo {
  userId: string;
  token: string;
  server: string;
  provider: string;
  secretMountpoint: string;
  transitMountpoint: string;
}

type OpenBaoResult<T> = { ok: true; value: T } | { ok: false; error: OpenBaoError };

class OpenBaoClient {
  _client: AxiosInstance;
  _userId: string;
  _token: string;
  _server: string;
  _provider: string;
  _mountpoint: string;
  _secretMountpoint: string;
  _transitMountpoint: string;

  constructor(
    token: string,
    id: string,
    server: string,
    provider: string,
    mountpoint: string,
    secretMountpoint: string,
    transitMountpoint: string,
  ) {
    this._server = server;
    this._client = axios.create({
      baseURL: this._server,
      timeout: 5000,
    });
    this._client.defaults.headers.common['X-Vault-Token'] = token;
    this._token = token;
    this._userId = id;
    this._provider = provider;
    this._mountpoint = mountpoint;
    this._secretMountpoint = secretMountpoint;
    this._transitMountpoint = transitMountpoint;
  }

  getConnectionInfo(): OpenBaoConnectionInfo {
    return {
      userId: this._userId,
      token: this._token,
      server: this._server,
      secretMountpoint: this._secretMountpoint,
      transitMountpoint: this._transitMountpoint,
      provider: this._provider,
    };
  }
}

function extractHttpErrorDetail(response: any): string | undefined {
  // If a reverse proxy (e.g., Nginx/Traefik) returns a 502/504 HTML string or null body instead of
  // OpenBao's JSON payload, response.data.errors would not contain an error array.
  const errors = response?.data?.errors;
  if (Array.isArray(errors) && errors.length > 0) {
    return errors.join('; ');
  }
  return response?.statusText || undefined;
}

async function getConnectionUrl(openBaoServer: string, mountpoint: string): Promise<OpenBaoResult<string>> {
  try {
    const callbackPath = getRouter().resolve('/oidc/callback').href;
    let host!: string;
    if (isElectron()) {
      // Fixed host, this is filtered by the SSO. It doesn't have to exist, Electron catches the request.
      // If changed, don't forget to also change it in electron
      host = 'https://callback.parsec.cloud.invalid';
    } else {
      host = window.location.origin;
    }

    const redirect = new URL(callbackPath, host);
    const client = axios.create({ baseURL: openBaoServer, timeout: 5000 });
    // eslint-disable-next-line camelcase
    const resp = await client.post(`/v1/${mountpoint}/oidc/auth_url`, { role: 'default', redirect_uri: redirect.toString() });
    const authUrl = resp.data?.data?.auth_url;
    if (!authUrl || typeof authUrl !== 'string') {
      return {
        ok: false,
        error: {
          type: OpenBaoErrorType.DataError,
          stage: OpenBaoErrorAuthStage.InitURL,
          httpStatus: resp.status,
          detail: 'Missing `auth_url` in response',
        },
      };
    }
    return { ok: true, value: authUrl };
  } catch (err: any) {
    if (err.response) {
      return {
        ok: false,
        error: {
          type: OpenBaoErrorType.HTTPError,
          stage: OpenBaoErrorAuthStage.InitURL,
          httpStatus: err.response.status,
          detail: extractHttpErrorDetail(err.response),
        },
      };
    } else {
      return { ok: false, error: { type: OpenBaoErrorType.NetworkError, stage: OpenBaoErrorAuthStage.InitURL, detail: err.toString() } };
    }
  }
}

async function getToken(
  code: string,
  state: string,
  openBaoServer: string,
  mountpoint: string,
): Promise<OpenBaoResult<{ token: string; id: string }>> {
  try {
    const client = axios.create({ baseURL: openBaoServer, timeout: 5000 });
    const resp = await client.get(`/v1/${mountpoint}/oidc/callback`, { params: { code: code, state: state } });
    // Defensive parsing: `data` or `auth` may be missing causing `DataError` responses to be misclassified as `NetworkError`
    const clientToken = resp.data?.auth?.client_token;
    const entityId = resp.data?.auth?.entity_id;
    if (!clientToken || !entityId) {
      return {
        ok: false,
        error: {
          type: OpenBaoErrorType.DataError,
          stage: OpenBaoErrorAuthStage.TokenExchange,
          httpStatus: resp.status,
          detail: 'Missing `client_token` or `entity_id` in response',
        },
      };
    }
    return { ok: true, value: { token: clientToken, id: entityId } };
  } catch (err: any) {
    if (err.response) {
      return {
        ok: false,
        error: {
          type: OpenBaoErrorType.HTTPError,
          stage: OpenBaoErrorAuthStage.TokenExchange,
          httpStatus: err.response.status,
          detail: extractHttpErrorDetail(err.response),
        },
      };
    } else {
      return {
        ok: false,
        error: { type: OpenBaoErrorType.NetworkError, stage: OpenBaoErrorAuthStage.TokenExchange, detail: err.toString() },
      };
    }
  }
}

async function isOpenBaoAvailable(parsecServer: string): Promise<boolean> {
  const config = await getServerConfig(parsecServer);
  return config.ok && config.value.openbao !== null;
}

// Return promise and its cleanup handle
function awaitPopupCallback(authUrl: string): {
  promise: Promise<{ code: string; state: string }>;
  cleanup: () => void;
} {
  let expectedState: string | null = null;
  try {
    expectedState = new URL(authUrl).searchParams.get('state');
  } catch {
    // Ignore if authUrl is not a standard URL
  }

  let settled = false;
  let timeoutId: ReturnType<typeof setTimeout> | undefined;
  let bc: BroadcastChannel | undefined;
  let unsubscribeNative: (() => void) | void;

  const cleanup = () => {
    settled = true;
    if (timeoutId !== undefined) {
      clearTimeout(timeoutId);
      timeoutId = undefined;
    }
    if (bc) {
      bc.close();
      bc = undefined;
    }
    if (typeof unsubscribeNative === 'function') {
      unsubscribeNative();
      unsubscribeNative = undefined;
    }
  };

  const promise = new Promise<{ code: string; state: string }>((resolve, reject) => {
    const finishResolve = (value: { code: string; state: string }) => {
      if (settled) return;
      cleanup();
      resolve(value);
    };

    const finishReject = (err: { error: string; description?: string }) => {
      if (settled) return;
      cleanup();
      reject(err);
    };

    // Set a 5min timeout
    timeoutId = setTimeout(
      () => {
        finishReject({ error: 'timeout' });
      },
      5 * 60 * 1000,
    );

    if (isElectron()) {
      unsubscribeNative = window.nativeAPI.receive(
        'parsec-sso-complete',
        async (result: Result<{ code: string; state: string }, { error: string; description?: string }>) => {
          if (result.ok) {
            finishResolve(result.value);
          } else {
            finishReject(result.error);
          }
        },
      );
    } else {
      bc = new BroadcastChannel('openbao-oidc');
      bc.onmessage = (event: MessageEvent<Result<{ code: string; state: string }, { error: string; description?: string }>>): void => {
        if (!event.data) return;
        if (!event.data.ok) {
          finishReject({ error: event.data.error?.error ?? 'unknown', description: event.data.error?.description });
        } else {
          // Ignore callbacks meant for a different browser tab
          if (expectedState && event.data.value.state !== expectedState) {
            return;
          }
          finishResolve({ code: event.data.value.code, state: event.data.value.state });
        }
      };
    }
  });

  return { promise, cleanup };
}

async function openBaoConnect(
  openBaoServer: string,
  idSSO: string,
  mountpoint: string,
  secretMountpoint: string,
  transitMountpoint: string,
): Promise<OpenBaoResult<OpenBaoClient>> {
  const connResult = await getConnectionUrl(openBaoServer, mountpoint);
  if (!connResult.ok) {
    window.nativeAPI.log('error', `Failed to retrieve SSO auth url: ${JSON.stringify(connResult.error)}`);
    return connResult;
  }

  const { promise: resultPromise, cleanup } = awaitPopupCallback(connResult.value);

  if (!window.nativeAPI.openPopup(connResult.value)) {
    // Before returning early, make sure to clean up promise
    // (closing BroadcastChannel and clearing the 5min timeout to avoid unhandled promise rejection)
    cleanup();
    window.nativeAPI.log('error', 'Failed to open popup');
    return { ok: false, error: { type: OpenBaoErrorType.PopupFailed, stage: OpenBaoErrorAuthStage.IdpPopup } };
  }

  try {
    const { code, state } = await resultPromise;
    const result = await getToken(code, state, openBaoServer, mountpoint);
    if (!result.ok) {
      return result;
    }
    const client = new OpenBaoClient(
      result.value.token,
      result.value.id,
      openBaoServer,
      idSSO,
      mountpoint,
      secretMountpoint,
      transitMountpoint,
    );
    return { ok: true, value: client };
  } catch (err: any) {
    window.nativeAPI.log('error', `Error when connecting to SSO: ${err.error} (${err.description})`);

    if (err.error === 'closed') {
      return { ok: false, error: { type: OpenBaoErrorType.Closed, stage: OpenBaoErrorAuthStage.IdpPopup, detail: err.description } };
    }
    if (err.error === 'timeout') {
      return { ok: false, error: { type: OpenBaoErrorType.Timeout, stage: OpenBaoErrorAuthStage.IdpPopup } };
    }
    if (err.error === 'provider_unreachable') {
      return {
        ok: false,
        error: { type: OpenBaoErrorType.ProviderUnreachable, stage: OpenBaoErrorAuthStage.IdpPopup, detail: err.description },
      };
    }
    if (err.error) {
      return {
        ok: false,
        error: {
          type: OpenBaoErrorType.ProviderError,
          stage: OpenBaoErrorAuthStage.IdpPopup,
          code: err.error,
          detail: err.description,
        },
      };
    }

    return { ok: false, error: { type: OpenBaoErrorType.InitError, stage: OpenBaoErrorAuthStage.IdpPopup, detail: err.toString() } };
  }
}

// Helper mapping an OpenBAO error to a Translatable message
// This avoids repeating the same block on components and views
function formatOpenBaoError(error: OpenBaoError, provider: OpenBaoAuthConfig): Translatable | undefined {
  if (error.type === OpenBaoErrorType.Closed) {
    return undefined;
  }

  const data = { provider: provider.name };

  switch (error.type) {
    case OpenBaoErrorType.PopupFailed:
      return { key: 'Authentication.sso.errors.popupBlocked', data };

    case OpenBaoErrorType.Timeout:
      return { key: 'Authentication.sso.errors.timeout', data };

    case OpenBaoErrorType.ProviderUnreachable:
      return { key: 'Authentication.sso.errors.providerUnreachable', data };

    case OpenBaoErrorType.ProviderError:
      if (error.code === 'access_denied') {
        return { key: 'Authentication.sso.errors.accessDenied', data };
      }
      if (error.code === 'temporarily_unavailable' || error.code === 'server_error') {
        return { key: 'Authentication.sso.errors.providerUnavailable', data };
      }
      return {
        key: 'Authentication.sso.errors.providerGeneric',
        data: { provider: provider.name, detail: error.detail ?? error.code ?? '' },
      };

    case OpenBaoErrorType.NetworkError:
      if (error.stage === OpenBaoErrorAuthStage.TokenExchange) {
        // IdP verified user identity, but the connection to OpenBao was lost before sign-in could complete.
        return { key: 'Authentication.sso.errors.tokenExchangeNetworkError', data };
      }
      return { key: 'Authentication.sso.errors.initNetworkError', data };

    case OpenBaoErrorType.HTTPError:
      if (error.stage === OpenBaoErrorAuthStage.InitURL) {
        // OpenBao could not reach IdP .well-known config or mountPath is misconfigured
        return { key: 'Authentication.sso.errors.initFailed', data };
      }
      if (error.stage === OpenBaoErrorAuthStage.TokenExchange) {
        // User logged in at IdP, but OpenBao failed to exchange code for token
        return { key: 'Authentication.sso.errors.tokenExchangeFailed', data };
      }
      return { key: 'Authentication.sso.errors.invalidOpenBaoConfig', data };

    default:
      return 'Authentication.sso.errors.invalidOpenBaoConfig';
  }
}

export {
  formatOpenBaoError,
  isOpenBaoAvailable,
  OpenBaoClient,
  openBaoConnect,
  OpenBaoConnectionInfo,
  OpenBaoError,
  OpenBaoErrorType,
  OpenBaoResult,
};
