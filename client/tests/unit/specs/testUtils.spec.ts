// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { escapeHTML, pxToRem, sanitizeCustomTranslations, toHex } from '@/common/utils';
import { describe, expect, it } from 'vitest';

describe('Common utils', () => {
  it.each([
    [0, 0],
    [16, 1],
    [8, 0.5],
    [24, 1.5],
    [-16, -1],
  ])('Converts %d px to %d rem', (px: number, rem: number) => {
    expect(pxToRem(px)).to.equal(rem);
  });

  it.each([
    [new Uint8Array([]), ''],
    [new Uint8Array([0]), '00'],
    [new Uint8Array([1, 15, 16]), '010f10'],
    // cspell:disable-next-line
    [new Uint8Array([171, 205, 239, 255]), 'abcdefff'],
  ])('Converts bytes to hex', (bytes: Uint8Array, expected: string) => {
    expect(toHex(bytes)).to.equal(expected);
  });

  it.each([
    ['', ''],
    ['Nothing to escape', 'Nothing to escape'],
    // cspell:disable-next-line
    ['<script>alert(1)</script>', 'scriptalert(1)/script'],
    ['<img src=x onerror=alert(1)>', 'img src=x onerror=alert(1)'],
    ["It's", 'It\u2019s'],
    ['Click "OK"', 'Click \u201DOK\u201D'],
    // vue-i18n literal interpolation could be used to re-create `<` and `>`
    ["{'\\u003C'}script{'\\u003E'}", '{\u2019\\u003C\u2019}script{\u2019\\u003E\u2019}'],
    // Other characters (including vue-i18n syntax) are kept
    ['Hello {name} & @:other.key', 'Hello {name} & @:other.key'],
  ])('Escapes HTML in %s', (input: string, expected: string) => {
    expect(escapeHTML(input)).to.equal(expected);
  });

  it('Sanitizes custom translations', () => {
    const translations = {
      app: {
        title: 'My <b>"App"</b>',
        nested: {
          deeper: {
            text: "It's <i>fine</i>",
          },
        },
        count: 42,
        enabled: true,
        nothing: null,
      },
      plain: 'Plain text',
    };

    expect(sanitizeCustomTranslations(translations)).to.deep.equal({
      app: {
        title: 'My b\u201DApp\u201D/b',
        nested: {
          deeper: {
            // cspell:disable-next-line
            text: 'It\u2019s ifine/i',
          },
        },
        count: 42,
        enabled: true,
        nothing: null,
      },
      plain: 'Plain text',
    });
  });

  it('Does not modify the original translations', () => {
    const translations = { app: { title: '<b>Title</b>' } };

    sanitizeCustomTranslations(translations);
    expect(translations).to.deep.equal({ app: { title: '<b>Title</b>' } });
  });
});
