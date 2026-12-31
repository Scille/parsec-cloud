// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import chokidar from 'chokidar';
import type { MenuItemConstructorOptions } from 'electron';
import { BrowserWindow, Menu, MenuItem, Tray, app, nativeImage, nativeTheme, shell } from 'electron';
import log from 'electron-log/main.js';
import windowStateKeeper from 'electron-window-state';
import fs from 'fs';
import { join } from 'path';
import type { Theme, ThemePreference, WindowToPageEvent, WindowToPageEvents } from '../../native-api/nativeApi.js';
import { Env } from './envVariables.js';
import { FEATURE_FLAGS } from './features.js';
import { serveDirectories } from './serveDirectory.js';
import AppUpdater, { UpdaterState, createAppUpdater } from './updater.js';
import { electronIsDev } from './utils.js';
import { WinRegistry } from './winRegistry.js';

export interface CapacitorElectronConfig {
  electron?: {
    customUrlScheme?: string;
    trayIconAndMenuEnabled?: boolean;
    deepLinkingEnabled?: boolean;
    deepLinkingCustomProtocol?: string;
    backgroundColor?: string;
  };
}

const AUTHORIZED_PROTOCOLS = ['http:', 'https:', 'parsec3:'];
const CHECK_UPDATE_INTERVAL = 1000 * 60 * 60; // 1 hour
// `overlay` colors are the `normal` ones under a modal or popover backdrop.
// Keep in sync with the theme and the backdrop opacity in src/theme.
const WINDOW_CONTROLS_COLORS = {
  light: {
    normal: { color: '#fcfcfc', symbolColor: '#006eff' },
    overlay: { color: '#909090', symbolColor: '#004bad' },
  },
  dark: {
    normal: { color: '#171725', symbolColor: '#ffffff' },
    overlay: { color: '#13131a', symbolColor: '#adadad' },
  },
};

// Define components for a watcher to detect when the webapp is changed so we can reload in Dev mode.
const reloadWatcher: any = {
  debouncer: null,
  ready: false,
  watcher: null,
};

export function setupReloadWatcher(electronCapacitorApp: ParsecApp): void {
  reloadWatcher.watcher = chokidar
    .watch(join(app.getAppPath(), 'app'), {
      ignored: /[/\\]\./,
      persistent: true,
    })
    .on('ready', () => {
      reloadWatcher.ready = true;
    })
    .on('all', () => {
      if (reloadWatcher.ready) {
        clearTimeout(reloadWatcher.debouncer);
        reloadWatcher.debouncer = setTimeout(async () => {
          electronCapacitorApp.getMainWindow().webContents.reload();
          reloadWatcher.ready = false;
          clearTimeout(reloadWatcher.debouncer);
          reloadWatcher.debouncer = null;
          reloadWatcher.watcher = null;
          setupReloadWatcher(electronCapacitorApp);
        }, 1500);
      }
    });
}

// Define our class to manage our app.
export class ParsecApp {
  private MainWindow!: BrowserWindow;
  private TrayIcon!: Tray;
  private CapacitorFileConfig: CapacitorElectronConfig;
  private TrayMenuTemplate: (MenuItem | MenuItemConstructorOptions)[] = [];
  private AppMenuBarMenuTemplate: (MenuItem | MenuItemConstructorOptions)[] = [
    { role: process.platform === 'darwin' ? 'appMenu' : 'fileMenu' },
    { role: 'viewMenu' },
  ];
  private mainWindowState!: windowStateKeeper.State;
  private loadWebApp: (window: BrowserWindow) => Promise<void>;
  private customScheme: string;
  private config: object;
  public forceClose: boolean;
  public macOSForceQuit: boolean = false;
  private APP_GUID = '2f56a772-db54-4a32-b264-28c42970f684';
  private winRegistry: WinRegistry | null = null;
  public pageIsInitialized = false;
  public storedLink = '';
  updater?: AppUpdater;

  constructor(capacitorFileConfig: CapacitorElectronConfig, appMenuBarMenuTemplate?: (MenuItemConstructorOptions | MenuItem)[]) {
    this.log('debug', 'Creating application');
    this.CapacitorFileConfig = capacitorFileConfig;

    this.customScheme = this.CapacitorFileConfig.electron?.customUrlScheme ?? 'capacitor-electron';

    this.winRegistry = new WinRegistry(this.APP_GUID, app.getAppPath());

    this.TrayMenuTemplate = [
      new MenuItem({
        label: 'Quit App',
        click: async () => {
          this.forceClose = true;
          await this.quitApp();
        },
      }),
    ];

    for (let i = 1; i < process.argv.length; i++) {
      const arg = process.argv.at(i);
      // We're only interested in potential Parsec links
      if (arg && arg.startsWith('parsec3://')) {
        if (this.storedLink) {
          this.log('warn', `Multiple links were passed as arguments, using only the first: ${this.storedLink}`);
        } else {
          this.storedLink = arg;
        }
      }
      if (arg === '--log-debug') {
        log.transports.file.level = 'debug';
        log.transports.console.level = 'debug';
        this.log('debug', 'Setting log level to DEBUG');
      }
    }

    if (appMenuBarMenuTemplate) {
      this.AppMenuBarMenuTemplate = appMenuBarMenuTemplate;
    }

    this.config = {};
    this.forceClose = false;

    // Setup our web app loader, this lets us load apps like react, vue, and angular without changing their build chains.
    this.log('debug', 'Setting up web app loader');
    [this.loadWebApp] = serveDirectories([
      { scheme: this.customScheme, directory: 'app' },
      { scheme: 'parsec-editics', directory: 'app-editics' },
    ]);

    if (FEATURE_FLAGS.updatesEnabled()) {
      this.log('info', 'Setting up application updates');
      this.updater = createAppUpdater();
    } else {
      this.log('info', 'Disabled application updates');
    }

    if (this.updater) {
      this.updater.on(UpdaterState.UpdateDownloaded, (info) => {
        this.sendEvent('parsec-update-availability', true, info.version);
      });

      // Check periodically if an update is available
      setInterval(async () => {
        await this.updater?.checkForUpdates();
      }, CHECK_UPDATE_INTERVAL);
    } else if (!electronIsDev) {
      this.log('warn', 'Could not enable application updates');
    }
  }

  // Helper function to load in the app.
  private async loadMainWindow(): Promise<void> {
    await this.loadWebApp(this.MainWindow);
  }

  async quitApp(): Promise<void> {
    await this.winRegistry?.removeMountpointFromQuickAccess();
    app.quit();
  }

  // Expose the mainWindow ref for use outside of the class.
  getMainWindow(): BrowserWindow {
    return this.MainWindow;
  }

  sendEvent<E extends WindowToPageEvent>(event: E, ...args: WindowToPageEvents[E]): void {
    if (this.MainWindow && !this.MainWindow.isDestroyed()) {
      this.MainWindow.webContents.send(event, ...args);
    }
  }

  log(level: 'debug' | 'info' | 'warn' | 'error', message: string): void {
    log.scope('app')[level](message);
    if (electronIsDev) {
      this.sendEvent('parsec-print-to-console', level, message);
    }
  }

  getCustomURLScheme(): string {
    return this.customScheme;
  }

  showMainWindow(): void {
    this.MainWindow.show();
  }

  hideMainWindow(): void {
    this.MainWindow.hide();
  }

  focusMainWindow(): void {
    this.MainWindow.focus();
  }

  updateApp(): void {
    if (this.updater && this.updater.isUpdateDownloaded()) {
      this.log('debug', 'Update downloaded, will quit app and install');
      this.forceClose = true;
      this.macOSForceQuit = true;
      this.updater.quitAndInstall();
    } else {
      this.log('warn', 'Update app has been called but no update has been downloaded');
    }
  }

  /**
   * Ask the updater to check for updates.
   * If an update is available, an event will be sent to the web app.
   */
  async checkForUpdates(): Promise<void> {
    if (this.updater) {
      await this.updater.checkForUpdates();
    }
  }

  updateConfig(newConfig: object): void {
    this.log('debug', 'Updating configuration');
    this.config = newConfig;

    const locale = this.config.hasOwnProperty('locale') ? (this.config as any).locale : 'en-US';
    this.TrayMenuTemplate = [
      new MenuItem({
        label: locale === 'fr-FR' ? 'Afficher Parsec' : 'Show Parsec',
        click: () => {
          this.MainWindow.show();
        },
      }),
      new MenuItem({
        label: locale === 'fr-FR' ? 'Quitter' : 'Quit',
        click: () => {
          this.MainWindow.show();
          this.sendEvent('parsec-close-request');
        },
      }),
    ];
    this.TrayIcon.setContextMenu(Menu.buildFromTemplate(this.TrayMenuTemplate));
  }

  setWindowTheme(themePreference: ThemePreference, theme: Theme, overlay: boolean): void {
    // Chromium uses the native theme for the hover color on title bar buttons.
    // This is also what `prefers-color-scheme` reads, so "system" must stay as such for the page to see the OS changes.
    if (nativeTheme.themeSource !== themePreference) {
      nativeTheme.themeSource = themePreference;
    }
    const colors = WINDOW_CONTROLS_COLORS[theme];
    this.MainWindow.setBackgroundColor(colors.normal.color);
    if (process.platform !== 'darwin') {
      this.MainWindow.setTitleBarOverlay(overlay ? colors.overlay : colors.normal);
    }
  }

  updateMountpoint(path: string): void {
    this.log('debug', 'Updating mountpoint');
    fs.mkdirSync(path, { recursive: true });
    this.winRegistry?.addMountpointToQuickAccess(path, this.getIconPaths().tray);
  }

  isTrayEnabled(): boolean {
    if ('minimizeToTray' in this.config) {
      return (this.config as any).minimizeToTray;
    }
    return false;
  }

  isMainWindowVisible(): boolean {
    if (process.platform === 'darwin') {
      return !this.MainWindow.isMinimized();
    } else {
      return this.MainWindow.isVisible();
    }
  }

  getIconPaths(): { app: string; tray: string } {
    let appIconName: string;
    let trayIconName: string;
    let customAppIconPath: string | undefined = undefined;
    let customTrayIconPath: string | undefined = undefined;

    if (Env.ENABLE_CUSTOM_BRANDING) {
      const customFolder = join(app.getPath('userData'), 'custom');

      if (fs.existsSync(join(customFolder, 'app_icon.png'))) {
        customAppIconPath = join(customFolder, 'app_icon.png');
      }
      if (fs.existsSync(join(customFolder, 'tray_icon.png'))) {
        customTrayIconPath = join(customFolder, 'tray_icon.png');
      }
    }

    switch (process.platform) {
      case 'darwin':
        appIconName = 'icon.png';
        trayIconName = 'trayIconTemplate.png';
        break;
      case 'linux':
        appIconName = '512x512.png';
        trayIconName = '256x256.png';
        break;
      default:
        appIconName = 'icon.png';
        trayIconName = 'trayIcon.png';
    }
    return {
      app: customAppIconPath ?? join(app.getAppPath(), 'assets', appIconName),
      tray: customTrayIconPath ?? join(app.getAppPath(), 'assets', trayIconName),
    };
  }

  onPageInitialized(): void {
    this.sendEvent('parsec-is-dev-mode', electronIsDev);
    setTimeout(() => {
      this.pageIsInitialized = true;
      if (this.storedLink) {
        this.sendEvent('parsec-open-link', this.storedLink);
        this.storedLink = '';
      }

      this.winRegistry?.areLongPathsEnabled().then((longPathsEnabled) => {
        if (!longPathsEnabled) {
          this.sendEvent('parsec-long-paths-disabled');
        }
      });
    }, 1500);
  }

  onRendererInitError(error?: string): void {
    error && this.log('error', error);
    this.MainWindow.show();
  }

  async init(): Promise<void> {
    this.log('debug', 'Initializing application');
    const iconPaths = this.getIconPaths();
    const appIcon = nativeImage.createFromPath(iconPaths.app);
    const trayIcon = nativeImage.createFromPath(iconPaths.tray);

    this.mainWindowState = windowStateKeeper({
      defaultWidth: 1600,
      defaultHeight: 900,
    });
    // Setup preload script path and construct our main window.
    const preloadPath = join(app.getAppPath(), 'build', 'src', 'preload.js');
    const windowState = process.platform === 'linux' ? {} : this.mainWindowState;

    this.MainWindow = new BrowserWindow({
      icon: appIcon,
      titleBarStyle: 'hidden',
      trafficLightPosition: { x: 12, y: 12 },
      titleBarOverlay: process.platform !== 'darwin' ? { ...WINDOW_CONTROLS_COLORS.light.normal, height: 40 } : undefined,
      backgroundColor: WINDOW_CONTROLS_COLORS.light.normal.color,
      show: false,
      ...windowState,
      minWidth: 1280,
      minHeight: 720,
      webPreferences: {
        nodeIntegration: true,
        contextIsolation: true,
        webSecurity: true,
        // Use preload to inject the electron variant overrides for capacitor plugins.
        // preload: join(app.getAppPath(), "node_modules", "@capacitor-community", "electron", "dist", "runtime", "electron-rt.js"),
        preload: preloadPath,
      },
    });
    if (process.platform !== 'linux') {
      this.mainWindowState.manage(this.MainWindow);
    }
    this.MainWindow.setMenu(null);
    this.MainWindow.hide();
    this.log('debug', `MainWindow created at '${this.MainWindow.getPosition()}' with size '${this.MainWindow.getSize()}'`);

    if (this.CapacitorFileConfig?.electron?.backgroundColor) {
      this.MainWindow.setBackgroundColor(this.CapacitorFileConfig.electron.backgroundColor);
    }

    this.MainWindow.on('closed', () => {
      this.log('debug', 'MainWindow closed event');
    });

    this.MainWindow.webContents.on('dom-ready', () => {
      this.log('debug', 'DOM is ready, showing the window');
      if (electronIsDev) {
        this.MainWindow.maximize();
      } else {
        this.MainWindow.show();
      }

      setTimeout(() => {
        if (electronIsDev || process.env.OPEN_DEV_TOOLS === 'true') {
          this.MainWindow.webContents.openDevTools({ mode: 'detach' });
        }
      }, 400);
    });

    this.MainWindow.on('show', () => {
      this.log('debug', 'MainWindow show event');
      setTimeout(() => {
        this.MainWindow.focus();
      }, 200);
    });

    this.MainWindow.on('close', (event) => {
      this.log('debug', 'MainWindow close event');
      if (process.platform === 'darwin') {
        if (!this.macOSForceQuit) {
          // Red X clicked
          if (this.MainWindow.isFullScreen()) {
            // If fullscreen, exit fullscreen first then hide window with a one-time listener
            this.MainWindow.once('leave-full-screen', () => {
              this.MainWindow.hide();
            });
            this.MainWindow.setFullScreen(false);
          } else {
            this.MainWindow.hide();
          }
          event.preventDefault();
        }
      } else {
        if (this.forceClose) {
          return;
        }

        const tray = this.isTrayEnabled();
        if (tray) {
          this.MainWindow.hide();
        } else {
          this.sendEvent('parsec-close-request');
        }
        event.preventDefault();
      }
    });

    // When the tray icon is enabled, setup the options.
    if (this.CapacitorFileConfig.electron?.trayIconAndMenuEnabled) {
      this.TrayIcon = new Tray(trayIcon);

      this.TrayIcon.on(process.platform === 'linux' ? 'click' : ('double-click' as any), () => {
        this.MainWindow.show();
      });
      this.TrayIcon.setToolTip(app.getName());
      this.TrayIcon.setContextMenu(Menu.buildFromTemplate(this.TrayMenuTemplate));
    }

    // Setup the main menu bar at the top of our window.
    this.MainWindow.setMenu(null);
    // Menu.setApplicationMenu(Menu.buildFromTemplate(this.AppMenuBarMenuTemplate));

    this.log('debug', 'Loading MainWindow');
    this.loadMainWindow();

    // Security
    this.MainWindow.webContents.setWindowOpenHandler((details) => {
      function isAuthorizedUrl(url: string): boolean {
        return URL.canParse(url) && AUTHORIZED_PROTOCOLS.includes(new URL(url).protocol);
      }

      // Open browser on trying to reach an external link, but only if we know about it.
      if (details.url) {
        if (isAuthorizedUrl(details.url)) {
          shell.openExternal(details.url);
        } else {
          this.log('warn', `App tried to open unauthorized URL ${details.url}`);
        }
      }
      // Never open a second window: external links are handled by the browser, and the app only uses the main window.
      return { action: 'deny' };
    });

    // The main window must only ever display the app: any other page would replace it, and
    // would be given access to what the preload script exposes (`nativeAPI`, libparsec).
    this.MainWindow.webContents.on('will-navigate', (event) => {
      if (!URL.canParse(event.url) || new URL(event.url).protocol !== `${this.customScheme}:`) {
        event.preventDefault();
        this.log('warn', `Blocked navigation to ${event.url}`);
      }
    });
  }
}
