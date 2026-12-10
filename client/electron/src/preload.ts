// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { contextBridge, ipcRenderer } from 'electron';
import * as fs from 'fs';
import { createRequire } from 'module';
import path from 'path';
import type {
  LogLevel,
  LogSource,
  NativeAPI,
  ParsecMenuItem,
  Theme,
  ThemePreference,
  WindowToPageEvent,
  WindowToPageEvents,
} from '../../native-api/nativeApi.js';
import { PageToWindowChannel } from './communicationChannels.js';
const _require = createRequire(import.meta.url);

contextBridge.exposeInMainWorld('CapacitorCustomPlatform', { name: 'electron', plugins: {} });

process.on('uncaughtException', (error: Error) => {
  ipcRenderer.send(PageToWindowChannel.Log, 'error', `Unhandled error in renderer: ${String(error)}`);
});

let CUSTOM_BRANDING_FOLDER = './';

ipcRenderer.on(
  'parsec-custom-branding-folder' satisfies WindowToPageEvent,
  (_event, ...[path]: WindowToPageEvents['parsec-custom-branding-folder']) => {
    CUSTOM_BRANDING_FOLDER = path;
  },
);

process.once('loaded', async () => {
  let libparsec: any;

  const nativeAPI: NativeAPI = {
    sendConfig: (config: object) => {
      ipcRenderer.send(PageToWindowChannel.ConfigUpdate, config);
    },
    receive: (event, f: (...args: any[]) => Promise<void>): (() => void) => {
      const listener = (_event: Electron.IpcRendererEvent, ...args: any[]) => {
        void f(...args);
      };
      ipcRenderer.on(event, async (_event, ...args) => await f(...(args as Parameters<typeof f>)));
      return () => {
        ipcRenderer.removeListener(event, listener);
      };
    },
    closeApp: () => {
      ipcRenderer.send(PageToWindowChannel.CloseApp);
    },
    openFile: (path: string) => {
      ipcRenderer.send(PageToWindowChannel.OpenFile, path);
    },
    sendMountpointFolder: (path: string) => {
      ipcRenderer.send(PageToWindowChannel.MountpointUpdate, path);
    },
    getUpdateAvailability: () => {
      ipcRenderer.send(PageToWindowChannel.UpdateAvailabilityRequest);
    },
    updateApp: () => {
      ipcRenderer.send(PageToWindowChannel.UpdateApp);
    },
    prepareUpdate: () => {
      ipcRenderer.send(PageToWindowChannel.PrepareUpdate);
    },
    log: (level: LogLevel, message: string) => {
      ipcRenderer.send(PageToWindowChannel.Log, level, message);
    },
    pageIsInitialized: () => {
      ipcRenderer.send(PageToWindowChannel.PageIsInitialized);
    },
    initError: (error?: string) => {
      ipcRenderer.send(PageToWindowChannel.PageInitError, error);
    },
    openConfigDir: () => {
      ipcRenderer.send(PageToWindowChannel.OpenConfigDir);
    },
    seeInExplorer: (path: string) => {
      ipcRenderer.send(PageToWindowChannel.SeeInExplorer, path);
    },
    getLogs: async (source: LogSource) => {
      if (source === 'GUI') {
        ipcRenderer.send(PageToWindowChannel.GetLogs, { source: source });
      } else {
        ipcRenderer.send(PageToWindowChannel.GetLogs, { source: 'libparsec', baseFolder: await libparsec.getDefaultConfigDir() });
      }
    },
    openPopup: (url: string) => {
      ipcRenderer.send(PageToWindowChannel.OpenPopup, url);
      return true;
    },
    readCustomFile: (file: string): Promise<ArrayBuffer | undefined> => {
      return new Promise((resolve, _reject) => {
        // make sure that it's only a file name to avoid path injections
        file = path.basename(file);
        const fullPath = path.join(CUSTOM_BRANDING_FOLDER, file);
        try {
          const data = fs.readFileSync(fullPath);
          const buffer = data.buffer;
          resolve(buffer.slice(data.byteOffset, data.byteOffset + data.byteLength) as ArrayBuffer);
        } catch (_e) {
          resolve(undefined);
        }
      });
    },
    setupActionMenu: (items: ParsecMenuItem[]) => {
      ipcRenderer.send(PageToWindowChannel.SetupActionMenu, items);
    },
    setWindowTheme: (themePreference: ThemePreference, theme: Theme, overlay: boolean) => {
      ipcRenderer.send(PageToWindowChannel.SetWindowTheme, themePreference, theme, overlay);
    },
    declareEditicsServerOriginForCsp: (origin: string): Promise<void> => {
      // Note `invoke` (instead of `send` that is fire-and-forget), so the caller
      // knows the origin has been taken into account before loading the editics page.
      return ipcRenderer.invoke(PageToWindowChannel.DeclareEditicsServerOriginForCsp, origin);
    },
  };
  contextBridge.exposeInMainWorld('nativeAPI', nativeAPI);

  try {
    libparsec = _require('./libparsec');
    contextBridge.exposeInMainWorld('libparsec_plugin', libparsec);
  } catch (error: any) {
    console.error(error);
    ipcRenderer.send(PageToWindowChannel.Log, 'error', JSON.stringify(error));
    if (
      process.platform === 'darwin' &&
      error.toString().match(/.*Reason: tried: '\/usr\/local\/lib\/libfuse\d*(?:\.\d+)*\.dylib' \(no such file\).*/)
    ) {
      ipcRenderer.send(PageToWindowChannel.MacfuseNotInstalled);
    } else {
      ipcRenderer.send(PageToWindowChannel.CriticalError, 'Failed to initialize Parsec', error);
    }
  }
});
