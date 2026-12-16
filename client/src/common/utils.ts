// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

export function pxToRem(value: number): number {
  return value / 16;
}

export function toHex(bytes: Uint8Array): string {
  return Array.from(bytes)
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}

// Custom translations end up in `innerHTML` (megashark-lib), so they must not be able to inject HTML:
// - `<` and `>` are removed so that no tag can be created;
// - `'` is the vue-i18n literal delimiter (e.g. `{'\u003C'}`), which could be used to re-create `<` and `>`;
// - `"` could be used to break out of an HTML attribute.
// Quotes are replaced with typographic ones, the limitation being that opening quotes become closing ones.
export function escapeHTML(s: string): string {
  return s.replace(/[<>]/g, '').replace(/'/g, '\u2019').replace(/"/g, '\u201D');
}

export function sanitizeCustomTranslations(obj: object): object {
  return Object.fromEntries(
    Object.entries(obj).map(([k, v]) => {
      if (v !== null && typeof v === 'object') {
        return [k, sanitizeCustomTranslations(v)];
      } else if (typeof v === 'string') {
        return [k, escapeHTML(v)];
      }
      return [k, v];
    }),
  );
}
