// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { SearchResourceType } from '@/router';
import { apps, build, documentText, people } from 'ionicons/icons';
import { Translatable } from 'megashark-lib';

export interface SearchResourceTypeDisplay {
  label: Translatable;
  icon: string;
}

export function getSearchResourceTypeDisplay(resourceType: SearchResourceType): SearchResourceTypeDisplay {
  switch (resourceType) {
    case SearchResourceType.All:
      return { label: 'SearchPage.resourceTypes.all', icon: apps };
    case SearchResourceType.Files:
      return { label: 'SearchPage.resourceTypes.files', icon: documentText };
    case SearchResourceType.Users:
      return { label: 'SearchPage.resourceTypes.users', icon: people };
    case SearchResourceType.Workspaces:
      return { label: 'SearchPage.resourceTypes.workspaces', icon: build };
  }
}
