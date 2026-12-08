// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { Menu, MenuItem, MenuItemConstructorOptions } from 'electron';
import type { ParsecMenuItem } from '../../native-api/nativeApi.js';
import type { ParsecApp } from './setup.js';

export function setupAppMenu(app: ParsecApp, items: ParsecMenuItem[]): void {
  if (!items) {
    Menu.setApplicationMenu(null);
  }
  const menu = new Menu();

  function buildMenu(items: ParsecMenuItem[]): MenuItemConstructorOptions[] {
    const menuItems: MenuItemConstructorOptions[] = [];
    for (const item of items) {
      if (item.type === 'separator') {
        menuItems.push({ type: 'separator' });
      } else {
        const action = item.action;
        menuItems.push({
          label: item.label,
          accelerator: item.accelerator,
          role: action === undefined || action.startsWith('parsec-') ? undefined : (action as any),
          click:
            action !== undefined && action.startsWith('parsec-')
              ? () => {
                  action === 'parsec-close-app'
                    ? app.sendEvent('parsec-close-request')
                    : app.sendEvent('parsec-menu-action-clicked', action);
                }
              : undefined,
          enabled: !(item.disabled === true),
          submenu: item.children ? buildMenu(item.children) : undefined,
          visible: !(item.hidden === true),
        });
      }
    }
    return menuItems;
  }

  for (const item of buildMenu(items)) {
    menu.append(new MenuItem(item));
  }
  Menu.setApplicationMenu(menu);
}
