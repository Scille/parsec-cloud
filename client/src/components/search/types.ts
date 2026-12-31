// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

export interface Search<T> {
  results: Array<T>;
  pattern: string;
  active: boolean;
}
